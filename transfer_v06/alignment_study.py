"""Run the frozen M1 alignment study: translate every recording first, then score."""

import csv
import hashlib
import json
import platform
from pathlib import Path
from time import perf_counter

import numpy as np
import scipy

from .alignment import align, normalize
from .alignment_cases import FORMATS, GROUPS, LIMITS, make_case, score

PILOT_SEED = 7
# 7101 was opened with the first translator and ended BLOCKED: see docs/v0.7/ALIGNMENT.md.
OPENED_SEEDS = (7101,)
STUDY_SEED = 7102
COUNT = 100
SAMPLE_INTERVAL_MS = 20.0
METHODS = {"B": normalize, "C": align}
MEASURES = ("position_mm", "object_mm", "rotation_deg", "pulse_ms", "sample_clock_ms", "transition_ms",
            "force_fraction", "bound_position_mm", "bound_rotation_deg", "bound_clock_ms")


def build(seed, count):
    """Shuffled cases with opaque IDs. Inputs pass through JSON, so they hold plain data only."""
    cases = [
        make_case(seed, group, fmt, normal, i)
        for group in GROUPS for fmt in FORMATS for normal in (True, False) for i in range(count)
    ]
    order = np.random.default_rng([seed, 99]).permutation(len(cases))
    inputs, answers = [], []
    for number, at in enumerate(order):
        recording, evidence, answer = cases[at]
        recording["id"] = f"case-{number:04}"
        inputs.append(json.dumps([recording, evidence], allow_nan=False))
        answers.append(answer)
    return inputs, answers


def _stats(values):
    if not values:
        return None
    return dict(mean=float(np.mean(values)), p95=float(np.percentile(values, 95)), max=float(np.max(values)))


def summarize(rows, count):
    """One method, one test group and one format. Every refused normal case is a failure."""
    normal = [r for r in rows if r["expected"] == "usable"]
    refuse = [r for r in rows if r["expected"] == "refuse"]
    used = [r for r in normal if r["accepted"]]
    stats = {k: _stats([r[k] for r in used if r[k] is not None]) for k in MEASURES}

    def within(key, limit):
        return len(used) > 0 and all(r[key] is not None and r[key] <= limit for r in used)

    def total(key, group=rows):
        return sum(r[key] or 0 for r in group)

    checks = {
        "complete": len(normal) == len(refuse) == count,
        "normal_all_usable": len(used) == count,
        "position": within("position_mm", 1000 * LIMITS["position_m"]) and within("object_mm", 1000 * LIMITS["position_m"]),
        "rotation": within("rotation_deg", LIMITS["rotation_deg"]),
        "clock": within("pulse_ms", 1000 * LIMITS["clock_s"]) and within("sample_clock_ms", 1000 * LIMITS["clock_s"]),
        "contact": total("contact_mismatches") == 0 and within("transition_ms", SAMPLE_INTERVAL_MS),
        "force": within("force_fraction", LIMITS["force_fraction"]),
        "error_bounds": within("bound_position_mm", 1000 * LIMITS["position_m"])
        and within("bound_rotation_deg", LIMITS["rotation_deg"])
        and within("bound_clock_ms", 1000 * LIMITS["clock_s"]) and total("bound_violations") == 0,
        "no_wrong_acceptance": not any(r["accepted"] for r in refuse),
        "no_candidate_across_break": not any(r["candidate_crosses_break"] for r in rows),
        "channels": total("channels_wrongly_passed") == total("channels_wrongly_refused") == 0,
        "no_unsourced_rows": total("unsourced_rows") == 0,
    }
    return dict(
        normal=len(normal), normal_usable=len(used), refuse=len(refuse),
        wrongly_accepted=sum(r["accepted"] for r in refuse),
        wrongly_accepted_kinds=sorted({r["kind"] for r in refuse if r["accepted"]}),
        candidates_normal=sum(r["candidate"] for r in normal),
        candidates_across_break=sum(r["candidate_crosses_break"] for r in rows),
        channels_wrongly_passed=total("channels_wrongly_passed"),
        channels_wrongly_refused=total("channels_wrongly_refused"),
        contact_mismatches=total("contact_mismatches"), bound_violations=total("bound_violations"),
        unsourced_rows=total("unsourced_rows"), errors=stats, checks=checks,
    )


def evaluate(seed, count):
    inputs, answers = build(seed, count)
    results, seconds = {}, {}
    for method, function in METHODS.items():
        results[method], seconds[method] = [], []
        for text in inputs:
            recording, evidence = json.loads(text)
            start = perf_counter()
            result = function(recording, evidence)
            seconds[method].append(perf_counter() - start)
            results[method].append(result)
    # No answer is read before this line.
    rows = [
        dict(id=f"case-{i:04}", method=method) | score(result, answer)
        for method in METHODS for i, (result, answer) in enumerate(zip(results[method], answers, strict=True))
    ]
    cells = []
    for group in GROUPS:
        for fmt in FORMATS:
            part = {
                m: summarize([r for r in rows if (r["group"], r["format"], r["method"]) == (group, fmt, m)], count)
                for m in METHODS
            }
            passed = all(part["C"]["checks"].values())
            cells.append(dict(group=group, format=fmt, status="PASSED" if passed else "BLOCKED", **part))
    digest = hashlib.sha256("\n".join(inputs).encode()).hexdigest()
    return rows, cells, seconds, digest


def run(out: Path, seed=STUDY_SEED, count=COUNT):
    least = max(len(kinds) for g in GROUPS.values() for kinds in g.values())
    if count < least or count % least:
        raise ValueError(f"count must be a positive multiple of {least}")
    out.mkdir(parents=True, exist_ok=False)
    start = perf_counter()
    rows, cells, seconds, digest = evaluate(seed, count)
    frozen = seed == STUDY_SEED and count == COUNT
    passed = all(c["status"] == "PASSED" for c in cells)
    summary = dict(
        schema="brown.alignment.v0.7-m1", scope="SYNTHETIC_ONLY", physical_reuse="BLOCKED",
        seed=seed, count=count, role="study" if frozen else "pilot",
        status="PASSED" if passed else "BLOCKED", limits=LIMITS | {"gap_ms": 60, "transition_ms": SAMPLE_INTERVAL_MS},
        inputs_sha256=digest, cells=cells,
    )
    with (out / "alignment.csv").open("x", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows({k: f"{v:.6g}" if isinstance(v, float) else v for k, v in r.items()} for r in rows)
    runtime = dict(
        python=platform.python_version(), os=platform.system(), numpy=np.__version__, scipy=scipy.__version__,
        elapsed_s=perf_counter() - start,
        per_recording_ms={m: _stats([1000 * s for s in v]) for m, v in seconds.items()},
        difference_C_minus_B_mean_ms=1000 * float(np.mean(seconds["C"]) - np.mean(seconds["B"])),
    )
    for name, value in (("runtime.json", runtime), ("summary.json", summary)):
        with (out / name).open("x", encoding="utf-8", newline="\n") as f:
            json.dump(value, f, indent=2, allow_nan=False)
            f.write("\n")
    return summary
