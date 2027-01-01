"""Timeline of every drop or unstable release: was a finger involved when the part first moved?"""
import json
import sys
from pathlib import Path

import numpy as np

import d1_drop as d
from d1_drop import exp, rows, simulator
from d1_jump import command, scene_of

for folder in map(Path, sys.argv[1:]):
    print(f"\n# {folder.parent.name}/{folder.name}")
    seen = set()
    for split in ("validation", "test"):
        scenes = {s["id"]: s for s in rows(folder / f"{split}_scenes.jsonl")}
        for t in rows(folder / f"{split}_trials.jsonl"):
            if t["reason"] not in ("drop", "unstable_or_not_released") or (t["scene"], json.dumps(t["command"])) in seen:
                continue
            seen.add((t["scene"], json.dumps(t["command"])))
            cmd = command(t["command"])
            r, _ = simulator.execute(exp.TARGET, scene_of(scenes[t["scene"]]), cmd)
            s = d.kept["s"]
            finger = (s[:, 8:10] > 0).any(1)
            opening = round((0.38 + 0.2 + 0.1 + 0.4 + cmd.travel + 0.4 + 0.1) / 0.002)
            speed = np.linalg.norm(s[:, 16:19], axis=1)
            tilt = np.degrees(np.arccos(np.clip(s[:, 15], -1, 1)))
            leaps = [i for i in range(1, len(s)) if speed[i] - speed[i - 1] > 0.15 and not finger[max(0, i - 25):i + 1].any()]
            pick = 1000 * np.hypot(cmd.pick[0] - scenes[t["scene"]]["true_start"][0], cmd.pick[1] - scenes[t["scene"]]["true_start"][1])
            print(f"  {split} {t['scene']} {t['arm']}{t['budget']} {r.reason}: pick error {pick:.1f} mm, tilt before opening {tilt[opening - 1]:.2f} deg,"
                  f" opening step {opening}/{len(s)}, untouched speed leaps {[(i, round(float(speed[i]), 2), int((i - np.flatnonzero(finger[:i])[-1]) * 2)) for i in leaps[:3]]},"
                  f" first tilt>5deg at {int(np.argmax(tilt > 5)) if (tilt > 5).any() else None}, final error {1000 * r.final_error_m:.1f} mm")
