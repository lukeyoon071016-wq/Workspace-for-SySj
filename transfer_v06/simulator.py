"""Two position-controlled manipulators and a free cylinder, entirely in MuJoCo."""

from dataclasses import dataclass
from functools import lru_cache
from math import cos, radians

import numpy as np

from .evidence import COMMON, POLAR, XY, Command, Episode, Observation, Sample, native
from .policy import DIAMETER_M, GRASP_Z, Device

# isort: split
# Load the policy's scikit-learn runtime first: its Windows wheel supplies
# a recent MSVCP140.dll also needed by MuJoCo on older installations.
import mujoco
from mujoco import rollout

DT = 0.002
HALF_HEIGHT = 0.025
HOLD_STEPS = round(0.25 / DT)


@dataclass(frozen=True)
class Scene:
    id: str
    observation: Observation
    true_start: XY
    mass_kg: float
    friction: float


@dataclass(frozen=True)
class Result:
    success: bool
    reason: str
    duration_s: float
    collision: bool = False
    dropped: bool = False
    lifted: bool = False
    final_error_m: float | None = None


@lru_cache(maxsize=32)
def _model(device: Device, mass: float, friction: float):
    """Serial PPP or RPP. Both finger joints move relative to the last link."""
    polar = device.mapping == POLAR
    first = 'type="hinge" axis="0 0 1"' if polar else 'type="slide" axis="1 0 0"'
    second = "1 0 0" if polar else "0 1 0"
    gains = 'kp="500" kv="12"' if polar else 'kp="6000" kv="130"'

    def finger(name, sign):
        return f"""
          <body pos="0 {sign * 0.004} 0" gravcomp="1">
            <joint name="{name}" type="slide" axis="0 {sign} 0" range=".004 {device.opening / 2}"/>
            <geom name="{name}" type="box" size=".021 .004 .021" mass=".035"/>
            <site name="{name}" type="box" size=".022 .005 .022"/>
          </body>"""

    return mujoco.MjModel.from_xml_string(f"""
    <mujoco>
      <compiler angle="radian"/>
      <option timestep="{DT}" cone="elliptic" integrator="implicitfast" impratio="10"/>
      <default>
        <geom solref=".006 1" solimp=".95 .99 .001" condim="4"/>
      </default>
      <worldbody>
        <!-- Box, not plane: MuJoCo 3.17 plane-cylinder contacts can be false when the part is upright. -->
        <geom type="box" name="table" size="1 1 .02" pos="0 0 -.02"/>
        <body gravcomp="1">
          <inertial mass=".2" pos="0 0 0" diaginertia=".002 .002 .002"/>
          <joint name="a" {first} range="{device.first_axis[0]} {device.first_axis[1]}"/>
          <body gravcomp="1">
            <inertial mass=".2" pos="0 0 0" diaginertia=".002 .002 .002"/>
            <joint name="b" type="slide" axis="{second}"
                   range="{device.second_axis[0]} {device.second_axis[1]}"/>
            <body name="tool" gravcomp="1">
              <inertial mass=".18" pos="0 0 0" diaginertia=".001 .001 .001"/>
              <joint name="z" type="slide" axis="0 0 1" range=".02 {device.max_z}"/>
              {finger("left", 1)}
              {finger("right", -1)}
            </body>
          </body>
        </body>
        <body name="part">
          <freejoint/>
          <geom type="cylinder" name="part" size="{DIAMETER_M / 2} {HALF_HEIGHT}" mass="{mass}"
                priority="1" friction="{friction} .004 .0001"/>
        </body>
      </worldbody>
      <actuator>
        <position joint="a" {gains}/>
        <position joint="b" kp="6000" kv="110"/>
        <position joint="z" kp="6000" kv="85"/>
        <position joint="left" kp="1200" kv="12"/>
        <position joint="right" kp="1200" kv="12"/>
      </actuator>
      <sensor>
        <framepos objtype="body" objname="part"/>
        <framepos objtype="body" objname="tool"/>
        <touch site="left"/>
        <touch site="right"/>
        <!-- Only the scorer sees the following contact pairs, orientation and velocities. -->
        <contact geom1="left" geom2="part" data="found"/>
        <contact geom1="right" geom2="part" data="found"/>
        <contact geom1="table" geom2="part" data="found"/>
        <contact geom1="table" geom2="left" data="found"/>
        <contact geom1="table" geom2="right" data="found"/>
        <framezaxis objtype="body" objname="part"/>
        <framelinvel objtype="body" objname="part"/>
        <frameangvel objtype="body" objname="part"/>
      </sensor>
    </mujoco>""")


def _controls(device: Device, cmd: Command):
    pick, place = device.ik(cmd.pick), device.ik(cmd.place)
    opened, closed = device.opening / 2, 0.012
    top = GRASP_Z + cmd.lift
    previous = np.array([*pick, top, opened, opened])
    initial = previous.copy()
    chunks = []

    def move(seconds, point, z, half_gap):
        nonlocal previous
        target = np.array([*point, z, half_gap, half_gap])
        n = round(seconds / DT)
        t = np.arange(1, n + 1)[:, None] / n
        chunks.append(previous + t * t * (3 - 2 * t) * (target - previous))
        previous = target

    move(0.38, pick, GRASP_Z, opened)
    move(0.20, pick, GRASP_Z, closed)
    move(0.10, pick, GRASP_Z, closed)
    move(0.40, pick, top, closed)
    move(cmd.travel, place, top, closed)
    move(0.40, place, GRASP_Z, closed)
    move(0.10, place, GRASP_Z, closed)
    move(0.20, place, GRASP_Z, opened)
    move(0.35, place, top, opened)
    move(0.30, place, top, opened)
    return initial, np.vstack(chunks)


def score(sensors: np.ndarray, goal: XY, duration: float) -> Result:
    """Independent full-rate scoring; the learned model gets no sensor matrix."""
    position = sensors[:, :3]
    left, right, table, hit_left, hit_right = (sensors[:, 8:13] > 0).T
    collision = bool((hit_left | hit_right).any())
    height = position[:, 2] - HALF_HEIGHT
    lifted = (left & right) & (height >= 0.030)
    # A complete loss of support while still >8 mm above the table is a drop.
    dropped = bool((np.maximum.accumulate(lifted) & ~(left | right | table) & (height > 0.008)).any())
    error = np.linalg.norm(position[:, :2] - goal, axis=1)
    stable = (
        table
        & ~(left | right)
        & (error <= 0.010)
        & (abs(height) <= 0.002)
        & (sensors[:, 15] >= cos(radians(10)))
        & (np.linalg.norm(sensors[:, 16:19], axis=1) <= 0.020)
        & (np.linalg.norm(sensors[:, 19:22], axis=1) <= 0.5)
    )
    reason = "success"
    if collision:
        reason = "finger_table_collision"
    elif dropped:
        reason = "drop"
    elif not lifted.any():
        reason = "no_bilateral_lift"
    elif len(stable) < HOLD_STEPS or not stable[-HOLD_STEPS:].all():
        reason = "miss" if error[-1] > 0.010 else "unstable_or_not_released"
    return Result(
        reason == "success",
        reason,
        duration,
        collision,
        dropped,
        bool(lifted.any()),
        round(float(error[-1]), 7),
    )


def _record(scene: Scene, device: Device, cmd: Command, readings: np.ndarray) -> Episode:
    # Separate 50 Hz recorder, 0.5 mm position resolution, two tactile switches.
    samples = []
    for i in range(0, len(readings), 10):
        xyz = (np.round(readings[i, :6] * 2000) / 2000).tolist()
        samples.append(
            Sample(
                i * DT,
                tuple(xyz[:3]),
                tuple(xyz[3:]),
                bool(readings[i, 6] > 0.1),
                bool(readings[i, 7] > 0.1),
            )
        )
    return native(Episode(scene.id, COMMON, scene.observation, cmd, tuple(samples)), device.mapping)


def execute(device: Device, scene: Scene, cmd: Command | None, *, record=False):
    if cmd is None:
        return Result(False, "no_training_data", 0), None
    error = device.violation(cmd)
    if error:
        return Result(False, error, 0), None
    model = _model(device, scene.mass_kg, scene.friction)
    q, controls = _controls(device, cmd)
    # Only the initial state sets the object's pose. Free joint, no weld or teleport.
    initial = np.array([0, *q, *scene.true_start, HALF_HEIGHT, 1, 0, 0, 0, *np.zeros(model.nv)])
    states, sensors = rollout.rollout(model, mujoco.MjData(model), initial, controls[None])
    if (
        not np.isfinite(states).all()
        or not np.isfinite(sensors).all()
        or not np.allclose(np.diff(states[0, :, 0]), DT)
    ):
        raise RuntimeError("invalid MuJoCo integration")
    result = score(sensors[0], scene.observation.goal, round(float(states[0, -1, 0]), 6))
    log = _record(scene, device, cmd, sensors[0, :, :8]) if record else None
    return result, log
