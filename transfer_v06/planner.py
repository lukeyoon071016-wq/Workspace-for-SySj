"""One deterministic route search shared by every method, with a geometric collision check.

It knows the arm sheet, the map and the cylinder's published size. It knows nothing about
the loose disc, demonstrations or outcomes.
"""

from dataclasses import dataclass, replace

import numpy as np

from . import cargo as c
from . import workcell as w
from .arms import GRASP_Z, Arm, Motion, Refusal, plan, shortest_travel
from .evidence import XY
from .policy import DIAMETER_M
from .simulator import HALF_HEIGHT, mujoco

MARGIN = 0.005  # m added to every side of the post
EVERY = 5  # physics steps between checked poses: at most 5 mm of tool travel
REACH = (0.075, 0.105, 0.135)  # m between the post centre and the detour line
SHOULDER = (0.045, 0.065, 0.085)  # m before and after the post centre
LIMIT = 1 + 2 * len(REACH) * len(SHOULDER)
ALLOWED = ({"left", "part"}, {"right", "part"}, {"part", "table"})


@dataclass(frozen=True)
class Found:
    motion: Motion | None  # timed at the arm's own limit
    reason: str  # "found", "no_path" or "PLANNER_TIMEOUT"
    candidate: int | None
    refused: tuple[tuple[int, str], ...]  # candidate -> why, among those that could have won


def collision(arm: Arm, motion: Motion, obstacle) -> str | None:
    """First forbidden contact along the whole sequence, or None. Static poses, no dynamics."""
    timed = plan(arm, motion)
    grown = replace(obstacle, half=obstacle.half + MARGIN) if obstacle else None
    model = w.model_for(arm, 0.1, 1.0, grown)
    data, n = mujoco.MjData(model), len(arm.joints)
    held, free = timed.marks["grip"], timed.marks["open"]
    names = [model.geom(i).name for i in range(model.ngeom)]
    for i in range(0, len(timed.position), EVERY):
        if i < held:
            part = (*motion.pick, HALF_HEIGHT)
        elif i < free:
            part = timed.tool[i] + (0, 0, HALF_HEIGHT - GRASP_Z)
        else:
            part = (*motion.place, HALF_HEIGHT)
        gap = DIAMETER_M / 2 if held <= i < free else arm.opening / 2
        data.qpos[:] = [*timed.position[i], gap, gap, *part, 1, 0, 0, 0]
        mujoco.mj_fwdPosition(model, data)
        for k in range(data.ncon):
            if data.contact[k].dist <= 0:
                pair = {names[g] for g in data.contact[k].geom}
                if pair not in ALLOWED:
                    return "hits_" + ("post" if "post" in pair else "+".join(sorted(pair)))
    return None


def routes(pick: XY, place: XY, obstacle):
    """Straight line first, then detours on both sides of the post."""
    a, b = np.array(pick, float), np.array(place, float)
    yield tuple(tuple((a + (b - a) * f).tolist()) for f in (1 / 3, 2 / 3))
    if obstacle:
        x, y = obstacle.center
        way = 1 if a[1] > b[1] else -1
        for side in (-1, 1):
            for reach in REACH:
                for shoulder in SHOULDER:
                    yield (x + side * reach, y + way * shoulder), (x + side * reach, y - way * shoulder)


def check(arm: Arm, motion: Motion, obstacle) -> str | None:
    try:
        return collision(arm, motion, obstacle)
    except Refusal as error:
        return str(error)


def search(arm: Arm, pick: XY, place: XY, lift: float, obstacle=None, *, limit=LIMIT) -> Found:
    """Least travel time, then length, then candidate number among the routes that pass."""
    best, refused, tried = None, [], 0
    for number, via in enumerate(routes(pick, place, obstacle)):
        if tried == limit:
            if best is None:
                return Found(None, "PLANNER_TIMEOUT", None, tuple(refused))
            break
        tried += 1
        motion = Motion(tuple(pick), tuple(place), via, lift, 1.0)
        try:
            motion = replace(motion, travel=shortest_travel(arm, motion))
            key = motion.travel, round(c.length(motion), 9), number
            if best and key > best[0]:
                continue  # cannot win, so its collisions do not matter
            reason = collision(arm, motion, obstacle)
        except Refusal as error:
            reason = str(error)
        if reason:
            refused.append((number, reason))
            continue
        best = key, motion
    if best is None:
        return Found(None, "no_path", None, tuple(refused))
    return Found(best[1], "found", best[0][2], tuple(refused))
