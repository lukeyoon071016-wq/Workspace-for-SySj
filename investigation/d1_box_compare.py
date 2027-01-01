"""Compare box-table runs across machines, and with the plane reference."""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

reference, folder = map(Path, sys.argv[1:])


def rows(path):
    with path.open(encoding="utf-8") as f:
        return [json.loads(x) for x in f]


runs = []
for job in sorted(folder.iterdir()):
    for variant in ("default", "other"):
        p = job / variant
        if p.exists():
            env = json.loads((p / "environment.json").read_bytes())
            kernel = next(b["architecture"] for b in env["blas"] if b["architecture"])
            runs.append((f"{job.name}/{variant}", f"{env['cpu']} {kernel}", p))

for profile in ("legacy", "expanded"):
    print("\n##", profile)
    base = None
    for name, cpu, p in runs:
        out = p / profile
        if not out.exists():
            continue
        trials = {(s, t["seed"], t["arm"], t["budget"], t["scene"]): t for s in ("validation", "test") for t in rows(out / f"{s}_trials.jsonl")}
        selected = [(x["seed"], x["arm"], x["budget"]) for x in json.loads((out / "selection.json").read_bytes())]
        if base is None:
            base = trials, selected
            summary = json.loads((out / "summary.json").read_bytes())
            print("status", summary["status"], "| E budgets", [b for s, a, b in selected if a == "E"],
                  "| A", [b for s, a, b in selected if a == "A"], "| B", [b for s, a, b in selected if a == "B"])
            print("reasons by arm", {a: dict(Counter(t["reason"] for k, t in trials.items() if k[2] == a)) for a in "ABCDE"})
            path = reference / ("" if profile == "legacy" else "expanded") / "curves.csv"
            with path.open(encoding="utf-8") as f, (out / "curves.csv").open(encoding="utf-8") as g:
                changed = [(x["split"], x["seed"], x["arm"], x["budget"], x["successes"], y["successes"], x["failures"], y["failures"])
                           for x, y in zip(csv.DictReader(f), csv.DictReader(g)) if (x["successes"], x["violations"]) != (y["successes"], y["violations"])]
            print(f"plane reference -> box: {len(changed)} rows changed successes or violations")
            for c in changed:
                print("   ", *c)
        flips = [(k, base[0][k]["reason"], t["reason"]) for k, t in trials.items() if t["reason"] != base[0][k]["reason"]]
        success = [f for f in flips if "success" in f[1:]]
        print(f"{name} [{cpu}]: reason differs {len(flips)}, success flips {success}, selection equal {selected == base[1]}")
        for f in flips[:6]:
            print("      ", f)
