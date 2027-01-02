"""How often do real robot logs show the damage that M3 was tested with?

    python docs/v0.7/field/measure.py NAD_DIR NATIVE_DIR OUT.json

NAD_DIR holds the pinned NAD CSV files (`real_data/acquire.py`), NATIVE_DIR the two original
REASSEMBLE recordings (`observability_v04/acquire_pose.py`). Everything is read only and
checked against the pinned SHA-256. Nothing here trains, simulates or judges task success.

Rules, fixed before the first run. One NAD file is one demonstration.

    gap             two neighbouring rows are more than 60 ms apart
    clock           time repeats, runs backwards or is not finite
    time_unit       the median step is outside 1-100 ms
    lost_sample     a measured robot channel has an empty or non-finite cell
    cut_start       an arm joint moves more than 0.02 rad within the first 0.25 s
    cut_end         the same within the last 0.25 s
    frozen          every measured arm value repeats exactly for more than 60 ms while the
                    command moves more than 0.02 rad
    wrong_command   measured joints differ from the command by more than 0.10 rad RMS after
                    the best lag of 0-0.5 s and the median offset of each joint are removed

Use in the main study, also fixed in advance. A type is added to the 32 source logs only if
its pooled share of demonstrations is at least 1/32, so at least one log per seed is expected
to have it. It is then added at that share. A rarer type cannot move the result and is left
out. Datasets whose clock was computed from a frame number cannot show a gap and do not count.
"""

import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from math import sqrt
from pathlib import Path

import h5py
import numpy as np

GAP_S, EDGE_S, MOVE_RAD, MATCH_RAD, LAG_S = 0.060, 0.25, 0.02, 0.10, 0.5
RULES = ("gap", "clock", "time_unit", "lost_sample", "cut_start", "cut_end", "frozen", "wrong_command")
SHARE = 1 / 32
# robot -> arm joints, command prefix, prefixes of measured arm channels
ARMS = {"omx": (4, "goal_pos", ("pos", "vel", "current")), "so101": (5, "goal_pos", ("pos", "vel", "current", "load")),
        "franka": (7, "cmd_pos", ("pos", "vel", "tau", "motor_pos", "motor_vel"))}


def wilson(k, n, z=1.959964):
    p, d = k / n, 1 + z * z / n
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round(max(0.0, (p + z * z / (2 * n) - half) / d), 4), round(min(1.0, (p + z * z / (2 * n) + half) / d), 4)]


def moved(time, q, near_start):
    rows = time <= time[0] + EDGE_S if near_start else time >= time[-1] - EDGE_S
    return float(np.ptp(q[rows], axis=0).max())


def frozen(time, fast, command):
    """Longest exact repeat of all measured arm values during which the command moved."""
    worst, start = 0.0, 0
    for i in range(1, len(time) + 1):
        if i == len(time) or (fast[i] != fast[start]).any():
            if i - start > 1 and np.ptp(command[start:i], axis=0).max() > MOVE_RAD:
                worst = max(worst, float(time[i - 1] - time[start]))
            start = i
    return worst


def mismatch(time, q, command):
    """RMS joint error at the best lag, without each joint's median offset."""
    best = np.inf
    for lag in np.arange(0, LAG_S + 1e-9, 0.02):
        late = np.column_stack([np.interp(time - lag, time, c) for c in command.T])
        error = q - late
        best = min(best, float(np.sqrt(np.mean((error - np.median(error, axis=0)) ** 2))))
    return best


def nad(folder):
    rows = []
    for spec in json.loads((folder / "manifest.json").read_text(encoding="utf-8")):
        if spec.get("ext") != "csv":
            continue
        path = folder / spec["file"]
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != spec["sha256"]:
            raise ValueError(f"{path.name}: not the pinned file")
        table = list(csv.reader(raw.decode("utf-8-sig").splitlines()))
        column = {name: i for i, name in enumerate(table[0])}
        data = np.array([[float(x) if x.strip() else np.nan for x in r] for r in table[1:] if r], float)
        n, goal, fast = ARMS[spec["robot"]]

        def take(prefix, data=data, column=column, n=n):
            return data[:, [column[f"{prefix}{i}"] for i in range(1, n + 1)]]

        time, q, command = data[:, column["timestamp"]], take("pos"), take(goal)
        measured = np.column_stack([take(p) for p in fast])
        step = np.diff(time)
        ordered = bool(np.isfinite(time).all() and (step > 0).all())
        whole = bool(np.isfinite(measured).all())
        row = {"id": spec["id"], "robot": spec["robot"], "task": spec["task"], "rows": len(time),
               "median_step_ms": round(1000 * float(np.median(step)), 3),
               "max_step_ms": round(1000 * float(np.max(step)), 3), "gaps": int((step > GAP_S).sum()),
               "command_range_rad": round(float(np.ptp(command, axis=0).max()), 4)}
        flags = {"gap": row["gaps"] > 0, "clock": not ordered,
                 "time_unit": not 1 <= row["median_step_ms"] <= 100, "lost_sample": not whole}
        if ordered and whole:
            row |= {"start_move_rad": round(moved(time, q, True), 4), "end_move_rad": round(moved(time, q, False), 4),
                    "frozen_ms": round(1000 * frozen(time, measured, command), 2)}
            flags |= {"cut_start": row["start_move_rad"] > MOVE_RAD, "cut_end": row["end_move_rad"] > MOVE_RAD,
                      "frozen": row["frozen_ms"] > 1000 * GAP_S}
            # A command that never moves cannot be matched with anything.
            if row["command_range_rad"] > MOVE_RAD:
                row["command_error_rad"] = round(mismatch(time, q, command), 4)
                flags["wrong_command"] = row["command_error_rad"] > MATCH_RAD
        row["found"] = {k: bool(flags[k]) if k in flags else None for k in RULES}
        rows.append(row)
    return rows


def native(folder):
    out = []
    for entry in json.loads((folder / "member_manifest.json").read_text(encoding="utf-8"))["entries"]:
        path = folder / entry["local_file"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError(f"{path.name}: not the pinned file")
        with h5py.File(path, "r") as f:
            for name in f["robot_state"]:
                time, x = np.asarray(f["timestamps"][name], float), np.asarray(f["robot_state"][name], float)
                step = np.diff(time)
                out.append({"recording": path.stem, "stream": name, "samples": len(time),
                            "duration_s": round(float(time[-1] - time[0]), 3),
                            "median_step_ms": round(1000 * float(np.median(step)), 3),
                            "max_step_ms": round(1000 * float(step.max()), 3), "gaps": int((step > GAP_S).sum()),
                            "clock_faults": int((~(step > 0)).sum()), "lost_cells": int((~np.isfinite(x)).sum())})
    return out


# Published by the dataset authors: https://github.com/TUWIEN-ASL/REASSEMBLE, "File comments".
AUTHORS = {
    "recordings": 149, "demonstrations": 4551,
    "issues": {
        "force/torque not valid for last action": 3, "pose not available for last action": 1,
        "gripper broke for last action": 1, "hand camera missing": 1, "hand camera missing at beginning": 2,
        "no empty action at beginning": 2,
    },
}


def main(nad_dir, native_dir, out):
    rows = nad(Path(nad_dir))
    shares = {}
    for rule in RULES:
        by = defaultdict(Counter)
        for r in rows:
            if r["found"][rule] is not None:
                by[r["robot"]][r["found"][rule]] += 1
        hit, n = sum(c[True] for c in by.values()), sum(sum(c.values()) for c in by.values())
        shares[rule] = {"found": hit, "checked": n, "share": round(hit / n, 4), "wilson95": wilson(hit, n),
                        "by_robot": {k: [c[True], sum(c.values())] for k, c in by.items()}, "add": hit / n >= SHARE}
    report = {
        "schema": "brown.field_damage.v0.7", "minimum_share": SHARE, "nad": shares, "nad_records": rows,
        "reassemble_native": native(Path(native_dir)), "reassemble_authors": AUTHORS,
        "not_measurable": {
            "aloha, piper, reassemble derivative": "timestamps equal frame / fps, so gaps and clock faults are hidden",
            "object position and finger contact": "not recorded in NAD",
        },
    }
    with open(out, "x", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, indent=1, allow_nan=False)
        f.write("\n")
    for rule, s in shares.items():
        print(f"{rule:14} {s['found']:3}/{s['checked']} {100 * s['share']:5.1f}% {s['wilson95']} {s['by_robot']} add={s['add']}")
    for r in report["reassemble_native"]:
        print({k: r[k] for k in ("recording", "stream", "median_step_ms", "max_step_ms", "gaps", "clock_faults", "lost_cells")})


if __name__ == "__main__":
    main(*sys.argv[1:])
