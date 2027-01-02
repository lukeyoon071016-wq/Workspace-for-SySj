"""Development diagnostic, not a study result: is the eight-item task worth a main study?

Comparators only; Brown's method is deliberately not run. Development seeds only.

    python docs/v0.7/workcell/items_probe.py [OUT.json]

All methods share one learner (`transfer_v06.items.fit`) and one route around the post.

    A            no source, target demonstrations only
    A unlabelled A without the item label: does the label matter?
    P raw        all 32 source demonstrations, 10 of them rushed past the sliding limit
    P arrived    those whose cylinder ended at the goal, a conventional automatic check
    P curated    those a person marked as successful, including the disc
    constant     no demonstrations, one mean speed for all items; the best of eight speeds is
                 picked with the test outcomes, so it is an upper bound

Gates, written before the first run:

    G1  A needs at least 3 target demonstrations on every seed
    G2  P curated needs at least 30% less target demonstration time than A on every seed
    G3  P raw and P arrived are each worse than P curated on at least 3 of 5 seeds
    G4  no constant speed reaches the goal on any seed
"""

import json
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from transfer_v06 import cargo as c  # noqa: E402
from transfer_v06 import items as t  # noqa: E402
from transfer_v06 import workcell as w  # noqa: E402
from transfer_v06.arms import SEVEN, SIX  # noqa: E402

SEEDS, SCENES = range(791, 796), 96
METHODS = ("A", "A unlabelled", "P raw", "P arrived", "P curated", "constant")
SPEEDS = np.geomspace(0.07, 0.25, 8).round(3).tolist()


def cell(seed, method, key, pool, motions, slips):
    done = [t.execute(SEVEN, task, m, slips, w.POST) for task, m in zip(pool, motions, strict=True)]
    wins, bad = sum(o.success for o in done), sum(bool(o.violations) for o in done)
    by_item = [[o.success for task, o in zip(pool, done, strict=True) if task.item == i] for i in range(t.ITEMS)]
    return {"seed": seed, "method": method, **key, "n": len(pool), "successes": wins, "violation_scenes": bad,
            "passes": wins >= 0.9 * len(pool) and not bad, "reasons": dict(Counter(o.reason for o in done)),
            "successes_by_item": [sum(x) for x in by_item]}


def unlabelled(x):
    return replace(x, item=0) if isinstance(x, t.Task) else replace(x, task=replace(x.task, item=0))


def study(job):
    seed, method = job
    slips = t.frictions(seed)
    pool = t.tasks(seed, t.TEST, SCENES)
    if method == "constant":
        cells = []
        for v in SPEEDS:
            motions = [w.demonstrate(SEVEN, task.scene.observation, w.POST) for task in pool]
            motions = [c.with_time(SEVEN, m, min(c.length(m) / v, 8.0)) for m in motions]
            cells.append(cell(seed, method, {"speed": v}, pool, motions, slips))
        return {"cells": cells}
    target = t.demonstrations(seed, SEVEN, t.TARGET, max(t.BUDGETS), obstacle=w.POST)
    source = []
    if method[0] == "P":
        source = t.demonstrations(seed, SIX, t.SOURCE, t.ITEMS * t.SOURCE_PER_ITEM, rushed=t.RUSHED)
    log = {"target_ok": sum(r.outcome.success for r in target), "target_s": [r.outcome.duration_s for r in target]}
    if source:
        log |= {"source_ok": sum(r.outcome.success for r in source), "source_arrived": sum(
            t.arrived(r.outcome) for r in source)}
    if method == "P arrived":
        source = [r for r in source if t.arrived(r.outcome)]
    if method == "P curated":
        source = [r for r in source if r.outcome.success]
    blind = unlabelled if method == "A unlabelled" else lambda x: x
    cells = []
    for n in t.BUDGETS:
        model = t.fit([blind(r) for r in source + target[:n]])
        cells.append(cell(seed, method, {"demos": n}, pool, [t.propose(model, blind(x)) for x in pool], slips))
    return {"log": log, "cells": cells}


def main():
    jobs = [(seed, method) for seed in SEEDS for method in METHODS]
    with ProcessPoolExecutor() as workers:
        done = dict(zip(jobs, workers.map(study, jobs), strict=True))
    need, rank = {}, {}
    for (seed, method), result in done.items():
        if method == "constant":
            continue
        passed = [x["demos"] for x in result["cells"] if x["passes"]]
        need[seed, method] = passed[0] if passed else None
        rank[seed, method] = passed[0] if passed else 99

    def seconds(seed, method):
        n = need[seed, method]
        return None if n is None else sum(done[seed, method]["log"]["target_s"][:n])

    gates = {
        "G1": all(rank[s, "A"] >= 3 for s in SEEDS),
        "G2": all(None not in (seconds(s, "A"), seconds(s, "P curated")) and seconds(s, "A") > 0
                  and seconds(s, "P curated") <= 0.7 * seconds(s, "A") for s in SEEDS),
        "G3": all(sum(rank[s, m] > rank[s, "P curated"] for s in SEEDS) >= 3 for m in ("P raw", "P arrived")),
        "G4": not any(x["passes"] for s in SEEDS for x in done[s, "constant"]["cells"]),
    }
    for seed in SEEDS:
        print(f"seed {seed} slips {[round(x, 3) for x in t.frictions(seed)]} log "
              f"{ {k: v for k, v in done[seed, 'P raw']['log'].items() if k != 'target_s'} }")
        for m in METHODS:
            cells = done[seed, m]["cells"]
            print(f"  {m:12} {'' if m == 'constant' else f'needs {need[seed, m]}'}:", " ".join(
                f"{x.get('demos', x.get('speed'))}:{x['successes']}!{x['violation_scenes']}" for x in cells))
    print(gates)
    if len(sys.argv) > 1:
        report = {
            "scope": "DEVELOPMENT_DIAGNOSTIC", "brown_method_run": False, "gates": gates,
            "needs": {m: [need[s, m] for s in SEEDS] for m in METHODS if m != "constant"},
            "seconds": {m: [None if (v := seconds(s, m)) is None else round(v, 3) for s in SEEDS]
                        for m in METHODS if m != "constant"},
            "seeds": [{"seed": s, "frictions": [round(x, 5) for x in t.frictions(s)], "log": done[s, "P raw"]["log"],
                       "cells": [x for m in METHODS for x in done[s, m]["cells"]]} for s in SEEDS],
        }
        with open(sys.argv[1], "x", encoding="utf-8", newline="\n") as f:
            json.dump(report, f, indent=1)
            f.write("\n")


if __name__ == "__main__":
    main()
