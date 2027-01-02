"""v0.7 M3 study: does Brown keep the right source demonstrations without seeing outcomes?

`experience` reads the recorded log and the published target facts. The labels used to
grade it come from the scorer at every physics step and are joined afterwards by record id.

Gates, fixed before the first run on seeds 791-795. That run missed G2 at 25 Hz (107 of 119),
so the command check was corrected and seeds 796-800 were opened once with the same gates:

    G1  no record the scorer failed becomes a training row, at 25, 50 or 100 Hz
    G2  at least 90% of the records the scorer passed become training rows, at every rate
    G3  carry detection F1 is at least 0.95 at every rate (one-to-one, time IoU >= 0.5)
    G4  every damaged record, unknown spec and impossible target gets its expected verdict,
        and a 60 ms gap changes no verdict
    G5  every proposed cylinder path clears the post by a calculation that does not use MuJoCo

The contract's one-threshold rule (PT) is graded on the same records and reported beside
Brown. It is not a gate: if it does as well, that is a finding about Brown.
"""

import json
import platform
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path
from time import perf_counter

import numpy as np

from . import cargo as c
from . import experience as x
from . import items as t
from . import workcell as w
from .arms import SEVEN, SIX, route
from .simulator import DT, mujoco

SEEDS = tuple(range(796, 801))
RATES = (25, 50, 100)
EMPTY = 8  # grasps per seed that miss the cylinder on purpose
TARGET = x.Target(SEVEN, w.POST)
OPEN_TABLE = x.Target(SEVEN, None)


def keep(log, rows):
    return replace(log, **{k: tuple(getattr(log, k)[i] for i in rows)
                           for k in ("time", "tool", "part", "disc", "left", "right")})


def blank(log, field, rows):
    values = list(getattr(log, field))
    for i in rows:
        values[i] = None
    return replace(log, **{field: tuple(values)})


def damaged(log, seen, other):
    """(name, record, transition, target, search limit, allowed verdicts) for one sound log."""
    n = len(log.time)
    first, last = seen.stages["lift"][0], seen.stages["lower"][1]
    middle = sum(seen.stages["carry"]) // 2
    swapped = list(log.time)
    swapped[middle], swapped[middle + 1] = swapped[middle + 1], swapped[middle]
    logs = {
        "gap_80ms_in_carry": (keep(log, [i for i in range(n) if not middle <= i < middle + 3]), "PARTIAL"),
        "recording_ends_before_release": (keep(log, range(last + 1)), "PARTIAL"),
        "recording_starts_after_grasp": (keep(log, range(first, n)), "PARTIAL"),
        "disc_lost_for_one_sample": (blank(log, "disc", [middle]), "PARTIAL"),
        "disc_never_recorded": (blank(log, "disc", range(n)), "PARTIAL"),
        "contact_lost_after_release": (blank(log, "left", range(last + 1, n)), "PARTIAL"),
        "contact_never_recorded": (blank(blank(log, "left", range(n)), "right", range(n)), "INSUFFICIENT_EVIDENCE"),
        "time_runs_backwards": (replace(log, time=tuple(swapped)), "INSUFFICIENT_EVIDENCE"),
        "command_of_another_record": (replace(log, command=other.command), "PARTIAL"),
        "time_in_milliseconds": (replace(log, time=tuple(1000 * v for v in log.time)), "INSUFFICIENT_EVIDENCE"),
    }
    for name, (bad, verdict) in logs.items():
        yield name, bad, x.observe(bad), TARGET, None, verdict
    yield "transition_of_another_record", log, x.observe(other), TARGET, None, "INSUFFICIENT_EVIDENCE"
    for name, change, verdict in (
        ("gripper_too_narrow", {"arm": replace(SEVEN, opening=0.034)}, "INCOMPATIBLE"),
        ("payload_too_small", {"arm": replace(SEVEN, payload=0.10)}, "INCOMPATIBLE"),
        ("diameter_unknown", {"diameter": None}, "INSUFFICIENT_EVIDENCE"),
        ("load_unknown", {"load": None}, "INSUFFICIENT_EVIDENCE"),
        ("cargo_tolerance_unknown", {"cargo_tolerance": None}, "INSUFFICIENT_EVIDENCE"),
    ):
        yield name, log, seen, replace(TARGET, **change), None, verdict
    yield "search_budget_used_up", log, seen, TARGET, 1, "INSUFFICIENT_EVIDENCE"


def clearance(motion) -> float:
    """Distance from the cylinder wall to the square post, from the route points alone."""
    gap = np.maximum(np.abs(route(motion, 2001) - w.POST.center) - w.POST.half, 0)
    return float(np.hypot(*gap.T).min()) - x.Target.diameter / 2


def simple_rule(log) -> bool:
    """PT: keep a log if the disc was seen and never moved more than 5 mm on the cylinder."""
    gap = np.array([np.subtract(d, p) for d, p in zip(log.disc, log.part, strict=True) if d and p])
    return len(gap) > 0 and bool(np.linalg.norm(gap[:, :2] - gap[0, :2], axis=1).max() <= c.SHIFT_LIMIT
                                 and np.abs(gap[:, 2] - c.SEAT).max() <= c.FELL)


def held_interval(readings, bounce=round(0.020 / DT)):
    """Label: longest run in which both pads press, from every physics step.
    Breaks shorter than 20 ms are a bounce at touchdown, not a release."""
    both = np.r_[False, (readings[:, 9] > 0.1) & (readings[:, 10] > 0.1), False]
    edges = np.flatnonzero(np.diff(both.astype(int)))
    if not len(edges):
        return None
    inner = edges[1:-1].reshape(-1, 2)
    edges = np.r_[edges[0], inner[inner[:, 1] - inner[:, 0] >= bounce].ravel(), edges[-1]].reshape(-1, 2)
    a, b = edges[np.argmax(edges[:, 1] - edges[:, 0])]
    return a * DT, (b - 1) * DT


def overlap(a, b) -> float:
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0])) / (max(a[1], b[1]) - min(a[0], b[0]))


def study(seed):
    slips = t.frictions(seed)
    runs = [(d, False) for d in t.demonstrations(seed, SIX, t.SOURCE, t.ITEMS * t.SOURCE_PER_ITEM, rushed=t.RUSHED)]
    for d in runs[:EMPTY]:
        m = d[0].motion
        shifted = [(p[0] - 0.06, p[1]) for p in (m.pick, m.place, *m.via)]
        runs.append((replace(d[0], motion=replace(m, pick=shifted[0], place=shifted[1], via=tuple(shifted[2:]))), True))
    transitions, decisions, graded = [], [], []
    sound = []
    for d, empty in runs:
        got = []
        outcome = c.execute(SIX, d.task.scene, d.motion, slips[d.task.item], recorder=got.append)
        name = d.task.scene.id + ("-empty" if empty else "")
        label = None if empty else held_interval(got[0])
        row = {"record": name, "scorer": outcome.reason, "empty": empty, "rates": {}}
        for hz in RATES:
            log = x.record(name, SIX.name, d.task.item, d.task.scene.observation.goal, d.motion, got[0], hz=hz)
            seen = x.observe(log)
            found = None
            if seen.stages["lift"]:
                found = log.time[seen.stages["lift"][0]], log.time[seen.stages["lower"][1] if seen.stages["lower"]
                                                                  else seen.stages["carry"][1]]
            verdict = x.decide(log, seen, TARGET if hz == 50 else OPEN_TABLE)
            row["rates"][hz] = {
                "teaches": verdict.teaches, "verdict": verdict.verdict, "found": found is not None,
                "matched": bool(found and label and overlap(found, label) >= 0.5),
                "edges_s": [abs(p - q) for p, q in zip(found, label, strict=True)] if found and label else None,
                "simple_rule": simple_rule(log),
            }
            if hz == 50:
                transitions.append(asdict(seen))
                decisions.append(asdict(verdict))
                if verdict.teaches:
                    row["clearance_m"] = clearance(verdict.motion)
                    sound.append((log, seen, verdict))
        graded.append(row)
    defects = Counter()
    for i, (log, seen, verdict) in enumerate(sound):
        other = sound[i - 1][0]
        for name, bad, view, target, limit, expected in damaged(log, seen, other):
            result = x.decide(bad, view, target, **({"limit": limit} if limit else {}))
            defects[name, result.verdict == expected and not result.teaches, simple_rule(bad)] += 1
        middle = sum(seen.stages["carry"]) // 2
        near = keep(log, [k for k in range(len(log.time)) if not middle <= k < middle + 2])
        same = x.decide(near, x.observe(near), TARGET).verdict == verdict.verdict
        defects["gap_60ms_is_allowed", same, simple_rule(near)] += 1
    return transitions, decisions, graded, [[*k, v] for k, v in defects.items()]


def summarize(graded, defects, decisions):
    rates = {}
    for hz in RATES:
        rows = [(r, r["rates"][hz]) for r in graded]
        good = [v for r, v in rows if r["scorer"] == "success"]
        bad = [v for r, v in rows if r["scorer"] != "success"]
        carried = [v for r, v in rows if r["scorer"] != "success" and not r["empty"]]
        hits, found = sum(v["matched"] for _, v in rows), sum(v["found"] for _, v in rows)
        events = sum(not r["empty"] for r, _ in rows)
        precision, recall = hits / max(found, 1), hits / events
        edges = [e for _, v in rows if v["edges_s"] for e in v["edges_s"]]
        rates[hz] = {
            "scorer_passed": len(good), "kept": sum(v["teaches"] for v in good),
            "scorer_failed": len(bad), "wrongly_kept": sum(v["teaches"] for v in bad),
            "simple_rule_kept": sum(v["simple_rule"] for v in good),
            "simple_rule_wrongly_kept": {"carried": sum(v["simple_rule"] for v in carried), "carried_total": len(carried),
                                         "empty": sum(v["simple_rule"] for v in bad) - sum(
                                             v["simple_rule"] for v in carried)},
            "carry": {"events": events, "found": found, "matched": hits,
                      "f1": round(2 * precision * recall / max(precision + recall, 1e-12), 4),
                      "max_edge_error_s": round(max(edges), 4)},
        }
    table = {}
    for name, good, simple, n in defects:
        row = table.setdefault(name, {"as_expected": 0, "other": 0, "simple_rule_kept": 0})
        row["as_expected" if good else "other"] += n
        row["simple_rule_kept"] += n * simple
    clear = [r["clearance_m"] for r in graded if "clearance_m" in r]
    gates = {
        "G1": all(r["wrongly_kept"] == 0 and r["scorer_failed"] > 0 for r in rates.values()),
        "G2": all(r["kept"] >= 0.9 * r["scorer_passed"] for r in rates.values()),
        "G3": all(r["carry"]["f1"] >= 0.95 for r in rates.values()),
        "G4": bool(table) and all(r["other"] == 0 and r["as_expected"] > 0 for r in table.values()),
        "G5": bool(clear) and min(clear) > 0,
    }
    return {
        "rates": rates, "defects": table, "verdicts": dict(Counter(d["verdict"] for d in decisions)),
        "reasons": dict(Counter(r for d in decisions for r in d["reasons"])),
        "min_clearance_mm": round(1000 * min(clear), 2) if clear else None, "gates": gates,
    }


def run(out: Path, seeds=SEEDS):
    out.mkdir(parents=True, exist_ok=False)
    start = perf_counter()
    with ProcessPoolExecutor(min(len(seeds), 8)) as pool:
        parts = list(pool.map(study, seeds))
    transitions, decisions, graded, defects = ([r for p in parts for r in p[k]] for k in range(4))
    result = summarize(graded, defects, decisions)
    summary = {
        "schema": "brown.experience.v0.7-m3", "scope": "SIMULATION_ONLY", "physical_reuse": "BLOCKED",
        "status": "PASSED" if all(result["gates"].values()) else "BLOCKED", "seeds": list(seeds), **result,
        "limits": {"shift_error_m": x.SHIFT_ERROR, "cargo_tolerance_m": c.SHIFT_LIMIT, "resolution_m": x.RESOLUTION},
        "runtime": {"python": platform.python_version(), "os": platform.system(), "mujoco": mujoco.__version__,
                    "numpy": np.__version__, "elapsed_s": round(perf_counter() - start, 1)},
    }
    for name, rows in (("transitions", transitions), ("decisions", decisions), ("graded", graded)):
        with (out / f"{name}.jsonl").open("x", encoding="utf-8", newline="\n") as f:
            for row in rows:
                f.write(json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n")
    with (out / "summary.json").open("x", encoding="utf-8", newline="\n") as f:
        json.dump(summary, f, indent=2, allow_nan=False)
        f.write("\n")
    return summary
