"""Development diagnostic, not a study result: how many target demonstrations does P need?

Runs comparators only. Brown's own method is deliberately not run here, so the revised
task cannot be tuned in its favour. Development seeds only. From the repository root:

    python docs/v0.7/workcell/baseline_demand_probe.py [OUT.json]

Every method gets the same 12 source demonstrations, the same ridge (alpha 0.01) and the
same route around the post; M4's planner does not exist yet, so the M2 detour rule stands
in for it. They differ only in what they learn about the pace of the carry:

    limit   nothing: as fast as the arm allows
    time    the demonstrated carry time
    speed   the demonstrated mean speed, so a longer route takes longer

Two source logs are tried. In `clean` every operator stays below the sliding limit. In
`mixed` 4 of the 12 were rushed past it, as in an uncurated log. `kept` means the method is
also told which source demonstrations succeeded and drops the others. The mix was fixed
before it was run and was not adjusted afterwards.

`offset` was added after the first run showed that the strongest P mostly failed by missing
the grasp: the ridge had to relearn "pick where the part was seen" from 8 rows. These
methods learn pick and place as offsets from the observed start and goal instead.
"""

import json
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from math import dist
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from transfer_v06 import cargo as c  # noqa: E402
from transfer_v06 import workcell as w  # noqa: E402
from transfer_v06.arms import SEVEN, SIX  # noqa: E402
from transfer_v06.evidence import Observation  # noqa: E402
from transfer_v06.policy import Ridge  # noqa: E402

SEEDS, SCENES, BUDGETS = range(791, 796), 50, (0, 1, 3, 5, 10, 20)
RUSHED, RUSHED_PACE = 4, (1.1, 1.5)
METHODS = {
    "clean": (("P limit", "limit"), ("P time", "time"), ("P speed", "speed"), ("A time", "time"), ("A speed", "speed")),
    "mixed": (("P time", "time"), ("P speed", "speed"), ("P time kept", "time"), ("P speed kept", "speed"),
              ("P time offset", "time"), ("P speed offset", "speed"), ("P speed kept offset", "speed"),
              ("A speed offset", "speed")),
}


def features(obs, post):
    # The post is on the shared map, so every method may tell the two layouts apart.
    return [10 * x for x in (*obs.start, *obs.goal, dist(obs.start, obs.goal))] + [float(post)]


def demonstrations(seed, arm, post, stream, count, rushed=0):
    rows = []
    slip = c.hidden_slip(seed)
    paces = c.paces(seed, stream, count)
    rng = np.random.default_rng([seed, stream, 92])
    for i in rng.choice(count, rushed, replace=False):
        paces[i] = float(rng.uniform(*RUSHED_PACE))
    for scene, pace in zip(w.scenes(seed, count, stream=stream), paces, strict=True):
        motion = c.demonstrate(arm, scene.observation, slip, pace, post)
        outcome = c.execute(arm, scene, motion, slip, post)
        rows.append((features(scene.observation, post is not None), motion, outcome))
    return rows


def propose(rows, obs, pace, offset):
    """Ridge on pick, place and one pace value, then the shared route and the arm's own limit."""
    x = [r[0] for r in rows]
    value = {"time": lambda m: m.travel, "speed": lambda m: c.length(m) / m.travel, "limit": lambda m: 0.0}[pace]
    y = [[*m.pick, *m.place, value(m)] for _, m, _ in rows]
    if offset:  # features 0-3 are ten times the observed start and goal
        y = [[*np.subtract(t[:4], np.array(f[:4]) / 10), t[4]] for f, t in zip(x, y, strict=True)]
    a, b, p, q, v = Ridge(alpha=0.01, solver="svd").fit(x, y).predict([features(obs, True)])[0].tolist()
    if offset:
        a, b, p, q = (np.array([a, b, p, q]) + (*obs.start, *obs.goal)).tolist()
    motion = w.demonstrate(SEVEN, Observation((a, b), (p, q)), w.POST)
    seconds = {"time": v, "speed": c.length(motion) / v if v > 0 else 8.0, "limit": 0.0}[pace]
    return c.with_time(SEVEN, motion, min(seconds, 8.0))


def study(job):
    seed, log = job
    slip = c.hidden_slip(seed)
    source = demonstrations(seed, SIX, None, 2, 12, RUSHED if log == "mixed" else 0)
    target = demonstrations(seed, SEVEN, w.POST, 4, max(BUDGETS))
    pool = list(w.scenes(seed, SCENES, stream=3))
    cells = []
    for name, pace in METHODS[log]:
        old = [] if name[0] == "A" else [r for r in source if r[2].success] if "kept" in name else source
        for n in BUDGETS:
            rows = old + target[:n]
            if not rows or (pace == "limit" and n):
                continue
            tried = []
            for scene in pool:
                motion = propose(rows, scene.observation, pace, "offset" in name)
                load = c.unit_acceleration(motion) / motion.travel**2 / (slip * c.G)
                tried.append((c.execute(SEVEN, scene, motion, slip, w.POST), load))
            wins = sum(o.success for o, _ in tried)
            bad = sum(bool(o.violations) for o, _ in tried)
            cells.append({
                "seed": seed, "source_log": log, "method": name, "demos": n, "n": SCENES, "successes": wins, "violation_scenes": bad,
                "passes": wins >= 0.9 * SCENES and not bad, "reasons": dict(Counter(o.reason for o, _ in tried)),
                "median_load_on_limit": round(float(np.median([a for _, a in tried])), 3),
                "max_load_on_limit": round(max(a for _, a in tried), 3),
            })
    shown = {k: sum(o.success for _, _, o in rows) for k, rows in (("source", source), ("target", target))}
    return {"seed": seed, "source_log": log, "hidden_slip": round(slip, 4), "demonstrations_ok": shown,
            "target_demo_s": [o.duration_s for _, _, o in target], "cells": cells}


def main():
    with ProcessPoolExecutor() as pool:
        seeds = list(pool.map(study, [(seed, log) for log in METHODS for seed in SEEDS]))
    for s in seeds:
        print(f"{s['source_log']} seed {s['seed']} slip {s['hidden_slip']} demonstrations ok {s['demonstrations_ok']}")
        for method in dict.fromkeys(x["method"] for x in s["cells"]):
            row = [x for x in s["cells"] if x["method"] == method]
            need = next((x["demos"] for x in row if x["passes"]), None)
            print(f"  {method:20} needs {need}:", " ".join(
                f"{x['demos']}:{x['successes']}/{x['n']}!{x['violation_scenes']}~{x['median_load_on_limit']}" for x in row))
    if len(sys.argv) > 1:
        report = {"scope": "DEVELOPMENT_DIAGNOSTIC", "brown_method_run": False, "seeds": seeds}
        with open(sys.argv[1], "x", encoding="utf-8", newline="\n") as f:
            json.dump(report, f, indent=1)
            f.write("\n")


if __name__ == "__main__":
    main()
