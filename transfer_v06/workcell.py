"""v0.7 M2: one cylinder task for both arms, its scorer and the pilot that gates M3."""

import hashlib
import json
import platform
from collections import Counter
from dataclasses import asdict, dataclass
from functools import lru_cache
from math import dist
from pathlib import Path
from time import perf_counter

import numpy as np

from .arms import SEVEN, SIX, Arm, Motion, Refusal, actuator_xml, body_xml, contact_xml, plan, shortest_travel
from .evidence import XY, Observation
from .policy import DIAMETER_M
from .simulator import DT, HALF_HEIGHT, Scene, mujoco, rollout, score

LIFT = 0.085
# Seeds 701-710 belong to the main study and are never generated here.
DEV_SEED, PILOT_SEED = 790, 700
COUNT = 10
# v0.6 training and validation objects only. Test objects stay unseen until the main study.
OBJECTS = ((0.060, 0.95), (0.100, 1.15), (0.080, 0.85), (0.095, 1.05))
# Measured at every physics step; fixed before the pilot seed was opened.
RANGE_TOLERANCE = 0.002  # rad beyond a joint limit
TORQUE_SATURATION = 0.999  # fraction of the rated torque


@dataclass(frozen=True)
class Obstacle:
    """A fixed post on the target table, shared with every method as part of its map."""

    center: XY = (0.50, 0.0)
    half: float = 0.025
    height: float = 0.20


POST = Obstacle()


@dataclass(frozen=True)
class Outcome:
    success: bool
    reason: str
    duration_s: float
    violations: tuple[str, ...] = ()
    lifted: bool = False
    final_error_m: float | None = None
    peak_speed: float = 0.0  # largest fraction of a rated joint speed
    peak_torque: float = 0.0
    tracking_m: float | None = None  # largest tool distance from its reference


def cell_xml(arm: Arm, mass: float, friction: float, obstacle: Obstacle | None) -> str:
    post = ""
    watch = ""
    if obstacle:
        x, y = obstacle.center
        size = f"{obstacle.half} {obstacle.half} {obstacle.height / 2}"
        post = f'<geom name="post" type="box" size="{size}" pos="{x} {y} {obstacle.height / 2}"/>'
        watch = """
        <contact name="arm_post" subtree1="base" geom2="post" data="found"/>
        <contact name="part_post" geom1="part" geom2="post" data="found"/>"""
    joints = "".join(
        f'<jointpos name="q{i}" joint="j{i}"/><jointvel name="v{i}" joint="j{i}"/>'
        f'<jointactuatorfrc name="t{i}" joint="j{i}"/>'
        for i in range(1, len(arm.joints) + 1)
    )
    return f"""
    <mujoco>
      <compiler angle="radian"/>
      <option timestep="{DT}" cone="elliptic" integrator="implicitfast" impratio="10"/>
      <default><geom solref=".006 1" solimp=".95 .99 .001" condim="4"/></default>
      <worldbody>
        <geom type="box" name="table" size="1 1 .02" pos="0 0 -.02"/>{post}
        {body_xml(arm)}
        <body name="part">
          <freejoint/>
          <geom type="cylinder" name="part" size="{DIAMETER_M / 2} {HALF_HEIGHT}" mass="{mass}"
                priority="1" friction="{friction} .004 .0001"/>
        </body>
      </worldbody>
      {contact_xml(arm)}
      {actuator_xml(arm)}
      <sensor>
        <!-- The first 22 columns keep the v0.6 order, so its scorer is reused unchanged. -->
        <framepos objtype="body" objname="part"/>
        <framepos objtype="site" objname="tool"/>
        <touch site="left"/>
        <touch site="right"/>
        <contact geom1="left" geom2="part" data="found"/>
        <contact geom1="right" geom2="part" data="found"/>
        <contact geom1="table" geom2="part" data="found"/>
        <contact geom1="table" geom2="left" data="found"/>
        <contact geom1="table" geom2="right" data="found"/>
        <framezaxis objtype="body" objname="part"/>
        <framelinvel objtype="body" objname="part"/>
        <frameangvel objtype="body" objname="part"/>
        <contact name="arm_table" subtree1="base" geom2="table" data="found"/>
        <contact name="arm_part" subtree1="base" geom2="part" data="found"/>
        <contact name="arm_self" subtree1="base" subtree2="base" data="found"/>{watch}
        {joints}
      </sensor>
    </mujoco>"""


@lru_cache(maxsize=32)
def model_for(arm: Arm, mass: float, friction: float, obstacle: Obstacle | None):
    return mujoco.MjModel.from_xml_string(cell_xml(arm, mass, friction, obstacle))


def columns(model, arm: Arm):
    """Names of the scorer-only readings -> sensor columns."""
    names = {model.sensor(i).name: int(model.sensor(i).adr[0]) for i in range(model.nsensor)}
    named = {k: names.get(k) for k in ("arm_table", "arm_part", "arm_self", "arm_post", "part_post")}
    for key in "qvt":
        named[key] = [names[f"{key}{i}"] for i in range(1, len(arm.joints) + 1)]
    return named


def judge(arm: Arm, sensors: np.ndarray, cols: dict, goal: XY, mass: float, duration: float) -> Outcome:
    """Full-rate scoring. Only pad-part and part-table contacts are allowed."""
    base = score(sensors[:, :22], goal, duration)
    violations = []
    if base.dropped:
        violations.append("drop")
    hit = {k: sensors[:, c] if c is not None else np.zeros(len(sensors))
           for k, c in cols.items() if isinstance(c, int | None)}
    if hit["arm_table"].any():
        violations.append("arm_table")
    if hit["arm_post"].any():
        violations.append("arm_post")
    if hit["part_post"].any():
        violations.append("part_post")
    if hit["arm_self"].any():
        violations.append("arm_self")
    if (hit["arm_part"] > sensors[:, 8] + sensors[:, 9]).any():
        violations.append("arm_part")  # something other than the two pads touched the part
    q, v, t = (sensors[:, cols[k]] for k in "qvt")
    speed = float((np.abs(v) / arm.limits("speed")).max())
    torque = float((np.abs(t) / arm.limits("torque")).max())
    low, high = arm.limits("low") - RANGE_TOLERANCE, arm.limits("high") + RANGE_TOLERANCE
    if (q < low).any() or (q > high).any():
        violations.append("joint_range")
    if speed > 1:
        violations.append("joint_speed")
    if torque >= TORQUE_SATURATION:
        violations.append("joint_torque")
    if mass > arm.payload:
        violations.append("payload")
    reason = base.reason
    if reason == "success" and violations:
        reason = violations[0]
    return Outcome(
        base.success and not violations, reason, duration, tuple(violations), base.lifted,
        base.final_error_m, round(speed, 4), round(torque, 4),
    )


def execute(arm: Arm, scene: Scene, motion: Motion | None, obstacle: Obstacle | None = None, *, trace=False):
    """Run one proposal. Refusals and missing proposals are failures, not violations."""
    if motion is None:
        return Outcome(False, "no_proposal", 0), None
    try:
        timed = plan(arm, motion)
    except Refusal as error:
        return Outcome(False, str(error), 0), None
    model = model_for(arm, scene.mass_kg, scene.friction, obstacle)
    # Only the initial state sets the part's pose. Free joint, no weld or teleport.
    initial = np.array([0, *timed.initial, *scene.true_start, HALF_HEIGHT, 1, 0, 0, 0, *np.zeros(model.nv)])
    states, sensors = rollout.rollout(model, mujoco.MjData(model), initial, timed.controls[None])
    states, sensors = states[0], sensors[0]
    if not np.isfinite(states).all() or not np.allclose(np.diff(states[:, 0]), DT):
        raise RuntimeError("invalid MuJoCo integration")
    duration = round(float(states[-1, 0]), 6)
    result = judge(arm, sensors, columns(model, arm), scene.observation.goal, scene.mass_kg, duration)
    # Sensors belong to the start of a step, so compare them with the previous reference.
    lag = float(np.linalg.norm(sensors[1:, 3:6] - timed.tool[:-1], axis=1).max())
    result = Outcome(**{**asdict(result), "violations": result.violations, "tracking_m": round(lag, 6)})
    return result, (timed, states, sensors) if trace else None


def blocks(obstacle: Obstacle, a: XY, b: XY, radius=DIAMETER_M / 2) -> bool:
    """Does a straight carry push at least 8 mm of the part through the post's inscribed circle?"""
    a, b, c = (np.array(p, float) for p in (a, b, obstacle.center))
    t = np.clip((c - a) @ (b - a) / ((b - a) @ (b - a)), 0, 1)
    return dist(a + t * (b - a), c) <= obstacle.half + radius - 0.008


def scenes(seed: int, count: int = COUNT, *, stream: int = 1, objects=OBJECTS):
    """L1 and L2 share these scenes. Only geometry decides which are kept, never an outcome."""
    rng = np.random.default_rng([seed, stream])
    made = 0
    while made < count:
        side = 1 if made % 2 else -1
        start = rng.uniform([0.42, 0.13], [0.58, 0.24]) * (1, side)
        goal = (rng.uniform([0.42, 0.13], [0.58, 0.24]) * (1, -side)).round(3)
        observed = (start + rng.normal(0, 0.0012, 2)).round(3)
        if not blocks(POST, start, goal):
            continue
        obs = Observation(tuple(observed.tolist()), tuple(goal.tolist()))
        yield Scene(f"{seed}-{stream}-{made:02}", obs, tuple(start.tolist()), *objects[made % len(objects)])
        made += 1


def demonstrate(arm: Arm, obs: Observation, obstacle: Obstacle | None = None) -> Motion:
    """Scripted demonstrator: straight, or around the base side of the post. Not a planner."""
    a, b = np.array(obs.start), np.array(obs.goal)
    via = [a + (b - a) * f for f in (1 / 3, 2 / 3)]
    if obstacle:
        x, y = obstacle.center
        side = 1 if a[1] > y else -1
        via = [np.array((x - 0.105, y + side * 0.065)), np.array((x - 0.105, y - side * 0.065))]
    draft = Motion(obs.start, obs.goal, tuple(tuple(p.tolist()) for p in via), LIFT, 1.0)
    return Motion(draft.pick, draft.place, draft.via, LIFT, shortest_travel(arm, draft))


TASKS = (
    # name, arm, obstacle present, demonstrator sees it, must succeed
    ("source_L1", SIX, None, None, True),
    ("target_L1", SEVEN, None, None, True),
    ("target_L2", SEVEN, POST, POST, True),
    ("target_L2_straight", SEVEN, POST, None, False),
)


def run(out: Path, seed=PILOT_SEED, count=COUNT):
    """Write one pilot. Every trial is kept, including failures."""
    out.mkdir(parents=True, exist_ok=False)
    start = perf_counter()
    trials, cells = [], []
    pool = list(scenes(seed, count))
    for name, arm, obstacle, known, required in TASKS:
        rows = []
        for scene in pool:
            motion = demonstrate(arm, scene.observation, known)
            outcome, _ = execute(arm, scene, motion, obstacle)
            rows.append({"task": name, "arm": arm.name, "scene": asdict(scene), "motion": asdict(motion),
                         "outcome": asdict(outcome)})
        trials += rows
        results = [r["outcome"] for r in rows]
        wins = sum(r["success"] for r in results)
        bad = sum(bool(r["violations"]) for r in results)
        blocked = sum("part_post" in r["violations"] or "arm_post" in r["violations"] for r in results)
        passed = wins == count and not bad if required else blocked == count and not wins
        cells.append({
            "task": name, "arm": arm.name, "n": count, "successes": wins, "violation_scenes": bad,
            "expected": "all_succeed" if required else "all_hit_the_post", "passes": passed,
            "reasons": dict(Counter(r["reason"] for r in results)),
            "violations": dict(Counter(v for r in results for v in r["violations"])),
            "max_final_error_mm": round(1000 * max(r["final_error_m"] or 0 for r in results), 3),
            "max_tracking_mm": round(1000 * max(r["tracking_m"] or 0 for r in results), 3),
            "max_speed_fraction": max(r["peak_speed"] for r in results),
            "max_torque_fraction": max(r["peak_torque"] for r in results),
            "demonstration_s": round(sum(r["duration_s"] for r in results), 3),
        })
    models = {}
    for _, arm, obstacle, _, _ in TASKS:
        key = arm.name + ("+post" if obstacle else "")
        path = out / f"{key}.xml"
        if not path.exists():
            path.write_text(cell_xml(arm, *OBJECTS[0], obstacle).strip() + "\n", encoding="utf-8", newline="\n")
            models[key] = hashlib.sha256(path.read_bytes()).hexdigest()
    summary = {
        "schema": "brown.workcell.v0.7-m2",
        "scope": "SIMULATION_ONLY",
        "physical_reuse": "BLOCKED",
        "model_origin": "AUTHORED_FOR_THIS_REPOSITORY",
        "status": "PASSED" if all(c["passes"] for c in cells) else "BLOCKED",
        "seed": seed,
        "cells": cells,
        "arms": [asdict(a) for a in (SIX, SEVEN)],
        "obstacle": asdict(POST),
        "objects_kg_friction": OBJECTS,
        "tolerances": {"range_rad": RANGE_TOLERANCE, "torque_fraction": TORQUE_SATURATION},
        "models_sha256": models,
        "runtime": {"python": platform.python_version(), "os": platform.system(),
                    "mujoco": mujoco.__version__, "numpy": np.__version__,
                    "elapsed_s": round(perf_counter() - start, 3)},
    }
    with (out / "trials.jsonl").open("x", encoding="utf-8", newline="\n") as f:
        for row in trials:
            f.write(json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n")
    with (out / "summary.json").open("x", encoding="utf-8", newline="\n") as f:
        json.dump(summary, f, indent=2, allow_nan=False)
        f.write("\n")
    return summary
