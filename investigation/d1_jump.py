"""Classify every recorded failure, and inspect the solver where a resting part jumps."""
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

import d1_drop as d
from d1_drop import exp, rows, simulator
from transfer_v06.evidence import Command, Observation

mujoco = simulator.mujoco


def scene_of(s):
    obs = Observation(*(tuple(s["observation"][k]) for k in ("start", "goal")))
    return simulator.Scene(s["id"], obs, tuple(s["true_start"]), s["mass_kg"], s["friction"])


def command(c):
    return Command(tuple(c["pick"]), tuple(c["place"]), c["lift"], c["travel"])


def jump(s):
    """First upward motion of an upright part that rests untouched on the table."""
    touched = (s[:, 8:10] > 0).any(1)
    last = np.flatnonzero(touched)[-1] if touched.any() else 0
    for i in range(last + 25, len(s)):  # at least 50 ms after the final finger contact
        calm = s[i - 10:i]
        if (np.linalg.norm(calm[:, 16:19], axis=1) < 0.005).all() and (calm[:, 15] > 0.9999).all() and np.linalg.norm(s[i, 16:19]) > 0.02:
            return i, i - last
    return None


def solver(scene, cmd, around, change=None):
    """Step the same rollout by hand to read the contact solver."""
    model = simulator._model(exp.TARGET, scene.mass_kg, scene.friction)
    if change:
        model = change(model)
    q, controls = simulator._controls(exp.TARGET, cmd)
    data = mujoco.MjData(model)
    data.qpos[:] = [*q, *scene.true_start, simulator.HALF_HEIGHT, 1, 0, 0, 0]
    out = []
    for i, u in enumerate(controls):
        data.ctrl[:] = u
        mujoco.mj_step(model, data)
        if around and around[0] <= i < around[1]:
            n = int(data.solver_niter[0])
            out.append((i, data.ncon, data.nefc, n, float(np.linalg.norm(data.qvel[5:8])),
                        float(abs(data.efc_force).max()) if data.nefc else 0.0))
    return out, [int(w.number) for w in data.warning]


def main():
    shown = 0
    for folder in map(Path, sys.argv[1:]):
        seen, kinds = set(), Counter()
        print(f"\n# {folder.parent.name}/{folder.name}")
        for split in ("validation", "test"):
            scenes = {s["id"]: s for s in rows(folder / f"{split}_scenes.jsonl")}
            for t in rows(folder / f"{split}_trials.jsonl"):
                same = (t["scene"], json.dumps(t["command"]))
                if t["success"] or t["duration_s"] <= 0:
                    continue
                if same in seen:
                    kinds[split, t["reason"], "repeat of an identical command"] += 1
                    continue
                seen.add(same)
                scene, cmd = scene_of(scenes[t["scene"]]), command(t["command"])
                r, _ = simulator.execute(exp.TARGET, scene, cmd)
                s = d.kept["s"]
                found = jump(s)
                kinds[split, r.reason, "jumped at rest, untouched" if found else "other"] += 1
                if found and r.reason == t["reason"]:
                    i, since = found
                    print(f"  {split} {t['scene']} {t['arm']}{t['budget']} {r.reason}: jump at t={i * 0.002:.3f}, {since * 2} ms after last"
                          f" finger contact, tool {1000 * (s[i, 5] - s[i, 2]):.0f} mm above part, mass {scene.mass_kg} mu {scene.friction}")
                    if shown < 3:
                        shown += 1
                        trace, warnings = solver(scene, cmd, (i - 4, i + 4))
                        for row in trace:
                            print("     step %d contacts %d rows %d iterations %d part speed %.4f m/s max force %.3g" % row)
                        print("     warnings", warnings)
        for k, n in sorted(kinds.items()):
            print(" ", n, k)


if __name__ == "__main__":
    main()
