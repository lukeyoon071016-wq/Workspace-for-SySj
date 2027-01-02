"""Native simulated logs -> common observations -> one carry candidate.

These types deliberately contain neither an outcome nor the simulator state.
Missing coordinates and missing tactile readings remain unknown.
"""

from dataclasses import dataclass
from math import dist, hypot, isfinite

XY = tuple[float, float]
XYZ = tuple[float, float, float]
GANTRY = "ppp.mm.ms.v1"
POLAR = "rpp.cm.s.y_minus_x.v1"
COMMON = "table.m.s.v1"


@dataclass(frozen=True)
class Observation:
    start: XY
    goal: XY


@dataclass(frozen=True)
class Command:
    pick: XY
    place: XY
    lift: float
    travel: float


@dataclass(frozen=True)
class Sample:
    time: float
    object_xyz: XYZ | None
    tool_xyz: XYZ | None
    left: bool | None
    right: bool | None


@dataclass(frozen=True)
class Episode:
    id: str
    mapping: str
    observation: Observation
    command: Command
    samples: tuple[Sample, ...]


def _finite(value):
    if type(value) not in (float, int) or not isfinite(value):
        raise ValueError("expected a finite number")
    return value


def _map(log: Episode, mapping: str, encode: bool) -> Episode:
    if mapping not in (GANTRY, POLAR):
        raise ValueError("unknown frame/units/clock")
    length, clock = (1000, 1000) if mapping == GANTRY else (100, 1)
    if not encode:
        length, clock = 1 / length, 1 / clock

    def xy(point):
        x, y = point
        x, y = _finite(x) * length, _finite(y) * length
        if mapping == POLAR:
            return (y, -x) if encode else (-y, x)
        return x, y

    def xyz(point):
        if point is None:
            return None
        x, y, z = point
        return *xy((x, y)), _finite(z) * length

    obs, action = log.observation, log.command
    if _finite(action.lift) <= 0 or _finite(action.travel) <= 0:
        raise ValueError("non-positive recorded lift or travel time")
    rows = []
    for row in log.samples:
        time = _finite(row.time) * clock
        if rows and time <= rows[-1].time:
            raise ValueError("non-increasing time")
        if any(v is not None and type(v) is not bool for v in (row.left, row.right)):
            raise ValueError("invalid tactile reading")
        rows.append(Sample(time, xyz(row.object_xyz), xyz(row.tool_xyz), row.left, row.right))
    if not rows:
        raise ValueError("no samples")
    return Episode(
        log.id,
        mapping if encode else COMMON,
        Observation(xy(obs.start), xy(obs.goal)),
        Command(xy(action.pick), xy(action.place), action.lift * length, action.travel * clock),
        tuple(rows),
    )


def native(log: Episode, mapping: str) -> Episode:
    if log.mapping != COMMON:
        raise ValueError("recorder expects common coordinates")
    return _map(log, mapping, True)


def translate(log: Episode) -> Episode:
    return _map(log, log.mapping, False)


@dataclass(frozen=True)
class Carry:
    source: str
    first: int
    last: int
    start_s: float
    end_s: float
    delta_m: XY
    rise_m: float
    status: str = "observed_candidate_only"


def carry(log: Episode, *, max_gap=0.060000001) -> Carry | None:
    """First continuous bilateral hold with tool proximity, lift and displacement."""
    if log.mapping != COMMON:
        raise ValueError("translate first")

    def candidate(start, end):
        a, b = log.samples[start], log.samples[end]
        x, y, z = a.object_xyz
        dx, dy = b.object_xyz[0] - x, b.object_xyz[1] - y
        rise = max(s.object_xyz[2] for s in log.samples[start : end + 1]) - z
        if b.time - a.time >= 0.25 and hypot(dx, dy) >= 0.040 and rise >= 0.025:
            return Carry(log.id, start, end, a.time, b.time, (dx, dy), rise)

    start = None
    for i, row in enumerate(log.samples):
        supported = (
            row.left is True
            and row.right is True
            and row.object_xyz is not None
            and row.tool_xyz is not None
            and dist(row.object_xyz, row.tool_xyz) <= 0.012
        )
        if start is not None and (not supported or row.time - log.samples[i - 1].time > max_gap):
            found = candidate(start, i - 1)
            if found:
                return found
            start = None
        if start is None and supported:
            start = i
    if start is not None:
        return candidate(start, len(log.samples) - 1)
    return None
