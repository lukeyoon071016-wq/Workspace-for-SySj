"""Recompute the M4 verdict from the stored scene ledger, without importing the study code.

    python docs/v0.7/transfer/recompute.py RESULT_DIR

Reads runs, cells (only for which run belongs to which scene), source times and the frozen
selection. Exits with an error if anything differs from summary.json.
"""

import csv
import gzip
import json
import sys
from hashlib import sha256
from pathlib import Path

METHODS, BUDGETS = ("A", "PR", "PA", "PT", "PH", "ES", "EP"), (0, 1, 2, 4, 8, 16, 24, 32)


def rows(folder, name):
    path = folder / f"{name}.jsonl"
    raw = path.read_bytes() if path.exists() else gzip.decompress((folder / f"{name}.jsonl.gz").read_bytes())
    return [json.loads(line) for line in raw.decode("utf-8").splitlines()]


def check(good, what):
    if not good:
        raise ValueError("report disagrees with its own ledger: " + what)


def recompute(folder):
    folder = Path(folder)
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    frozen = json.loads((folder / "selection.json").read_text(encoding="utf-8"))
    check(sha256((folder / "selection.json").read_bytes().replace(b"\r\n", b"\n")).hexdigest() == summary["selection_sha256"],
          "selection.json is not the frozen one")
    runs = {(r["split"], r["seed"], r["run"]): r for r in rows(folder, "runs")}
    time = {r["seed"]: r["target_s"] for r in rows(folder, "source")}
    seeds = sorted(time)
    good, wins = {}, {}
    for split in ("validation", "test"):
        cells = rows(folder, f"{split}_cells")
        wanted = {(s, m, b) for s in seeds for m in METHODS for b in BUDGETS}
        check({(r["seed"], r["method"], r["budget"]) for r in cells} == wanted and len(cells) == len(wanted),
              "missing or duplicate cells")
        for cell in cells:
            done = [runs[split, cell["seed"], i] for i in cell["runs"]]
            check(len(done) == len({r["scene"] for r in done}) == 104,
                  "missing scenes")
            key = split, cell["seed"], cell["method"], cell["budget"]
            wins[key] = sum(r["success"] for r in done)
            check(all(not (r["success"] and r["violations"]) for r in done),
                  "a violation was counted as a success")
            good[key] = wins[key] / 104 >= 0.9 and not any(r["violations"] for r in done)
    with (folder / "curves.csv").open(encoding="utf-8", newline="") as f:
        curves = list(csv.DictReader(f))
    check(len(curves) == len(wins) and all(
        (int(r["successes"]), r["passes"] == "True") == (wins[k], good[k]) for r in curves
        for k in [(r["split"], int(r["seed"]), r["method"], int(r["budget"]))]), "curves.csv differs from the scene ledger")
    need, tried = {}, {}
    for s in seeds:
        for m in METHODS:
            passed = [b for b in BUDGETS if good["validation", s, m, b]]
            budget = passed[0] if passed else None
            check([r["budget"] for r in frozen["selected"] if (r["seed"], r["method"]) == (s, m)] == [budget],
                  "selection does not follow from validation")
            last = 32 if budget is None else budget
            tried[s, m] = last
            need[s, m] = sum(time[s][:last]), budget is not None and good["test", s, m, last]
    for r in summary["needs"]:
        seconds, sure = need[r["seed"], r["method"]]
        check(abs(r["lower_bound_s"] - seconds) < 1e-3 and (r["status"] == "CONFIRMED") == sure,
              "needed time or status")
        check((r["seconds"] is not None) == sure,
              "needed time of an unconfirmed method")
    total = {m: sum(need[s, m][0] for s in seeds) for m in METHODS}

    def rate(s, m, budget):
        return wins["test", s, m, budget] / 104

    def second(m):
        """Hypothesis 2, conditions 1-3."""
        return (all(need[s, m][1] for s in seeds) and total["PR"] > 0 and (total["PR"] - total[m]) / total["PR"] >= 0.3
                and total[m] - total["PH"] <= 0.1 * total["A"]
                and all(rate(s, "PH", tried[s, m]) - rate(s, m, tried[s, m]) <= 0.05 for s in seeds))

    sure = all(need[s, "EP"][1] for s in seeds)
    first = sure and all(need[s, "EP"][0] <= 0.7 * need[s, "A"][0]
                         and rate(s, "EP", tried[s, "EP"]) - rate(s, "A", tried[s, "A"]) >= -0.05 for s in seeds)
    open_question = sure and not all(need[s, "A"][0] for s in seeds)
    check(summary["hypothesis_1"]["verdict"] == ("INCONCLUSIVE" if open_question else
                                                 "SUPPORTED_IN_SIMULATION" if first else "NOT_SUPPORTED"),
          "hypothesis 1")
    check(summary["hypothesis_2"]["verdict"] == ("SUPPORTED_IN_SIMULATION" if second("EP") else "NOT_SUPPORTED"),
          "hypothesis 2")
    check(summary["one_threshold_rule"]["passed"] == second("PT"),
          "one-threshold rule")
    check(summary["brown_specific_claim"] == (second("EP") and not second("PT")),
          "Brown-specific claim")
    return {"seeds": seeds, "totals_s": {m: round(v, 3) for m, v in total.items()},
            "confirmed": {m: sum(need[s, m][1] for s in seeds) for m in METHODS},
            "hypothesis_1": first, "hypothesis_2": second("EP"), "one_threshold_rule": second("PT")}


if __name__ == "__main__":
    print(json.dumps(recompute(sys.argv[1]), indent=1))
