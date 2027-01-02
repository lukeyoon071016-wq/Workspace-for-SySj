"""Two authored serial arms, one inverse kinematics routine and one path timer.

Every dimension and limit below was written for this simulation. None of them is
a manufacturer's specification, and no external model file is used.
"""

from dataclasses import dataclass
from functools import lru_cache
from itertools import pairwise
from math import atan2, dist, pi

import numpy as np

from .evidence import XY
from .policy import GRASP_Z
from .simulator import DT, mujoco

# scikit-learn already depends on SciPy; the simulator import above loads both first.
from scipy.interpolate import CubicSpline  # isort: skip

CLOSED = 0.012  # half gap command; the part stops the fingers at 0.018 m


@dataclass(frozen=True)
class Joint:
    axis: str  # "z" rolls about the link, "y" bends it
    offset: float  # from the previous joint along the link, m
    low: float
    high: float
    speed: float  # rad/s
    acceleration: float  # rad/s^2
    torque: float  # N m, including gravity compensation
    kp: float
    kv: float
    mass: float
    geom: tuple[float, float, float]  # capsule start, end and radius along the link


@dataclass(frozen=True)
class Arm:
    name: str
    base: XY
    joints: tuple[Joint, ...]
    tool: float  # last joint -> centre between the finger pads
    opening: float
    payload: float  # kg
    tool_speed: float  # m/s
    period: float  # controller period, s; a multiple of the physics step

    def limits(self, field):
        return np.array([getattr(j, field) for j in self.joints])


# Base yaw, shoulder, elbow, then a spherical wrist.
SIX = Arm(
    "arm6.v1",
    (0.0, 0.0),
    (
        Joint("z", 0.33, -2.9, 2.9, 2.6, 15, 150, 9000, 420, 4.0, (-0.02, 0.02, 0.060)),
        Joint("y", 0.00, -1.7, 1.9, 2.6, 15, 150, 9000, 420, 5.0, (0.03, 0.32, 0.050)),
        Joint("y", 0.36, 0.2, 2.7, 2.6, 15, 100, 7000, 220, 2.5, (0.00, 0.14, 0.045)),
        Joint("z", 0.19, -2.9, 2.9, 3.5, 20, 30, 1500, 30, 1.2, (-0.02, 0.11, 0.040)),
        Joint("y", 0.17, 0.2, 2.1, 3.5, 20, 30, 1500, 30, 0.8, (-0.005, 0.005, 0.035)),
        Joint("z", 0.00, -2.9, 2.9, 4.5, 25, 15, 800, 14, 0.5, (0.055, 0.085, 0.032)),
    ),
    tool=0.20,
    opening=0.070,
    payload=0.50,
    tool_speed=0.70,
    period=0.008,
)
# Spherical shoulder, elbow, spherical wrist; slower, weaker at the wrist, longer links.
SEVEN = Arm(
    "arm7.v1",
    (-0.05, 0.0),
    (
        Joint("z", 0.33, -2.8, 2.8, 2.1, 10, 87, 8000, 380, 3.0, (-0.02, 0.02, 0.060)),
        Joint("y", 0.00, -1.7, 1.7, 2.1, 10, 87, 8000, 380, 3.0, (0.03, 0.16, 0.050)),
        Joint("z", 0.20, -2.8, 2.8, 2.1, 10, 87, 5000, 120, 2.5, (-0.02, 0.16, 0.050)),
        Joint("y", 0.20, 0.2, 2.7, 2.1, 10, 87, 6000, 200, 2.5, (0.00, 0.14, 0.045)),
        Joint("z", 0.20, -2.8, 2.8, 2.6, 10, 12, 1500, 30, 1.2, (-0.02, 0.12, 0.040)),
        Joint("y", 0.19, 0.2, 2.1, 2.6, 10, 12, 1500, 30, 0.7, (-0.005, 0.005, 0.035)),
        Joint("z", 0.00, -2.8, 2.8, 2.6, 10, 12, 800, 14, 0.5, (0.060, 0.100, 0.032)),
    ),
    tool=0.22,
    opening=0.064,
    payload=0.30,
    tool_speed=0.50,
    period=0.004,
)


class Refusal(ValueError):
    """A command the arm must not start. The message is the reason code."""


def body_xml(arm: Arm) -> str:
    """Nested bodies. Gravity compensation is paid for by the joint actuators."""
    inner = ""
    for side, sign in (("left", 1), ("right", -1)):
        inner += f"""
        <body pos="0 {sign * 0.004} {arm.tool}" gravcomp="1">
          <joint name="{side}" type="slide" axis="0 {sign} 0" range=".004 {arm.opening / 2}"/>
          <geom name="{side}" type="box" size=".011 .004 .030" pos="0 0 -.009" mass=".035"/>
          <site name="{side}" type="box" size=".012 .005 .031" pos="0 0 -.009"/>
        </body>"""
    inner += f"""
        <geom name="palm" type="box" size=".020 .046 .018" pos="0 0 {arm.tool - 0.060}" mass=".25"/>
        <site name="tool" pos="0 0 {arm.tool}"/>"""
    for i, j in reversed(list(enumerate(arm.joints, 1))):
        a, b, r = j.geom
        inner = f"""
      <body name="link{i}" pos="0 0 {j.offset}" gravcomp="1">
        <joint name="j{i}" type="hinge" axis="{'0 0 1' if j.axis == 'z' else '0 1 0'}"
               range="{j.low} {j.high}" armature=".05" actuatorgravcomp="true"
               actuatorfrcrange="{-j.torque} {j.torque}"/>
        <geom name="link{i}" type="capsule" fromto="0 0 {a} 0 0 {b}" size="{r}" mass="{j.mass}"/>{inner}
      </body>"""
    x, y = arm.base
    return f"""
    <body name="base" pos="{x} {y} 0">
      <geom name="pedestal" type="cylinder" size=".070 .120" pos="0 0 .120"/>{inner}
    </body>"""


def contact_xml(arm: Arm) -> str:
    """The flange turns inside the spherical wrist, so only that one pair is ignored."""
    n = len(arm.joints)
    return f'<contact><exclude body1="link{n - 2}" body2="link{n}"/></contact>'


def actuator_xml(arm: Arm) -> str:
    rows = [f'<position joint="j{i}" kp="{j.kp}" kv="{j.kv}"/>' for i, j in enumerate(arm.joints, 1)]
    rows += [f'<position joint="{side}" kp="1200" kv="12"/>' for side in ("left", "right")]
    return "<actuator>" + "".join(rows) + "</actuator>"


@lru_cache(maxsize=8)
def _kinematics(arm: Arm):
    return mujoco.MjModel.from_xml_string(
        f'<mujoco><compiler angle="radian"/><worldbody>{body_xml(arm)}</worldbody>{contact_xml(arm)}</mujoco>'
    )


class Solver:
    """Damped least squares for a downward tool with the fingers opening along table y.

    The spare joint of the 7-axis arm is pulled to zero until the whole step
    vanishes, so the answer depends on the pose and not on the previous point.
    """

    def __init__(self, arm: Arm):
        self.arm = arm
        self.model = _kinematics(arm)
        self.data = mujoco.MjData(self.model)
        self.site = self.model.site("tool").id
        self.n = len(arm.joints)
        self.low, self.high = arm.limits("low"), arm.limits("high")
        self.rolls = [i for i, j in enumerate(arm.joints) if j.axis == "z" and 0 < i < self.n - 1]

    def guess(self, point):
        q = np.zeros(self.n)
        bends = [i for i, j in enumerate(self.arm.joints) if j.axis == "y"]
        q[0] = q[-1] = atan2(point[1] - self.arm.base[1], point[0] - self.arm.base[0])
        q[bends] = 0.2, 1.7, pi - 1.9
        return q

    def forward(self, q):
        self.data.qpos[: self.n] = q
        mujoco.mj_kinematics(self.model, self.data)
        return self.data.site_xpos[self.site].copy(), self.data.site_xmat[self.site].reshape(3, 3).copy()

    def solve(self, point, seed=None):
        q = self.guess(point) if seed is None else seed.copy()
        jac = np.zeros((6, self.model.nv))
        spare = np.zeros(self.n)
        for _ in range(60):
            position, frame = self.forward(q)
            mujoco.mj_comPos(self.model, self.data)
            mujoco.mj_jacSite(self.model, self.data, jac[:3], jac[3:], self.site)
            J = jac[:, : self.n]
            # Half the summed cross products of the actual axes with -x, +y and -z of the table.
            x, y, z = frame.T
            error = np.array([
                *(point - position),
                0.5 * (-y[2] - z[1]), 0.5 * (-x[2] + z[0]), 0.5 * (x[1] + y[0]),
            ])
            gram = np.linalg.inv(J @ J.T + 1e-10 * np.eye(6))
            step = J.T @ (gram @ error)
            if self.n > 6:
                spare[self.rolls] = -q[self.rolls]
                step = step + spare - J.T @ (gram @ (J @ spare))
            size = np.abs(step).max()
            q = q + step * min(1, 0.3 / max(size, 1e-12))
            if size < 1e-9 and np.abs(error).max() < 1e-8:
                break
        else:
            raise Refusal("unreachable")
        if (q < self.low).any() or (q > self.high).any():
            raise Refusal("joint_range")
        return q


@dataclass(frozen=True)
class Motion:
    """What a demonstrator or a policy proposes: two grasps, a lift, a route and a time."""

    pick: XY
    place: XY
    via: tuple[XY, ...]  # route points in the table plane, passed at carry height
    lift: float
    travel: float


@dataclass(frozen=True)
class Plan:
    initial: np.ndarray  # joint and finger positions
    controls: np.ndarray  # one row per physics step
    position: np.ndarray  # joint reference
    speed: np.ndarray
    acceleration: np.ndarray
    tool: np.ndarray  # tool reference, m
    marks: dict  # phase name -> first physics step


def route(motion: Motion, count=33):
    """Cubic curve through the route points, parameterised by chord length."""
    points = np.array([motion.pick, *motion.via, motion.place], float)
    if not np.isfinite(points).all() or not np.isfinite([motion.lift, motion.travel]).all():
        raise Refusal("invalid_command")
    chord = np.array([0, *np.cumsum([dist(a, b) for a, b in pairwise(points)])])
    if (np.diff(chord) < 1e-6).any():
        raise Refusal("repeated_route_point")
    s = np.linspace(0, 1, count)
    return CubicSpline(chord / chord[-1], points)(s)


def smooth(t):
    """Minimum-jerk time law and its first two derivatives on [0, 1]."""
    return (
        t**3 * (10 - 15 * t + 6 * t * t),
        30 * t * t * (1 - t) ** 2,
        60 * t * (1 - t) * (1 - 2 * t),
    )


def _segment(solver, points, seed):
    joints = []
    for p in points:
        seed = solver.solve(p, seed)
        joints.append(seed)
    s = np.linspace(0, 1, len(points))
    return CubicSpline(s, np.array(joints)), CubicSpline(s, points), seed


def _vertical(xy, a, b):
    return np.array([(*xy, z) for z in np.linspace(a, b, 9)])


def plan(arm: Arm, motion: Motion) -> Plan:
    """Time the fixed sequence and refuse anything outside the declared limits."""
    if not 0.030 <= motion.lift <= 0.150:
        raise Refusal("lift_out_of_range")
    if not 0.1 <= motion.travel <= 8:
        raise Refusal("invalid_travel_time")
    solver = Solver(arm)
    top = GRASP_Z + motion.lift
    flat = route(motion)
    carry = np.column_stack([flat, np.full(len(flat), top)])
    opened = arm.opening / 2
    rows = []  # joint, speed, acceleration, tool, finger gap
    marks, count = {}, 0
    seed = None

    def emit(name, seconds, points, gap_from, gap_to):
        nonlocal seed, count
        n = round(seconds / DT)
        t = np.arange(1, n + 1) / n
        s, ds, dds = smooth(t)
        if len(points) > 1:
            joints, tool, seed = _segment(solver, points, seed)
            first, second = joints(s, 1), joints(s, 2)
            speed = first * (ds / seconds)[:, None]
            acceleration = second * ((ds / seconds) ** 2)[:, None] + first * (dds / seconds**2)[:, None]
            rows.append((joints(s), speed, acceleration, tool(s), gap_from + (gap_to - gap_from) * s))
        else:
            still = np.zeros((n, solver.n))
            rows.append((np.tile(seed, (n, 1)), still, still, np.tile(points[0], (n, 1)),
                         gap_from + (gap_to - gap_from) * s))
        marks[name] = count
        count += n

    down = _vertical(motion.pick, top, GRASP_Z)
    seed = solver.solve(down[0])
    initial = np.array([*seed, opened, opened])
    emit("approach", 0.50, down, opened, opened)
    emit("close", 0.20, down[-1:], opened, CLOSED)
    emit("grip", 0.10, down[-1:], CLOSED, CLOSED)
    emit("lift", 0.50, down[::-1], CLOSED, CLOSED)
    emit("carry", motion.travel, carry, CLOSED, CLOSED)
    lower = _vertical(motion.place, top, GRASP_Z)
    emit("lower", 0.50, lower, CLOSED, CLOSED)
    emit("settle", 0.10, lower[-1:], CLOSED, CLOSED)
    emit("open", 0.20, lower[-1:], CLOSED, opened)
    emit("retreat", 0.50, lower[::-1], opened, opened)
    emit("rest", 0.30, lower[:1], opened, opened)
    position, speed, acceleration, tool, gap = (np.concatenate(x) for x in zip(*rows, strict=True))
    if (position < solver.low).any() or (position > solver.high).any():
        raise Refusal("joint_range")
    if (np.abs(speed) > arm.limits("speed")).any():
        raise Refusal("joint_speed")
    if (np.abs(acceleration) > arm.limits("acceleration")).any():
        raise Refusal("joint_acceleration")
    if np.linalg.norm(np.diff(tool, axis=0), axis=1).max() / DT > arm.tool_speed:
        raise Refusal("tool_speed")
    # Velocity feedforward cancels the lag of the damping term; held for one controller period.
    reference = position + speed * (arm.limits("kv") / arm.limits("kp"))
    hold = round(arm.period / DT)
    held = (np.arange(len(reference)) // hold) * hold
    controls = np.column_stack([reference, gap, gap])[held]
    return Plan(initial, controls, position, speed, acceleration, tool, marks)


def shortest_travel(arm: Arm, motion: Motion, margin=0.8) -> float:
    """Smallest carry time on a 20 ms grid that uses at most `margin` of every limit."""
    solver = Solver(arm)
    flat = route(motion)
    points = np.column_stack([flat, np.full(len(flat), GRASP_Z + motion.lift)])
    joints, tool, _ = _segment(solver, points, None)
    s, ds, dds = smooth(np.linspace(0, 1, 401))
    first, second = joints(s, 1), joints(s, 2)
    speed = np.abs(first * ds[:, None]).max(0) / arm.limits("speed")
    # Both acceleration terms scale with 1/T^2.
    bend = np.abs(second * (ds**2)[:, None] + first * dds[:, None]).max(0) / arm.limits("acceleration")
    pace = (np.linalg.norm(tool(s, 1), axis=1) * ds).max() / arm.tool_speed
    need = max(0.45, speed.max() / margin, pace / margin, float(np.sqrt(bend.max() / margin)))
    return round(float(np.ceil(need / 0.02 - 1e-9) * 0.02), 6)
