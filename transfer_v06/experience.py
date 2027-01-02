"""v0.7 M3: source log -> observed transition -> decision for one target.

Three separate records: what the source log shows (`Transition`), what that means for a
target arm (`Decision`) and, elsewhere, what an independent trial found. Neither type here
can hold an outcome. An unobserved value stays None; it is never read as zero or false.
"""

import hashlib
import json
from dataclasses import asdict, dataclass, replace
from math import dist

import numpy as np

from . import cargo as c
from . import planner
from .alignment import MAX_GAP_S
from .arms import Arm, CubicSpline, Motion, route, smooth
from .evidence import COMMON, XY, XYZ, Episode, Sample, carry
from .simulator import DT, HALF_HEIGHT

RESOLUTION = 0.0005  # m, recorder
# Shift compares two objects at two times: four rounded points, each off by half a step per axis.
SHIFT_ERROR = 4 * (RESOLUTION / 2) * 2**0.5
STILL_S = 0.25
STILL_M = 0.002
GOAL_M = 0.010
COMMAND_M = 0.005  # recorded command against observed motion
SMOOTH_S = 0.30  # window of the local cubic fit that gives acceleration
STAGES = ("before", "lift", "carry", "lower", "after")


@dataclass(frozen=True)
class Record:
    """One source demonstration on the table frame and one clock. There is no outcome field."""

    id: str
    device: str
    item: int
    goal: XY
    command: Motion
    time: tuple[float, ...]
    tool: tuple[XYZ | None, ...]
    part: tuple[XYZ | None, ...]
    disc: tuple[XYZ | None, ...]
    left: tuple[bool | None, ...]
    right: tuple[bool | None, ...]

    def digest(self) -> str:
        return hashlib.sha256(json.dumps(asdict(self), separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True)
class Target:
    """Published facts about the target job. None means nobody supplied it."""

    arm: Arm
    obstacle: object | None
    diameter: float | None = 0.036
    load: float | None = 0.12  # kg, upper bound for cylinder and disc
    cargo_tolerance: float | None = c.SHIFT_LIMIT


@dataclass(frozen=True)
class Transition:
    record: str
    sha256: str
    stages: dict  # name -> (first row, last row), or None when not observed
    delta: XY | None = None  # cylinder, first to last held row
    rise: float | None = None
    goal_error: float | None = None
    cargo_shift: float | None = None  # largest horizontal move of the disc on the cylinder
    cargo_fell: bool | None = None  # left its seat vertically
    cargo_moved_in: str | None = None  # first stage in which it clearly moved
    peak_acceleration: float | None = None  # m/s^2, tool during the carry
    problems: tuple[str, ...] = ()


@dataclass(frozen=True)
class Decision:
    record: str
    sha256: str
    target: str
    verdict: str
    reasons: tuple[str, ...]
    kept: tuple[str, ...] = ()
    changed: tuple[str, ...] = ()
    excluded: tuple[str, ...] = ()
    needs: tuple[str, ...] = ()
    checks: dict | None = None
    motion: Motion | None = None  # a simulated proposal, never a physical command
    scope: str = "SIMULATION_ONLY"

    @property
    def teaches(self) -> bool:
        """Only a fully observed and checked demonstration may become a training row."""
        return self.verdict in ("REUSABLE", "ADAPTABLE")


def record(name: str, device: str, item: int, goal: XY, command: Motion, readings: np.ndarray, *, hz=50) -> Record:
    """Recorder: rounds positions to 0.5 mm and keeps two contact switches. `readings` has
    one row per physics step: tool, cylinder, disc, left force, right force."""
    rows = readings[:: round(1 / hz / DT)]

    def points(k):
        return tuple(tuple(p) for p in (np.round(rows[:, k : k + 3] / RESOLUTION) * RESOLUTION).round(6).tolist())

    times = tuple((np.arange(len(rows)) / hz).round(6).tolist())
    return Record(name, device, item, goal, command, times, points(0), points(3), points(6),
                  tuple((rows[:, 9] > 0.1).tolist()), tuple((rows[:, 10] > 0.1).tolist()))


def _array(points):
    return np.array([[np.nan] * 3 if p is None else p for p in points], float)


def acceleration(time, xy) -> float | None:
    """Peak of the second derivative of a sliding cubic fit. Needs one full window."""
    half = SMOOTH_S / 2 + 1e-9
    peak = None
    for t in time:
        near = np.abs(time - t) <= half
        if t - half > time[0] - 2e-9 and t + half < time[-1] + 2e-9 and near.sum() >= 5:
            x = time[near] - t
            fit = np.linalg.lstsq(np.vander(x, 4), xy[near], rcond=None)[0]
            value = float(np.linalg.norm(2 * fit[1]))
            peak = value if peak is None else max(peak, value)
    return peak


def observe(log: Record) -> Transition:
    """Find the one carry and describe what was seen before, during and after it."""
    sha, empty = log.digest(), dict.fromkeys(STAGES)

    def unusable(*problems):
        return Transition(log.id, sha, empty, problems=problems)

    time = np.array(log.time, float)
    channels = (log.tool, log.part, log.disc, log.left, log.right)
    if len(time) < 2 or any(len(x) != len(time) for x in channels):
        return unusable("unequal_channel_lengths")
    if not np.isfinite(time).all() or (np.diff(time) <= 0).any():
        return unusable("non_increasing_time")
    rows = zip(log.time, log.part, log.tool, log.left, log.right, strict=True)
    event = carry(Episode(log.id, COMMON, None, None, tuple(Sample(*r) for r in rows)), max_gap=MAX_GAP_S)
    if event is None:
        return unusable("no_observed_carry")
    first, last = event.first, event.last
    part, disc, tool = _array(log.part), _array(log.disc), _array(log.tool)
    joined = np.diff(time) <= MAX_GAP_S  # row i connects to i + 1
    untouched = np.array([a is False and b is False for a, b in zip(log.left, log.right, strict=True)])
    seen = np.isfinite(part).all(1)

    def still(rows):
        """Released, standing still and recorded without a break for long enough?"""
        a, b = rows[0], rows[-1]
        return (time[b] - time[a] >= STILL_S - 1e-9 and joined[a:b].all() and untouched[rows].all()
                and seen[rows].all() and np.linalg.norm(part[rows] - part[b], axis=1).max() <= STILL_M)

    stages, problems = dict(empty), []
    # The shortest run of rows that covers the whole quarter second, at either end.
    start = np.arange(min(np.searchsorted(time, time[0] + STILL_S - 1e-9) + 1, len(time)))
    if start[-1] < first and still(start) and joined[:first].all():
        stages["before"] = (0, first - 1)
    else:
        problems.append("start_unobserved")
    height = part[first : last + 1, 2]
    high = first + np.flatnonzero(height >= height.max() - STILL_M)
    stages["lift"], stages["carry"] = (first, int(high[0])), (int(high[0]), int(high[-1]))
    stages["lower"] = (int(high[-1]), last)
    if (part[last, 2] - HALF_HEIGHT) > 2 * STILL_M:
        # Support was lost, or the record broke, before the cylinder came down.
        stages["lower"] = None
        problems.append("lowering_unobserved")
    end = np.arange(max(np.searchsorted(time, time[-1] - STILL_S + 1e-9, side="right") - 1, 0), len(time))
    goal_error = None
    if end[0] > last and still(end) and joined[last:].all() and abs(part[-1, 2] - HALF_HEIGHT) <= STILL_M:
        stages["after"] = (last + 1, len(time) - 1)
        goal_error = float(dist(part[-1, :2], log.goal))
    else:
        problems.append("release_unobserved")

    shift = fallen = moved = None
    gap = disc - part
    if not np.isfinite(gap).all():
        problems.append("cargo_unobserved")
    elif stages["before"]:
        slid = np.linalg.norm(gap[:, :2] - np.median(gap[start, :2], axis=0), axis=1)
        fell = np.abs(gap[:, 2] - c.SEAT) > c.FELL
        shift, fallen = float(slid.max()), bool(fell.any())
        clear = np.flatnonzero(fell | (slid > 2 * SHIFT_ERROR))
        if len(clear):
            moved = next((n for n, s in stages.items() if s and s[0] <= clear[0] <= s[1]), None)
    a, b = stages["carry"]
    peak = acceleration(time[a : b + 1], tool[a : b + 1, :2])
    if peak is None:
        problems.append("carry_too_short")
    return Transition(
        log.id, sha, stages, tuple(float(x) for x in part[last, :2] - part[first, :2]), event.rise_m,
        goal_error, shift, fallen, moved, peak, tuple(problems),
    )


def corroborated(log: Record, seen: Transition) -> bool:
    """Does the logged command describe the motion that was observed?

    Positions are compared directly. Differentiating 0.5 mm steps twice reads slow carries
    as up to 28% faster than they were at 25 Hz, so acceleration is not used here.
    """
    cmd = log.command
    first, last = seen.stages["lift"][0], seen.stages["lower"][1]
    time, tool = np.array(log.time[first : last + 1]), _array(log.tool[first : last + 1])[:, :2]
    starts = np.arange(time[0], time[-1] - cmd.travel + 1e-9, 0.01)
    if not len(starts):
        return False
    path = route(cmd)
    curve = CubicSpline(np.linspace(0, 1, len(path)), path)
    progress = np.clip((time - starts[:, None]) / cmd.travel, 0, 1)
    miss = np.linalg.norm(curve(smooth(progress)[0]) - tool, axis=2).max(axis=1)
    return bool(miss.min() <= COMMAND_M)


def decide(log: Record, seen: Transition, target: Target, *, limit=planner.LIMIT) -> Decision:
    """Contradictions first, then missing evidence, then whether the motion must change."""
    arm = target.arm

    def verdict(name, *reasons, **more):
        return Decision(log.id, seen.sha256, arm.name, name, tuple(reasons), **more)

    if seen.record != log.id or seen.sha256 != log.digest():
        return verdict("INSUFFICIENT_EVIDENCE", "transition_of_another_record", needs=("matching_transition",))
    checks = {
        "opening_m": [target.diameter, arm.opening], "load_kg": [target.load, arm.payload],
        "cargo_shift_m": [seen.cargo_shift, target.cargo_tolerance],
    }
    if target.diameter is not None and target.diameter >= arm.opening:
        return verdict("INCOMPATIBLE", "gripper_opening", excluded=STAGES, checks=checks)
    if target.load is not None and target.load > arm.payload:
        return verdict("INCOMPATIBLE", "payload", excluded=STAGES, checks=checks)
    unknown = [k for k in ("diameter", "load", "cargo_tolerance") if getattr(target, k) is None]
    if unknown:
        return verdict("INSUFFICIENT_EVIDENCE", "unknown_object_spec", needs=tuple(unknown), checks=checks)
    if seen.stages["carry"] is None:
        return verdict("INSUFFICIENT_EVIDENCE", *seen.problems, needs=("continuous_carry",), checks=checks)

    observed = tuple(n for n in STAGES if seen.stages[n])
    partial = list(seen.problems)
    bad = {n for n in STAGES if not seen.stages[n]}
    if seen.goal_error is not None and seen.goal_error > GOAL_M:
        partial.append("goal_missed")
        bad.add("after")
    if seen.cargo_shift is None:
        bad.add("carry")
        partial += [] if "cargo_unobserved" in partial or "start_unobserved" in partial else ["cargo_unobserved"]
    elif seen.cargo_fell or seen.cargo_shift > target.cargo_tolerance + SHIFT_ERROR:
        partial.append("cargo_moved")
        bad |= set(STAGES[STAGES.index(seen.cargo_moved_in or "carry") :])
    elif seen.cargo_shift > target.cargo_tolerance - SHIFT_ERROR:
        partial.append("cargo_move_within_measurement_error")
        bad.add("carry")
    # A carry that was cut short cannot be compared with the whole command.
    if seen.peak_acceleration is not None and seen.stages["lower"] and not corroborated(log, seen):
        partial.append("command_contradicts_observation")
        bad.add("carry")
    if partial:
        return verdict("PARTIAL", *partial, kept=tuple(n for n in observed if n not in bad),
                       excluded=tuple(n for n in STAGES if n in bad), needs=tuple(partial), checks=checks)

    # The recorded motion itself, on the target arm and map.
    blocked = planner.check(arm, log.command, target.obstacle)
    if blocked is None:
        return verdict("REUSABLE", "inside_every_checked_limit", kept=STAGES, checks=checks, motion=log.command)
    found = planner.search(arm, log.command.pick, log.command.place, log.command.lift, target.obstacle, limit=limit)
    if found.motion is None:
        return verdict("INSUFFICIENT_EVIDENCE", found.reason, blocked, needs=("feasible_route",), checks=checks)
    # Keep the constraint the source demonstrated: the disc stayed on at this acceleration.
    # It comes from the command, which the observed positions have confirmed.
    shown = c.unit_acceleration(log.command) / log.command.travel**2
    calm = float(np.sqrt(c.unit_acceleration(found.motion) / shown))
    motion = replace(found.motion, travel=max(c.grid(calm), found.motion.travel))
    again = planner.check(arm, motion, target.obstacle)
    if again:
        return verdict("INSUFFICIENT_EVIDENCE", again, blocked, needs=("feasible_route",), checks=checks)
    changed = ("carry_route",) * (found.candidate > 0) + ("carry_time",)
    checks["peak_acceleration_m_s2"] = [c.unit_acceleration(motion) / motion.travel**2, shown]
    return verdict("ADAPTABLE", blocked, kept=("before", "lift", "lower", "after"), changed=changed,
                   checks=checks, motion=motion)
