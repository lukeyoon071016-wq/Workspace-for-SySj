"""Print the table contacts of the part around a spontaneous jump."""
import sys
from pathlib import Path

import numpy as np

from d1_drop import exp, load, simulator
from d1_jump import command

mujoco = simulator.mujoco
for spec in sys.argv[1:]:
    folder, split, seed, arm, budget, name, step = spec.split(",")
    scene, c = load(Path(folder), split, int(seed), arm, int(budget), name)
    model = simulator._model(exp.TARGET, scene.mass_kg, scene.friction)
    q, controls = simulator._controls(exp.TARGET, command(c))
    data = mujoco.MjData(model)
    data.qpos[:] = [*q, *scene.true_start, simulator.HALF_HEIGHT, 1, 0, 0, 0]
    part = model.body("part").id
    print("\n#", name)
    for i, u in enumerate(controls):
        data.ctrl[:] = u
        near = abs(i - int(step)) <= 2
        before = data.qpos[5:12].copy()
        mujoco.mj_step(model, data)
        if near:
            # Contacts were generated from the state at the start of this step.
            R = np.zeros(9)
            mujoco.mju_quat2Mat(R, before[3:])
            axis = R.reshape(3, 3)[:, 2]
            vec = axis * axis[2] - [0, 0, 1]
            print(f"step {i}: axis tilt components {axis[0]:.3e} {axis[1]:.3e}, 1-axis_z {1 - axis[2]:.3e},"
                  f" |axis*prj-normal|^2 {vec @ vec:.3e}, vec_z {vec[2]:.3e}")
            for k in range(data.ncon):
                p = data.contact[k]
                print(f"    contact {k}: dist {1000 * p.dist:+.5f} mm, offset from part centre"
                      f" {1000 * (p.pos[0] - before[0]):+.3f} {1000 * (p.pos[1] - before[1]):+.3f} mm, z {1000 * p.pos[2]:+.4f} mm")
