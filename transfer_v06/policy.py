"""One task-space imitation model; no access to scene truth or outcome labels."""

from dataclasses import dataclass
from math import atan2, dist, hypot, isfinite

from sklearn.linear_model import Ridge

from .evidence import COMMON, GANTRY, POLAR, XY, Carry, Command, Episode, Observation

GRASP_Z = 0.028
DIAMETER_M = 0.036
RATED_LOAD_KG = 0.12  # object family specification, not a particular rollout's mass


@dataclass(frozen=True)
class Device:
    mapping: str
    first_axis: tuple[float, float]
    second_axis: tuple[float, float]
    max_z: float
    opening: float
    payload: float
    speed: float
    yaw_rate: float | None = None

    def ik(self, xy: XY) -> XY:
        x, y = xy
        if self.mapping == POLAR:
            return atan2(y, x), hypot(x, y)
        if self.mapping == GANTRY:
            return xy
        raise ValueError("unknown device")

    def reaches(self, xy: XY) -> bool:
        a, b = self.ik(xy)
        return (
            self.first_axis[0] <= a <= self.first_axis[1]
            and self.second_axis[0] <= b <= self.second_axis[1]
        )

    def min_travel(self, pick: XY, place: XY) -> float:
        # Peak slope of the cubic time law is 1.5. For RPP, bound arc speed
        # using the larger endpoint radius over the joint-linear path.
        if self.mapping == POLAR:
            a, r = self.ik(pick)
            b, s = self.ik(place)
            length = hypot(s - r, max(r, s) * (b - a))
            return max(0.45, 1.5 * length / self.speed, 1.5 * abs(b - a) / self.yaw_rate)
        return max(0.45, 1.5 * dist(pick, place) / self.speed)

    def violation(self, cmd: Command) -> str | None:
        if not self.reaches(cmd.pick) or not self.reaches(cmd.place):
            return "outside_workspace"
        if not 0 < cmd.lift <= self.max_z - GRASP_Z:
            return "lift_out_of_range"
        if not 0.1 <= cmd.travel <= 5:
            return "invalid_travel_time"
        return None


SOURCE = Device(GANTRY, (0.10, 0.55), (-0.29, 0.29), 0.20, 0.070, 0.20, 0.68)
TARGET = Device(POLAR, (-1.1, 1.1), (0.14, 0.55), 0.17, 0.064, 0.15, 0.42, 1.5)


def demonstrate(device: Device, obs: Observation) -> Command:
    return Command(obs.start, obs.goal, 0.085, device.min_travel(obs.start, obs.goal))


@dataclass(frozen=True)
class Decision:
    status: str
    reason: str
    command: Command | None = None


def transfer(
    log: Episode, event: Carry | None, device: Device = TARGET, *, diameter=DIAMETER_M, load=RATED_LOAD_KG
) -> Decision:
    if log.mapping != COMMON or event is None or event.source != log.id:
        return Decision("NEEDS_EVIDENCE", "no_linked_carry")
    if any(v is None or not isfinite(v) or v <= 0 for v in (diameter, load)):
        return Decision("NEEDS_EVIDENCE", "unknown_object_spec")
    if diameter >= device.opening:
        return Decision("INCOMPATIBLE", "gripper_opening")
    if load > device.payload:
        return Decision("INCOMPATIBLE", "payload")
    pick = log.command.pick
    place = (pick[0] + event.delta_m[0], pick[1] + event.delta_m[1])
    duration = max(log.command.travel, device.min_travel(pick, place))
    cmd = Command(pick, place, event.rise_m, duration)
    error = device.violation(cmd)
    if error:
        return Decision("INCOMPATIBLE", error)
    return Decision("SIMULATION_ONLY", "candidate_in_envelope", cmd)


@dataclass(frozen=True)
class Example:
    id: str
    observation: Observation
    command: Command


def generic_source(raw: Episode) -> Example:
    """B: conventional field mapping for the known PPP table frame, mm and ms."""
    if raw.mapping != GANTRY:
        raise ValueError("expected a PPP source recording")

    def xy(point):
        x, y = point
        return x * 0.001, y * 0.001

    obs, cmd = raw.observation, raw.command
    return Example(
        raw.id,
        Observation(xy(obs.start), xy(obs.goal)),
        Command(xy(cmd.pick), xy(cmd.place), cmd.lift * 0.001, cmd.travel * 0.001),
    )


def _features(obs: Observation):
    # A fixed table scale; no statistics from validation or test scenes.
    return [10 * x for x in (*obs.start, *obs.goal, dist(obs.start, obs.goal))]


def fit(rows: list[Example]) -> Ridge | None:
    if not rows:
        return None
    x = [_features(r.observation) for r in rows]
    y = [[*r.command.pick, *r.command.place, r.command.lift, r.command.travel] for r in rows]
    return Ridge(alpha=0.01, solver="svd").fit(x, y)


def predict(model: Ridge | None, obs: Observation) -> Command | None:
    if model is None:
        return None
    a, b, c, d, h, t = model.predict([_features(obs)])[0].tolist()
    return Command((a, b), (c, d), h, t)
