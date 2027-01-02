"""v0.7 M4 main study: seven ways of using old logs, one learner, one planner, one scorer.

Order of work, enforced by `run`:

    1  pilot seed: every careful demonstration must succeed, otherwise stop
    2  all seeds: source logs, target demonstrations, lessons, validation
    3  freeze: the smallest passing budget per seed and method is written to selection.json
    4  only now are the test scenes generated and run, at every budget
    5  the verdict is computed from the stored cells

The rules are in docs/v0.7/EXPERIMENT.md. Everything a method may read is in `Lesson` and in
the observation of a scene; outcomes reach PH alone.
"""

import csv
import hashlib
import json
import platform
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
from itertools import accumulate
from math import nan
from os import cpu_count
from pathlib import Path
from time import perf_counter

import numpy as np

from . import cargo as c
from . import experience as x
from . import items as t
from . import planner
from . import workcell as w
from .arms import SEVEN, SIX, Arm, Motion, Refusal, plan
from .evidence import Observation
from .experience_study import TARGET, keep, simple_rule
from .experiment import SPLITS, wilson
from .simulator import DT, HALF_HEIGHT, mujoco

SEEDS, PILOT = tuple(range(701, 711)), 720
DEV_SEEDS, DEV_PILOT = tuple(range(791, 796)), 790
METHODS = ("A", "PR", "PA", "PT", "PH", "ES", "EP")
SOURCES = t.ITEMS * t.SOURCE_PER_ITEM
VALIDATION = 14  # random stream; items.py holds the other three
SCENES = 104
GOAL = 0.90
SAVING, MARGIN, CLOSE = 0.30, 0.05, 0.10
# Share of cut logs measured in docs/v0.7/FIELD.md, scaled to 32 logs.
CUTS = ("both",) * 4 + ("start",) * 2 + ("end",) * 6
CUT_START, CUT_END = (0.10, 0.30), (0.20, 0.40)  # s after the approach / the retreat begins
RESAMPLES = 10_000
WORKERS = 5  # about 200 MB each; the results do not depend on it
# Published upper bound for cylinder and disc: the heaviest test cylinder is 0.12 kg, the disc 0.01 kg.
JOB = replace(TARGET, load=0.13)


@dataclass(frozen=True)
class Lesson:
    """One training row: what the learner may see of a demonstration."""

    record: str
    row: t.Demo


@lru_cache(maxsize=4096)
def route(arm: Arm, obs: Observation, obstacle) -> Motion:
    """The shared planner. Demonstrators and all methods take the same route for the same points."""
    found = planner.search(arm, obs.start, obs.goal, w.LIFT, obstacle)
    if found.motion is None:
        raise Refusal(found.reason)
    return found.motion


def blind(demo: t.Demo) -> t.Demo:
    """Drop the outcome and the scene's hidden truth."""
    scene = replace(demo.task.scene, true_start=(nan, nan), mass_kg=nan, friction=nan)
    return replace(demo, task=replace(demo.task, scene=scene), outcome=None)


def cuts(seed: int) -> dict[int, tuple[float | None, float | None]]:
    """Which source logs start or stop while the arm moves. Drawn without regard to pace."""
    rng = np.random.default_rng([seed, t.SOURCE, 96])
    chosen = rng.choice(SOURCES, len(CUTS), replace=False)
    first, last = rng.uniform(*CUT_START, len(CUTS)), rng.uniform(*CUT_END, len(CUTS))
    return {int(i): (None if kind == "end" else float(a), None if kind == "start" else float(b))
            for i, kind, a, b in zip(chosen, CUTS, first, last, strict=True)}


def cut(log: x.Record, start: float | None, stop: float | None) -> x.Record:
    """Shorten the observations only; the command and the trial itself are untouched."""
    marks = plan(SIX, log.command).marks
    first = -1.0 if start is None else marks["approach"] * DT + start
    last = 1e9 if stop is None else marks["retreat"] * DT + stop
    return keep(log, [i for i, v in enumerate(log.time) if first - 1e-9 <= v <= last + 1e-9])


def arrived(log: x.Record) -> bool:
    """PA: the log ends with the cylinder standing at the goal."""
    end = log.part[-1]
    return end is not None and float(np.hypot(end[0] - log.goal[0], end[1] - log.goal[1])) <= x.GOAL_M and abs(
        end[2] - HALF_HEIGHT) <= x.STILL_M


def lessons(method: str, logs, rows, decisions, labels=None) -> list[Lesson]:
    """Source rows for one method. `labels` are a person's marks and exist for PH only."""
    if (labels is not None) != (method == "PH"):
        raise ValueError("human marks belong to PH and to nobody else")
    if method == "A":
        return []
    use = {
        "PR": lambda i: True, "PA": lambda i: arrived(logs[i]), "PT": lambda i: simple_rule(logs[i]),
        "PH": lambda i: labels[i], "ES": lambda i: decisions[i].teaches, "EP": lambda i: decisions[i].teaches,
    }[method]
    out = []
    for i, (log, row) in enumerate(zip(logs, rows, strict=True)):
        if use(i):
            motion, post = (decisions[i].motion, True) if method == "EP" else (log.command, False)
            out.append(Lesson(log.id, replace(row, motion=motion, post=post)))
    return out


def source_logs(seed: int, demos, slips):
    """Record every source demonstration, then cut the observations of some."""
    short, logs = cuts(seed), []
    for i, d in enumerate(demos):
        got = []
        c.execute(SIX, d.task.scene, d.motion, slips[d.task.item], recorder=got.append)
        log = x.record(d.task.scene.id, SIX.name, d.task.item, d.task.scene.observation.goal, d.motion, got[0])
        logs.append(cut(log, *short[i]) if i in short else log)
    return logs


def demos(seed: int):
    source = t.demonstrations(seed, SIX, t.SOURCE, SOURCES, rushed=t.RUSHED)
    target = t.demonstrations(seed, SEVEN, t.TARGET, max(t.BUDGETS), obstacle=w.POST, draft=route)
    return source, target


def pilot(seed: int) -> dict:
    """Do the demonstrators work? Rushed source demonstrations are expected to fail."""
    source, target = demos(seed)
    careful = [d for i, d in enumerate(source) if i not in t.hurried(seed, t.SOURCE, SOURCES, t.RUSHED)]
    rows = {"source_careful": careful, "target": target}
    out = {k: {"n": len(v), "successes": sum(d.outcome.success for d in v),
               "violations": sum(bool(d.outcome.violations) for d in v),
               "reasons": dict(Counter(d.outcome.reason for d in v))} for k, v in rows.items()}
    return {"seed": seed, **out, "passed": all(v["successes"] == v["n"] and not v["violations"] for v in out.values())}


class Bench:
    """Runs one split of one seed. Identical scene and command share one physics run."""

    def __init__(self, seed, stream, objects):
        self.pool = t.tasks(seed, stream, SCENES, objects=objects)
        self.slips = t.frictions(seed)
        self.seen, self.runs = {}, []
        self.routes = [[] for _ in self.pool]

    def run(self, k, motion, refusal=None):
        key = k, motion, refusal
        if key not in self.seen:
            task = self.pool[k]
            if refusal:
                outcome = c.Outcome(False, refusal, 0)
            else:
                outcome = t.execute(SEVEN, task, motion, self.slips, w.POST)
            way = None
            if motion:
                shape = [motion.pick, motion.place, motion.via, motion.lift]
                if shape not in self.routes[k]:
                    self.routes[k].append(shape)
                way = self.routes[k].index(shape)
            self.seen[key] = len(self.runs)
            self.runs.append({
                "scene": task.scene.id, "route": way, "travel_s": motion.travel if motion else None,
                "success": outcome.success, "reason": outcome.reason, "violations": list(outcome.violations),
                "shift_m": outcome.shift_m, "final_error_m": outcome.final_error_m, "duration_s": outcome.duration_s,
            })
        return self.seen[key]

    def cell(self, model):
        ids = []
        for k, task in enumerate(self.pool):
            hidden = replace(task, scene=replace(task.scene, true_start=(nan, nan), mass_kg=nan, friction=nan))
            try:
                ids.append(self.run(k, t.propose(model, hidden, draft=route)))
            except Refusal as error:
                ids.append(self.run(k, None, str(error)))
        return ids


def evaluate(seed, split, stream, objects, taught, target):
    """Every method at every budget on one split."""
    bench, start, cells = Bench(seed, stream, objects), perf_counter(), []
    for method in METHODS:
        for n in t.BUDGETS:
            rows = [s.row for s in taught[method]] + target[:n]
            ids = bench.cell(t.fit(rows))
            done = [bench.runs[i] for i in ids]
            cells.append({
                "split": split, "seed": seed, "method": method, "budget": n, "n": len(ids),
                "successes": sum(r["success"] for r in done), "violation_scenes": sum(bool(r["violations"]) for r in done),
                "reasons": dict(Counter(r["reason"] for r in done)),
                "violations": dict(Counter(v for r in done for v in r["violations"])),
                "successes_by_item": [sum(r["success"] for r, k in zip(done, bench.pool, strict=True) if k.item == i)
                                      for i in range(t.ITEMS)],
                "source_rows": len(taught[method]), "runs": ids,
            })
    scenes = [{"split": split, "seed": seed, "item": k.item, **asdict(k.scene), "routes": r}
              for k, r in zip(bench.pool, bench.routes, strict=True)]
    runs = [{"split": split, "seed": seed, "run": i, **r} for i, r in enumerate(bench.runs)]
    return cells, runs, scenes, perf_counter() - start


def prepare(job):
    """Demonstrations, lessons and validation for one seed. Runs before the freeze."""
    seed, objects = job
    clock, slips = {}, t.frictions(seed)
    mark = perf_counter()

    def lap(name):
        nonlocal mark
        clock[name], mark = round(perf_counter() - mark, 3), perf_counter()

    source, target = demos(seed)
    logs = source_logs(seed, source, slips)
    lap("demonstrate_and_record_s")
    seen = [x.observe(log) for log in logs]
    lap("brown_observe_s")
    decisions = [x.decide(log, s, JOB) for log, s in zip(logs, seen, strict=True)]
    lap("brown_decide_and_reconstruct_s")
    rows, labels = [blind(d) for d in source], [d.outcome.success for d in source]
    taught = {m: lessons(m, logs, rows, decisions, labels if m == "PH" else None) for m in METHODS}
    lap("select_rows_s")
    hidden = [blind(d) for d in target]
    cells, runs, scenes, spent = evaluate(seed, "validation", VALIDATION, objects, taught, hidden)
    clock["validation_s"] = round(spent, 3)
    short = cuts(seed)
    record = {
        "seed": seed, "frictions": slips, "source_ok": sum(labels), "target_ok": sum(d.outcome.success for d in target),
        "target_s": [d.outcome.duration_s for d in target], "source_s": [d.outcome.duration_s for d in source],
        "source": [{"record": log.id, "item": log.item, "scorer": d.outcome.reason, "cut": short.get(i),
                    "rushed": i in t.hurried(seed, t.SOURCE, SOURCES, t.RUSHED),
                    "used_by": [m for m in METHODS if log.id in {s.record for s in taught[m]}]}
                   for i, (log, d) in enumerate(zip(logs, source, strict=True))],
    }
    training = [{"seed": seed, "method": m, "record": s.record, "item": s.row.task.item, "post": s.row.post,
                 **asdict(s.row.motion)} for m in METHODS for s in taught[m]]
    training += [{"seed": seed, "method": "target", "record": d.task.scene.id, "item": d.task.item, "post": d.post,
                  **asdict(d.motion)} for d in hidden]
    return {"record": record, "cells": cells, "runs": runs, "scenes": scenes, "clock": clock, "training": training,
            "logs": [{"seed": seed, "sha256": log.digest(), **asdict(log)} for log in logs],
            "transitions": [{"seed": seed, **asdict(s)} for s in seen],
            "decisions": [{"seed": seed, **asdict(d)} for d in decisions], "taught": taught, "target": hidden}


def examine(job):
    """The test split of one seed. Called only after the freeze."""
    seed, objects, taught, target = job
    return evaluate(seed, "test", t.TEST, objects, taught, target)


def passes(cell) -> bool:
    return cell["successes"] >= GOAL * cell["n"] and cell["violation_scenes"] == 0


def select(cells) -> dict:
    """(seed, method) -> smallest budget whose validation cell passes, or None."""
    out = {}
    for cell in sorted(cells, key=lambda r: r["budget"]):
        key = cell["seed"], cell["method"]
        if out.get(key) is None:
            out[key] = cell["budget"] if passes(cell) else None
    return out


def spent(target_s, n) -> float:
    return round([0, *accumulate(target_s)][n], 6)


def confirm(selection, test, target_s) -> dict:
    """Needed target time per seed and method. An unconfirmed one keeps a lower bound, never a value."""
    at = {(r["seed"], r["method"], r["budget"]): r for r in test}
    out = {}
    for (seed, method), n in selection.items():
        last = max(t.BUDGETS) if n is None else n
        cell = at[seed, method, last]
        status = "NOT_REACHED" if n is None else "CONFIRMED" if passes(cell) else "NOT_CONFIRMED"
        out[seed, method] = {
            "status": status, "budget": n, "last_tried": last, "seconds": spent(target_s[seed], last) if
            status == "CONFIRMED" else None, "lower_bound_s": spent(target_s[seed], last),
            "test_successes": cell["successes"], "test_violations": cell["violation_scenes"], "n": cell["n"],
        }
    return out


def interval(values, statistic):
    """Percentile interval over whole seeds."""
    rng = np.random.default_rng(0)
    rows = np.array(values, float)
    picks = rng.integers(len(rows), size=(RESAMPLES, len(rows)))
    with np.errstate(divide="ignore", invalid="ignore"):
        got = np.array([statistic(rows[p]) for p in picks])
    got = got[np.isfinite(got)]
    return [round(float(v), 4) for v in np.quantile(got, (0.025, 0.975))] if len(got) else None


def saving(rows):
    """Share of the baseline's time that the method avoids; columns are method, baseline."""
    mine, other = rows[:, 0].sum(), rows[:, 1].sum()
    return (other - mine) / other if other else nan


def without_review(method, needs, test, seeds) -> dict:
    """Conditions 1-3 of hypothesis 2 for EP, or for PT as the one-threshold control."""
    at = {(r["seed"], r["method"], r["budget"]): r for r in test}
    mine = [needs[s, method]["seconds"] for s in seeds]
    if None in mine:
        return {"confirmed_on_every_seed": False, "passed": False}
    total = {m: sum(needs[s, m]["lower_bound_s"] for s in seeds) for m in ("A", "PR", "PH")}
    pairs = [[a, needs[s, "PR"]["lower_bound_s"]] for s, a in zip(seeds, mine, strict=True)]
    worse = []
    for s in seeds:
        n = needs[s, method]["budget"]
        gap = (at[s, "PH", n]["successes"] - at[s, method, n]["successes"]) / at[s, method, n]["n"]
        if gap > MARGIN:
            worse.append(s)
    share = saving(np.array(pairs)) if total["PR"] else None
    result = {
        "confirmed_on_every_seed": True,
        "saving_vs_PR": None if share is None else round(share, 4), "saving_vs_PR_ci95": interval(pairs, saving),
        "extra_vs_PH_s": round(sum(mine) - total["PH"], 3), "allowed_extra_s": round(CLOSE * total["A"], 3),
        "extra_vs_PH_ci95_s": interval([[a, needs[s, "PH"]["lower_bound_s"]] for s, a in zip(seeds, mine, strict=True)],
                                       lambda r: float((r[:, 0] - r[:, 1]).sum())),
        "seeds_worse_than_PH": worse,
    }
    result["passed"] = (share is not None and share >= SAVING and sum(mine) - total["PH"] <= CLOSE * total["A"]
                        and not worse)
    return result


def verdict(needs, test, seeds) -> dict:
    """The contract's rules applied to confirmed needs."""
    rate = {k: v["test_successes"] / v["n"] for k, v in needs.items()}
    per_seed = []
    for s in seeds:
        ep, a = needs[s, "EP"], needs[s, "A"]
        row = {"seed": s, "saving_vs_A": None, "baseline": "MEASURED" if a["status"] == "CONFIRMED" else "LOWER_BOUND",
               "success_difference": round(rate[s, "EP"] - rate[s, "A"], 4)}
        if ep["seconds"] is not None and a["lower_bound_s"]:
            row["saving_vs_A"] = round((a["lower_bound_s"] - ep["seconds"]) / a["lower_bound_s"], 4)
        per_seed.append(row)
    sure = all(needs[s, "EP"]["status"] == "CONFIRMED" for s in seeds)
    one = {"per_seed": per_seed}
    if sure:
        one["saving_vs_A_ci95"] = interval([[needs[s, "EP"]["seconds"], needs[s, "A"]["lower_bound_s"]] for s in seeds],
                                           saving)
        one["saving_vs_A"] = round(saving(np.array([[needs[s, "EP"]["seconds"], needs[s, "A"]["lower_bound_s"]]
                                                    for s in seeds])), 4)
    if not sure:
        one["verdict"] = "NOT_SUPPORTED"
    elif any(not needs[s, "A"]["lower_bound_s"] for s in seeds):
        one["verdict"] = "INCONCLUSIVE"
    else:
        good = all(r["saving_vs_A"] >= SAVING and r["success_difference"] >= -MARGIN for r in per_seed)
        one["verdict"] = "SUPPORTED_IN_SIMULATION" if good else "NOT_SUPPORTED"
    two = without_review("EP", needs, test, seeds) | {"human_marks_used": 0}
    two["verdict"] = "SUPPORTED_IN_SIMULATION" if two["passed"] else "NOT_SUPPORTED"
    simple = without_review("PT", needs, test, seeds)
    return {"ep_confirmed_on_every_seed": sure, "hypothesis_1": one, "hypothesis_2": two, "one_threshold_rule": simple,
            "brown_specific_claim": bool(two["passed"] and not simple["passed"])}


def table(path: Path, rows):
    with path.open("x", encoding="utf-8", newline="") as f:
        out = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        out.writeheader()
        out.writerows(rows)


def lines(path: Path, rows):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n")


def dump(path: Path, value):
    path.write_text(json.dumps(value, indent=1, allow_nan=False) + "\n", encoding="utf-8", newline="\n")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pairs(cells, runs, baselines=("PH", "A", "PR", "PT", "ES")):
    """Same seed, budget and scene: who succeeded where the other failed?"""
    ok = {(r["seed"], r["run"]): (r["scene"], r["success"], r["reason"]) for r in runs}
    at = {(r["seed"], r["method"], r["budget"]): r["runs"] for r in cells}
    rows = []
    for (seed, method, n), ids in at.items():
        if method not in baselines:
            continue
        both = [(ok[seed, a], ok[seed, b]) for a, b in zip(at[seed, "EP", n], ids, strict=True)]
        lost = [(a[0], a[2]) for a, b in both if b[1] and not a[1]]
        rows.append({"seed": seed, "budget": n, "baseline": method, "both": sum(a[1] and b[1] for a, b in both),
                     "only_EP": sum(a[1] and not b[1] for a, b in both), "only_baseline": len(lost),
                     "neither": sum(not a[1] and not b[1] for a, b in both),
                     "EP_failures": " ".join(f"{s}:{why}" for s, why in lost)})
    return rows


def code_hash() -> dict:
    here = Path(__file__).parent
    return {p.name: hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for p in sorted(here.glob("*.py")) if not p.name.startswith("test_")}


def run(out: Path, *, dev=False):
    seeds, first = (DEV_SEEDS, DEV_PILOT) if dev else (SEEDS, PILOT)
    # The v0.6 test cylinders stay unused in development.
    unseen = w.OBJECTS if dev else SPLITS["test"][2]
    out.mkdir(parents=True, exist_ok=False)
    began = perf_counter()
    manifest = {
        "schema": "brown.transfer.v0.7-m4", "scope": "SIMULATION_ONLY", "physical_reuse": "BLOCKED",
        "purpose": "DEVELOPMENT" if dev else "MAIN_STUDY", "seeds": list(seeds), "pilot_seed": first,
        "methods": METHODS, "budgets": t.BUDGETS, "scenes_per_split": SCENES,
        "streams": {"source": t.SOURCE, "target": t.TARGET, "validation": VALIDATION, "test": t.TEST},
        "objects_kg_friction": {"validation": w.OBJECTS, "test": unseen},
        "rules": {"success": GOAL, "violations": 0, "saving": SAVING, "margin": MARGIN, "close_to_PH": CLOSE},
        "source": {"logs": SOURCES, "rushed": t.RUSHED, "rushed_pace": t.RUSHED_PACE, "cut": dict(Counter(CUTS)),
                   "cut_start_s": CUT_START, "cut_end_s": CUT_END},
        "arms": [asdict(a) for a in (SIX, SEVEN)], "obstacle": asdict(w.POST), "code_sha256": code_hash(),
        "versions": {"python": platform.python_version(), "os": platform.system(), "mujoco": mujoco.__version__,
                     "numpy": np.__version__},
    }
    frozen = {"manifest_sha256": dump(out / "manifest.json", manifest)}
    check = pilot(first)
    dump(out / "pilot.json", check)
    if not check["passed"]:
        summary = {"schema": manifest["schema"], "purpose": manifest["purpose"], "status": "BLOCKED",
                   "blocked_by": "demonstrators failed on the pilot seed", "pilot": check}
        dump(out / "summary.json", summary)
        return summary
    print("pilot passed", flush=True)
    with ProcessPoolExecutor(min(len(seeds), WORKERS, cpu_count() or 1)) as pool:
        parts = list(pool.map(prepare, [(s, w.OBJECTS) for s in seeds]))
        validation = [r for p in parts for r in p["cells"]]
        selection = select(validation)
        lines(out / "validation_cells.jsonl", validation)
        lines(out / "training.jsonl", [r for p in parts for r in p["training"]])
        frozen["validation_sha256"] = hashlib.sha256((out / "validation_cells.jsonl").read_bytes()).hexdigest()
        frozen["training_sha256"] = hashlib.sha256((out / "training.jsonl").read_bytes()).hexdigest()
        frozen["selected"] = [{"seed": s, "method": m, "budget": n, "reason": None if n is not None else "NOT_REACHED"}
                              for (s, m), n in sorted(selection.items())]
        sha = dump(out / "selection.json", frozen)
        print("selection frozen", sha[:12], round(perf_counter() - began), "s", flush=True)
        exams = list(pool.map(examine, [(s, unseen, p["taught"], p["target"]) for s, p in zip(seeds, parts, strict=True)]))
    test = [r for e in exams for r in e[0]]
    wanted = len(seeds) * len(METHODS) * len(t.BUDGETS)
    if len(test) != wanted or len(validation) != wanted or any(r["n"] != SCENES for r in test + validation):
        raise RuntimeError("missing cells")
    lines(out / "test_cells.jsonl", test)
    exam_runs = [r for e in exams for r in e[1]]
    lines(out / "runs.jsonl", [r for p in parts for r in p["runs"]] + exam_runs)
    lines(out / "scenes.jsonl", [r for p in parts for r in p["scenes"]] + [r for e in exams for r in e[2]])
    lines(out / "source.jsonl", [p["record"] for p in parts])
    for name in ("logs", "transitions", "decisions"):
        lines(out / f"{name}.jsonl", [r for p in parts for r in p[name]])
    target_s = {p["record"]["seed"]: p["record"]["target_s"] for p in parts}
    needs = confirm(selection, test, target_s)
    table(out / "test_pairs.csv", pairs(test, exam_runs))
    table(out / "curves.csv", [
        {"split": r["split"], "seed": r["seed"], "method": r["method"], "budget": r["budget"],
         "target_s": spent(target_s[r["seed"]], r["budget"]), "source_rows": r["source_rows"], "n": r["n"],
         "successes": r["successes"], "violation_scenes": r["violation_scenes"], "passes": passes(r),
         "wilson_low": wilson(r["successes"], r["n"])[0], "wilson_high": wilson(r["successes"], r["n"])[1],
         "worst_item": min(r["successes_by_item"])} for r in validation + test])
    table(out / "costs.csv", [
        {"seed": s, "method": m, "item": item, "quantity": q, "unit": unit, "status": status}
        for (s, m), n in sorted(needs.items()) for item, q, unit, status in (
            ("new_target_demonstrations", n["lower_bound_s"], "simulated_s",
             "MEASURED" if n["status"] == "CONFIRMED" else "LOWER_BOUND"),
            ("records_marked_by_a_person", SOURCES if m == "PH" else 0, "records", "MEASURED"),
            ("mapping_review_and_setup", None, "person_h", "UNMEASURED_COST"),
            ("money", None, "currency", "UNMEASURED_COST"))])
    dump(out / "runtime.json", {"elapsed_s": round(perf_counter() - began, 1), "workers": min(len(seeds), WORKERS, cpu_count() or 1),
                                "seeds": [{"seed": s, **p["clock"], "test_s": round(e[3], 3)}
                                          for s, p, e in zip(seeds, parts, exams, strict=True)]})
    summary = {
        "schema": manifest["schema"], "scope": "SIMULATION_ONLY", "physical_reuse": "BLOCKED",
        "purpose": manifest["purpose"], "status": "COMPLETED", "selection_sha256": sha, "pilot": check,
        "decisions_made": len(validation) * SCENES + len(test) * SCENES,
        "physics_runs": sum(len(p["runs"]) for p in parts) + len(exam_runs),
        "needs": [{"seed": s, "method": m, **v} for (s, m), v in sorted(needs.items())],
        "totals_s": {m: {"seconds": round(sum(needs[s, m]["lower_bound_s"] for s in seeds), 3),
                         "confirmed_seeds": sum(needs[s, m]["status"] == "CONFIRMED" for s in seeds)} for m in METHODS},
        **verdict(needs, test, seeds), "cost_verdict": "UNMEASURED_COST",
    }
    dump(out / "summary.json", summary)
    return summary
