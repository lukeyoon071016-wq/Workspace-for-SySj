"""Paired learning curves, with validation selection frozen before test generation."""

import csv
import json
import platform
from collections import Counter
from dataclasses import asdict
from math import dist, sqrt
from pathlib import Path
from time import perf_counter

import numpy as np
import sklearn

from .evidence import Observation, carry, translate
from .policy import SOURCE, TARGET, Example, demonstrate, fit, predict, transfer
from .simulator import Scene, execute, mujoco

SEEDS = (61, 62, 63)
BUDGETS = (0, 1, 3, 5, 10, 20)
ARMS = ("A", "B", "E")
THRESHOLD = 0.80
MIN_SAVINGS = 20
MAX_DEGRADATION = 0.05
TRAIN = ((0.060, 0.95), (0.100, 1.15))
# Different random streams for all splits; no evaluation condition in training.
SPLITS = {
    "source": (1, 12, TRAIN),
    "target": (2, 20, TRAIN),
    "validation": (3, 12, ((0.080, 0.85), (0.095, 1.05))),
    "test": (4, 24, ((0.070, 0.70), (0.120, 0.90), (0.060, 1.30), (0.105, 0.80))),
}


def scenes(seed, split):
    stream, count, conditions = SPLITS[split]
    rng = np.random.default_rng([seed, stream])

    def location():
        return rng.uniform([0.20, -0.155], [0.43, 0.155])

    for i in range(count):
        start = location()
        goal = location().round(3)
        while dist(start, goal) < 0.100:
            goal = location().round(3)
        observed = (start + rng.normal(0, 0.0012, 2)).round(3)
        obs = Observation(tuple(observed.tolist()), tuple(goal.tolist()))
        yield Scene(f"{seed}-{split}-{i:02}", obs, tuple(start.tolist()), *conditions[i % len(conditions)])


def preflight():
    rows = []
    for i, (start, goal) in enumerate([((0.25, -0.08), (0.36, 0.09)), ((0.38, 0.12), (0.27, -0.11))]):
        obs = Observation((start[0] + 0.001, start[1] - 0.001), goal)
        scene = Scene(f"pilot-{i}", obs, start, 0.08, 1.1)
        for device in (SOURCE, TARGET):
            outcome, _ = execute(device, scene, demonstrate(device, obs))
            rows.append(dict(scene=scene.id, device=device.mapping, **asdict(outcome)))
    return rows


def _write(path: Path, obj):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, indent=2, allow_nan=False)
        f.write("\n")


def _lines(path: Path, records):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        for row in records:
            f.write(json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n")


def collect(seed):
    """One pool of demonstrations per seed, including failed attempts."""
    demos, rows = [], {"target": [], "A": [], "B": [], "E": []}
    seconds = {"source": [], "target": []}
    for split, device in (("source", SOURCE), ("target", TARGET)):
        for scene in scenes(seed, split):
            cmd = demonstrate(device, scene.observation)
            outcome, raw = execute(device, scene, cmd, record=True)
            if raw is None:
                raise RuntimeError(f"unrecorded demonstration: {scene.id}, {outcome.reason}")
            log = translate(raw)
            seconds[split].append(outcome.duration_s)
            row = Example(log.id, log.observation, log.command)
            evidence = {
                "split": split,
                "scene": asdict(scene),
                "native": asdict(raw),
                "outcome": asdict(outcome),
            }
            if split == "source":
                rows["B"].append(row)
                event = carry(log)
                decision = transfer(log, event)
                evidence.update(candidate=asdict(event) if event else None, transfer=asdict(decision))
                if decision.command is not None:
                    rows["E"].append(Example(log.id, log.observation, decision.command))
            else:
                rows["target"].append(row)
            demos.append(evidence)
    return demos, rows, seconds


def train(seed, rows, seconds):
    if len(seconds["target"]) != len(rows["target"]) or any(t <= 0 for t in seconds["target"]):
        raise ValueError("missing target demonstration duration")
    for budget in BUDGETS:
        target = rows["target"][:budget]
        if len(target) != budget:
            raise ValueError("insufficient target inventory")
        for arm in ARMS:
            source = rows[arm]
            meta = {
                "seed": seed,
                "arm": arm,
                "budget": budget,
                "target_minutes": round(sum(seconds["target"][:budget]) / 60, 9),
                "target_ids": [r.id for r in target],
                "source_ids": [r.id for r in source],
            }
            yield meta, fit(source + target)


def wilson(successes, n):
    z = 1.95996398454
    p = successes / n
    center = p + z * z / (2 * n)
    spread = z * sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return [round((center + sign * spread) / (1 + z * z / n), 6) for sign in (-1, 1)]


def summarize(trials):
    if not trials or len({t["scene"] for t in trials}) != len(trials):
        raise ValueError("empty or repeated evaluation scene")
    n = len(trials)
    wins = sum(t["success"] for t in trials)
    violations = sum(t["collision"] or t["dropped"] for t in trials)
    durations = [t["duration_s"] for t in trials if t["duration_s"] > 0]
    by_condition = {}
    for condition in sorted({t["condition"] for t in trials}):
        group = [t["success"] for t in trials if t["condition"] == condition]
        by_condition[condition] = sum(group) / len(group)
    return {
        "n": n,
        "successes": wins,
        "rate": wins / n,
        "wilson95": wilson(wins, n),
        "violations": violations,
        "passes": wins / n >= THRESHOLD and violations == 0,
        "executed": len(durations),
        "below_recommended": sum(t["below_recommended"] for t in trials),
        "mean_execution_s": round(sum(durations) / len(durations), 6) if durations else None,
        "failures": dict(Counter(t["reason"] for t in trials if not t["success"])),
        "by_condition": by_condition,
        "worst_rate": min(by_condition.values()),
    }


def evaluate(models, split, out: Path):
    trials, curve, manifest = [], [], []
    for seed in SEEDS:
        pool = list(scenes(seed, split))
        manifest.extend(map(asdict, pool))
        for meta, model in models[seed]:
            paired = []
            for scene in pool:
                cmd = predict(model, scene.observation)
                outcome, _ = execute(TARGET, scene, cmd)
                # Post-hoc diagnostic only: the fitted regressor need not preserve
                # the timing recommendation used to construct E's source rows.
                fast = outcome.duration_s > 0 and cmd.travel < TARGET.min_travel(cmd.pick, cmd.place)
                paired.append(
                    dict(
                        seed=seed,
                        arm=meta["arm"],
                        budget=meta["budget"],
                        scene=scene.id,
                        condition=f"{scene.mass_kg:g}kg_mu{scene.friction:g}",
                        command=asdict(cmd) if cmd else None,
                        below_recommended=fast,
                        **asdict(outcome),
                    )
                )
            trials.extend(paired)
            curve.append(dict(**meta, **summarize(paired)))
    _lines(out / f"{split}_scenes.jsonl", manifest)
    _lines(out / f"{split}_trials.jsonl", trials)
    _lines(out / f"{split}_curves.jsonl", curve)
    return curve


def export_curves(path, validation, test):
    keys = (
        "seed",
        "arm",
        "budget",
        "target_minutes",
        "successes",
        "n",
        "rate",
        "violations",
        "passes",
        "worst_rate",
        "executed",
        "mean_execution_s",
        "below_recommended",
    )
    with path.open("x", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["split", *keys, "wilson_low", "wilson_high", "failures"])
        for split, curve in (("validation", validation), ("test", test)):
            for r in curve:
                failures = ";".join(f"{k}:{v}" for k, v in sorted(r["failures"].items()))
                writer.writerow([split, *(r[k] for k in keys), *r["wilson95"], failures])


def select(curve):
    """Return only validation-selected budgets; never search test rates."""
    selected = []
    for seed in SEEDS:
        for arm in ARMS:
            rows = [r for r in curve if r["seed"] == seed and r["arm"] == arm]
            if tuple(r["budget"] for r in rows) != BUDGETS:
                raise ValueError("incomplete or unordered validation curve")
            first = next((r for r in rows if r["passes"]), None)
            selected.append(
                {
                    "seed": seed,
                    "arm": arm,
                    "budget": first["budget"] if first else None,
                    "validation_rate": first["rate"] if first else None,
                    "max_minutes": rows[-1]["target_minutes"],
                }
            )
    return selected


def confirm(selection, test):
    chosen = selection["budget"]
    if chosen is None:
        return dict(**selection, status="VALIDATION_NOT_REACHED", minutes=None, test_rate=None)
    (row,) = (
        r
        for r in test
        if r["seed"] == selection["seed"] and r["arm"] == selection["arm"] and r["budget"] == chosen
    )
    return dict(
        **selection,
        status="CONFIRMED" if row["passes"] else "TEST_NOT_CONFIRMED",
        minutes=row["target_minutes"] if row["passes"] else None,
        test_rate=row["rate"],
        test_wilson95=row["wilson95"],
        test_violations=row["violations"],
        test_worst_rate=row["worst_rate"],
    )


def savings(brown, baseline):
    if brown["minutes"] is None or baseline["minutes"] is None:
        return {"percent": None, "reason": "UNCONFIRMED_TIME"}
    if baseline["minutes"] == 0:
        return {"percent": None, "reason": "ZERO_BASELINE_TIME"}
    value = 100 * (1 - brown["minutes"] / baseline["minutes"])
    delta = brown["test_rate"] - baseline["test_rate"]
    return {
        "percent": round(value, 6),
        "success_delta": delta,
        "passes": round(value, 9) >= MIN_SAVINGS and round(delta, 12) >= -MAX_DEGRADATION,
    }


def report(selected, test):
    reports = []
    for seed in SEEDS:
        arms = {s["arm"]: confirm(s, test) for s in selected if s["seed"] == seed}
        comparisons = {a: savings(arms["E"], arms[a]) for a in ("A", "B")}
        reports.append({"seed": seed, "arms": arms, "savings_vs": comparisons})
    effects = [v for r in reports for v in r["savings_vs"].values()]
    if any(v["percent"] is None for v in effects):
        return "INCONCLUSIVE", reports
    return ("SUPPORTED_IN_SIMULATION" if all(v["passes"] for v in effects) else "NOT_SUPPORTED"), reports


def run(out: Path):
    """Save one replayable run. A partial run never has a completed summary."""
    out.mkdir(parents=True, exist_ok=False)
    start = perf_counter()
    pilot = preflight()
    summary = {
        "schema": "brown.transfer.v0.6",
        "scope": "SIMULATION_ONLY",
        "physical_reuse": "BLOCKED",
        "task": "pick_place_cylinder",
        "source": asdict(SOURCE),
        "target": asdict(TARGET),
        "seeds": SEEDS,
        "budgets": BUDGETS,
        "splits": SPLITS,
        "preflight": pilot,
        "criteria": {
            "min_rate": THRESHOLD,
            "max_violations": 0,
            "min_savings_percent": MIN_SAVINGS,
            "max_rate_loss": MAX_DEGRADATION,
        },
    }
    if not all(r["success"] for r in pilot):
        summary.update(status="STOPPED_PREFLIGHT")
        _write(out / "summary.json", summary)
        return summary
    models, demos, counts = {}, [], []
    fitting_s = 0
    for seed in SEEDS:
        records, rows, seconds = collect(seed)
        demos.extend(records)
        before = perf_counter()
        models[seed] = list(train(seed, rows, seconds))
        fitting_s += perf_counter() - before
        baseline_times = {r.id: r.command.travel for r in rows["B"]}
        counts.append(
            {
                "seed": seed,
                "source_minutes": round(sum(seconds["source"]) / 60, 9),
                "source_count": len(rows["B"]),
                "source_used_E": len(rows["E"]),
                "retimed_E": sum(r.command.travel > baseline_times[r.id] for r in rows["E"]),
                "exclusions_E": dict(
                    Counter(
                        r["transfer"]["reason"]
                        for r in records
                        if r["split"] == "source" and not r["transfer"]["command"]
                    )
                ),
                "demo_failures": dict(
                    Counter(
                        r["split"] + ":" + r["outcome"]["reason"]
                        for r in records
                        if not r["outcome"]["success"]
                    )
                ),
            }
        )
    _lines(out / "demonstrations.jsonl", demos)
    prepared = perf_counter()
    validation = evaluate(models, "validation", out)
    selected = select(validation)
    _write(out / "selection.json", selected)
    frozen = perf_counter()
    test = evaluate(models, "test", out)
    verdict, results = report(selected, test)
    export_curves(out / "curves.csv", validation, test)
    summary.update(status=verdict, demonstrations=counts, results=results)
    finished = perf_counter()
    _write(
        out / "runtime.json",
        {
            "python": platform.python_version(),
            "os": platform.system(),
            "mujoco": mujoco.__version__,
            "sklearn": sklearn.__version__,
            "numpy": np.__version__,
            "elapsed_s": finished - start,
            "fit_s": fitting_s,
            "preflight_collection_io_s": prepared - start - fitting_s,
            "validation_s": frozen - prepared,
            "test_s": finished - frozen,
        },
    )
    _write(out / "summary.json", summary)
    return summary
