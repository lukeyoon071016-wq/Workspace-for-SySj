"""Count false table contacts of an upright part: reported depth against the real cylinder rim."""
import sys
from pathlib import Path

import numpy as np

from d1_drop import exp, load, simulator
from d1_jump import command

mujoco = simulator.mujoco
for spec in sys.argv[1:]:
    folder, split, seed, arm, budget, name = spec.split(",")
    scene, c = load(Path(folder), split, int(seed), arm, int(budget), name)
    model = simulator._model(exp.TARGET, scene.mass_kg, scene.friction)
    q, controls = simulator._controls(exp.TARGET, command(c))
    data = mujoco.MjData(model)
    data.qpos[:] = [*q, *scene.true_start, simulator.HALF_HEIGHT, 1, 0, 0, 0]
    table, part = model.geom("table").id, model.geom("part").id
    found = []
    for i, u in enumerate(controls):
        data.ctrl[:] = u
        z, quat = data.qpos[7], data.qpos[8:12].copy()
        mujoco.mj_step(model, data)
        R = np.zeros(9)
        mujoco.mju_quat2Mat(R, quat)
        up = abs(R[8])
        # Lowest point of a cylinder above z=0.
        real = z - simulator.HALF_HEIGHT * up - 0.018 * np.sqrt(max(0.0, 1 - up * up))
        depths = [k.dist for k in data.contact if {k.geom1, k.geom2} == {table, part}]
        if depths and min(depths) < real - 1e-5:
            found.append((i, round(1000 * min(depths), 4), round(1000 * real, 4), round(float(np.linalg.norm(data.qvel[5:8])), 4)))
    print(f"{name} {arm}{budget}: {len(found)} of {len(controls)} steps; (step, reported mm, real mm, speed after m/s) {found[:4]}")
