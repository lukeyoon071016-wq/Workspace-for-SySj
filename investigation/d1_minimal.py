"""Smallest reproduction: a resting cylinder whose axis is 1e-15 to 1e-7 rad off vertical.

No robot, no policy, no BLAS. Compares a plane table with a box table.
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from transfer_v06.simulator import mujoco  # noqa: E402

TABLES = {"plane": 'type="plane" size="1 1 .02"', "box": 'type="box" size="1 1 .02" pos="0 0 -.02"'}
for table, shape in TABLES.items():
    model = mujoco.MjModel.from_xml_string(f"""<mujoco><worldbody><geom {shape}/>
      <body name="part"><freejoint/><geom type="cylinder" size=".018 .025" mass=".08"/></body></worldbody></mujoco>""")
    rng = np.random.default_rng(0)
    print(f"\n{table}: tilt (rad) | wrong contacts (deeper than 1 um) of 2000 | deepest (mm) | fastest after one step (m/s)")
    for tilt in (0, 1e-16, 1e-15, 3e-15, 1e-14, 1e-13, 1e-12, 1e-10, 1e-8):
        wrong, deepest, fastest = 0, 0.0, 0.0
        for _ in range(2000):
            data = mujoco.MjData(model)
            turn, spin = rng.uniform(0, 2 * np.pi, 2)
            a = np.array([np.cos(spin / 2), 0, 0, np.sin(spin / 2)])
            b = np.array([1, tilt / 2 * np.cos(turn), tilt / 2 * np.sin(turn), 0])
            q = np.zeros(4)
            mujoco.mju_mulQuat(q, b, a)
            data.qpos[:] = [0, 0, 0.025, *q]
            mujoco.mj_step(model, data)
            depth = -min((c.dist for c in data.contact), default=0.0)
            wrong += depth > 1e-6
            deepest = max(deepest, depth)
            fastest = max(fastest, float(np.linalg.norm(data.qvel[:3])))
        print(f"  {tilt:.0e} | {wrong:4d} | {1000 * deepest:8.4f} | {fastest:.4f}")
