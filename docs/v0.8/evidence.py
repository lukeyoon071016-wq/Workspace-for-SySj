"""What the v0.7 main study left unused. Reads the published ledger only; nothing is run or trained.

    python docs/v0.8/evidence.py

This looks back at seeds 701-710 after their results were known. It motivates v0.8 and proves
nothing: the 0.70 split below was chosen after seeing the numbers.
"""

import gzip
import json
from collections import defaultdict
from pathlib import Path

LEDGER = Path(__file__).resolve().parents[1] / "v0.7/transfer/main-701-710"
G = 9.81
SLIPPED_M = 0.005  # the contract's limit for the disc


def rows(name):
    with gzip.open(LEDGER / f"{name}.jsonl.gz", "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def main():
    limit = {(s["seed"], item): mu * G for s in rows("source") for item, mu in enumerate(s["frictions"])}
    item_of = {r["id"]: r["item"] for r in rows("logs")}
    usable = {r["record"] for r in rows("decisions") if r["verdict"] in ("REUSABLE", "ADAPTABLE")}
    seen = defaultdict(list)  # (seed, item) -> (share of the slip limit, usable, slipped)
    for r in rows("transitions"):
        key = r["seed"], item_of[r["record"]]
        seen[key].append((r["peak_acceleration"] / limit[key], r["record"] in usable, r["cargo_shift"] > SLIPPED_M))

    scene_item = {r["id"]: r["item"] for r in rows("scenes") if r["split"] == "test"}
    run = {(r["seed"], r["run"]): r for r in rows("runs") if r["split"] == "test"}
    score = defaultdict(list)
    for cell in rows("test_cells"):
        if cell["method"] == "EP" and cell["budget"] == 0:
            for i in cell["runs"]:
                r = run[cell["seed"], i]
                score[cell["seed"], scene_item[r["scene"]]].append(r["success"])

    groups = defaultdict(lambda: [0, 0, 0])
    low = []
    for key, logs in sorted(seen.items()):
        fastest = max((share for share, ok, _ in logs if ok), default=None)
        name = "no usable record" if fastest is None else "fastest usable >= 0.70" if fastest >= 0.70 else "fastest usable < 0.70"
        wins, n = sum(score[key]), len(score[key])
        groups[name] = [a + b for a, b in zip(groups[name], (1, wins, n), strict=True)]
        if wins < 0.9 * n:
            slips = sorted(round(share, 2) for share, _, slipped in logs if slipped)
            low.append((key, f"{wins}/{n}", "fastest usable", fastest and round(fastest, 2), "slipped at", slips))
    for name, (items, wins, n) in groups.items():
        print(f"{name}: {items} items, {wins}/{n} test scenes")
    print("items below 90%:", len(low), "of", len(seen))
    for line in low:
        print("  ", *line)
    print("items with a slipped record:", sum(any(s for *_, s in v) for v in seen.values()), "of", len(seen))


if __name__ == "__main__":
    main()
