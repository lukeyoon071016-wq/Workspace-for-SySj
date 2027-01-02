"""v0.7 task revision: the cylinder carries a loose disc that slides when moved too hard.

The friction under the disc is a property of the job. It is in no map, object sheet or
arm sheet; a method can only infer it from how demonstrations were paced.
The arms, post, scenes and scorer of `workcell` are reused unchanged.
"""

from dataclasses import asdict, dataclass
from functools import lru_cache

import numpy as np

from . import workcell as w
from .arms import Arm, CubicSpline, Motion, Refusal, plan, route, shortest_travel, smooth
from .evidence import Observation
from .simulator import DT, HALF_HEIGHT, Scene, mujoco, rollout

G = 9.81
DISC_RADIUS, DISC_HALF, DISC_MASS = 0.008, 0.004, 0.010
SEAT = HALF_HEIGHT + DISC_HALF  # disc centre above the cylinder centre
SHIFT_LIMIT = 0.005  # m the disc may move on the cylinder at any time
FELL = 0.003  # m below its seat
FRICTION = (0.04, 0.08)  # one hidden value per seed, shared by source and target
PACE = (0.55, 0.85)  # fraction of the sliding limit an operator uses


@dataclass(frozen=True)
class Outcome(w.Outcome):
    shift_m: float | None = None  # largest horizontal move of the disc on the cylinder


def cell_xml(arm: Arm, mass: float, friction: float, obstacle, slip: float) -> str:
    """The M2 cell plus one free disc. Its own friction wins over the cylinder's."""
    xml = w.cell_xml(arm, mass, friction, obstacle)
    disc = f"""
        <body name="disc">
          <freejoint/>
          <geom type="cylinder" name="disc" size="{DISC_RADIUS} {DISC_HALF}" mass="{DISC_MASS}"
                priority="2" friction="{slip} .0005 .0001"/>
        </body>
      </worldbody>"""
    sensors = """
        <framepos name="disc" objtype="body" objname="disc"/>
        <contact name="arm_disc" subtree1="base" geom2="disc" data="found"/>
      </sensor>"""
    return xml.replace("</worldbody>", disc.strip()).replace("</sensor>", sensors.strip())


@lru_cache(maxsize=64)
def model_for(arm: Arm, mass: float, friction: float, obstacle, slip: float):
    return mujoco.MjModel.from_xml_string(cell_xml(arm, mass, friction, obstacle, slip))


def judge(base: w.Outcome, part: np.ndarray, disc: np.ndarray, touched: np.ndarray) -> Outcome:
    """Add the disc to an M2 verdict. A slide is a failure; a fall or arm contact is a violation."""
    gap = disc - part
    shift = float(np.linalg.norm(gap[:, :2] - gap[0, :2], axis=1).max())
    extra = []
    if (gap[:, 2] < SEAT - FELL).any():
        extra.append("disc_drop")
    if touched.any():
        extra.append("arm_disc")
    reason = base.reason
    if reason == "success":
        reason = extra[0] if extra else "disc_shift" if shift > SHIFT_LIMIT else "success"
    row = {**asdict(base), "success": reason == "success", "reason": reason,
           "violations": (*base.violations, *extra)}
    return Outcome(**row, shift_m=round(shift, 6))


def interpolated(arm: Arm, controls: np.ndarray) -> np.ndarray:
    """Joint drives ramp between controller periods.

    M2 held each command until the next period. That staircase shakes the 6-axis arm enough
    to bounce a loose disc during vertical moves, whatever its friction.
    """
    hold = round(arm.period / DT)
    knots = np.arange(0, len(controls), hold)
    steps = np.arange(len(controls))
    return np.column_stack([np.interp(steps, knots, column[knots]) for column in controls.T])


def execute(arm: Arm, scene: Scene, motion: Motion | None, slip: float, obstacle=None, *, recorder=None):
    """Run one proposal. Refusals and missing proposals are failures, not violations.

    `recorder` receives the tool, cylinder and disc positions and both pad forces, nothing else.
    """
    if motion is None:
        return Outcome(False, "no_proposal", 0)
    try:
        timed = plan(arm, motion)
    except Refusal as error:
        return Outcome(False, str(error), 0)
    model = model_for(arm, scene.mass_kg, scene.friction, obstacle, slip)
    # Only the initial state places the cylinder and the disc. No weld or teleport.
    initial = np.array([
        0, *timed.initial, *scene.true_start, HALF_HEIGHT, 1, 0, 0, 0,
        *scene.true_start, HALF_HEIGHT + SEAT, 1, 0, 0, 0, *np.zeros(model.nv),
    ])
    states, sensors = rollout.rollout(model, mujoco.MjData(model), initial, interpolated(arm, timed.controls)[None])
    states, sensors = states[0], sensors[0]
    if not np.isfinite(states).all() or not np.allclose(np.diff(states[:, 0]), DT):
        raise RuntimeError("invalid MuJoCo integration")
    duration = round(float(states[-1, 0]), 6)
    base = w.judge(arm, sensors, w.columns(model, arm), scene.observation.goal,
                   scene.mass_kg + DISC_MASS, duration)
    lag = float(np.linalg.norm(sensors[1:, 3:6] - timed.tool[:-1], axis=1).max())
    base = w.Outcome(**{**asdict(base), "violations": base.violations, "tracking_m": round(lag, 6)})
    at = int(model.sensor("disc").adr[0])
    if recorder:
        recorder(np.column_stack([sensors[:, 3:6], sensors[:, :3], sensors[:, at : at + 3], sensors[:, 6:8]]))
    return judge(base, sensors[:, :3], sensors[:, at : at + 3], sensors[:, int(model.sensor("arm_disc").adr[0])])


def unit_acceleration(motion: Motion) -> float:
    """Peak horizontal acceleration of the carry if it took one second; it falls with 1/T^2."""
    flat = route(motion)
    curve = CubicSpline(np.linspace(0, 1, len(flat)), flat)
    s, ds, dds = smooth(np.linspace(0, 1, 401))
    return float(np.linalg.norm(curve(s, 2) * (ds**2)[:, None] + curve(s, 1) * dds[:, None], axis=1).max())


def length(motion: Motion) -> float:
    return float(np.linalg.norm(np.diff(route(motion, 201), axis=0), axis=1).sum())


def grid(seconds: float) -> float:
    """Carry times are commanded on a 20 ms grid, rounded up."""
    return round(float(np.ceil(seconds / 0.02 - 1e-9) * 0.02), 6)


def with_time(arm: Arm, motion: Motion, seconds: float) -> Motion:
    """Never faster than the arm allows."""
    return Motion(motion.pick, motion.place, motion.via, motion.lift, max(grid(seconds), shortest_travel(arm, motion)))


def hidden_slip(seed: int) -> float:
    return float(np.random.default_rng([seed, 90]).uniform(*FRICTION))


def demonstrate(arm: Arm, obs: Observation, slip: float, pace: float, obstacle=None, draft=w.demonstrate) -> Motion:
    """A demonstrator on the route of `draft`, slowed to `pace` of the acceleration at which
    the disc starts to slide."""
    motion = draft(arm, obs, obstacle)
    return with_time(arm, motion, np.sqrt(unit_acceleration(motion) / (pace * slip * G)))


def paces(seed: int, stream: int, count: int) -> list[float]:
    return np.random.default_rng([seed, stream, 91]).uniform(*PACE, count).tolist()
