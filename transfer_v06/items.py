"""v0.7 main task: eight labelled items, each with its own hidden sliding limit.

The item label is public. How hard the item may be accelerated is not; it can only be
inferred from demonstrations of that item. Carrying everything slowly does not pass,
because a carry far below the item's own limit is scored as too slow.
"""

from dataclasses import dataclass, replace
from math import dist, exp, log

import numpy as np

from . import cargo as c
from . import workcell as w
from .arms import SEVEN, Arm, Motion, shortest_travel
from .evidence import Observation
from .policy import Ridge
from .simulator import Scene

ITEMS = 8
FRICTION = (0.025, 0.100)  # a fourfold range, so no single pace suits every item
SLOW = 1.4  # times the fastest carry that neither slides nor exceeds an arm limit
SOURCE_PER_ITEM = 4
RUSHED, RUSHED_PACE = 10, (1.1, 1.5)  # of the 32 source demonstrations
BUDGETS = (0, 1, 2, 4, 8, 16, 24, 32)
SOURCE, TEST, TARGET = 11, 12, 13  # random streams


@dataclass(frozen=True)
class Task:
    scene: Scene
    item: int


@dataclass(frozen=True)
class Demo:
    task: Task
    motion: Motion
    post: bool
    outcome: c.Outcome  # a method may read it only if the contract grants it


def frictions(seed: int) -> list[float]:
    """One value from each of eight equal log-spaced bands, in random item order."""
    rng = np.random.default_rng([seed, 93])
    low, high = np.log(FRICTION)
    bands = (rng.permutation(ITEMS) + rng.uniform(size=ITEMS)) / ITEMS
    return np.exp(low + (high - low) * bands).tolist()


def tasks(seed: int, stream: int, count: int, *, objects=w.OBJECTS) -> list[Task]:
    """M2 scenes with items in shuffled blocks, so every eight tasks cover every item once."""
    rng = np.random.default_rng([seed, stream, 94])
    order = np.concatenate([rng.permutation(ITEMS) for _ in range(-(-count // ITEMS))])[:count]
    return [Task(s, int(i)) for s, i in zip(w.scenes(seed, count, stream=stream, objects=objects), order, strict=True)]


def fastest(arm: Arm, motion: Motion, slip: float) -> float:
    return max(float(np.sqrt(c.unit_acceleration(motion) / (slip * c.G))), shortest_travel(arm, motion))


def execute(arm: Arm, task: Task, motion: Motion | None, slips: list[float], obstacle=None) -> c.Outcome:
    slip = slips[task.item]
    result = c.execute(arm, task.scene, motion, slip, obstacle)
    if result.success and motion.travel > SLOW * fastest(arm, motion, slip):
        return replace(result, success=False, reason="too_slow")
    return result


def hurried(seed: int, stream: int, count: int, rushed: int) -> dict[int, float]:
    """Position in the list -> pace of the demonstrations that go past the sliding limit."""
    rng = np.random.default_rng([seed, stream, 95])
    return {int(i): float(rng.uniform(*RUSHED_PACE)) for i in rng.choice(count, rushed, replace=False)}


def demonstrations(seed: int, arm: Arm, stream: int, count: int, *, obstacle=None, rushed=0,
                   draft=w.demonstrate) -> list[Demo]:
    """Operators know their item. `rushed` of them go past its sliding limit and are kept."""
    slips = frictions(seed)
    paces = c.paces(seed, stream, count)
    for i, pace in hurried(seed, stream, count, rushed).items():
        paces[i] = pace
    rows = []
    for task, pace in zip(tasks(seed, stream, count), paces, strict=True):
        motion = c.demonstrate(arm, task.scene.observation, slips[task.item], pace, obstacle, draft)
        rows.append(Demo(task, motion, obstacle is not None, execute(arm, task, motion, slips, obstacle)))
    return rows


def features(obs: Observation, item: int, post: bool) -> list[float]:
    label = [0.0] * ITEMS
    label[item] = 1.0
    return [10 * x for x in (*obs.start, *obs.goal, dist(obs.start, obs.goal))] + [float(post), *label]


def fit(rows: list[Demo]) -> Ridge | None:
    """The learner every method shares: offsets from the observed points, and log mean speed."""
    if not rows:
        return None
    x, y = [], []
    for r in rows:
        obs, m = r.task.scene.observation, r.motion
        x.append(features(obs, r.task.item, r.post))
        y.append([*np.subtract(m.pick, obs.start), *np.subtract(m.place, obs.goal), log(c.length(m) / m.travel)])
    return Ridge(alpha=0.01, solver="svd").fit(x, y)


def propose(model: Ridge | None, task: Task, arm: Arm = SEVEN, obstacle=w.POST, draft=w.demonstrate) -> Motion | None:
    """Predict, then take the shared route. It reads the observation and the label only."""
    if model is None:
        return None
    obs = task.scene.observation
    a, b, p, q, speed = model.predict([features(obs, task.item, obstacle is not None)])[0].tolist()
    seen = Observation((obs.start[0] + a, obs.start[1] + b), (obs.goal[0] + p, obs.goal[1] + q))
    motion = draft(arm, seen, obstacle)
    return c.with_time(arm, motion, min(c.length(motion) / exp(speed), 8.0))


def arrived(result: c.Outcome) -> bool:
    """What a conventional log check sees: the cylinder was carried and ended at the goal."""
    return result.success or result.reason in ("disc_shift", "disc_drop", "arm_disc", "too_slow")
