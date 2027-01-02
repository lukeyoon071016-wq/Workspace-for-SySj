"""Read a v0.7 transfer study: trace a source log to its decision and rows, and compare scenes.

Opening a report recomputes its verdict from the scene ledger and every log hash. A report
that disagrees with itself is refused. Nothing here sends a command to a robot.
"""
import csv
import gzip
import importlib.util
import json
import sys
import zlib
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT/"docs/v0.7/transfer/main-701-710"
SCHEMA = "brown.transfer.v0.7-m4"
LEDGERS = ("source", "logs", "transitions", "decisions", "training", "validation_cells", "test_cells", "scenes", "runs")
FILES = ("summary.json", "manifest.json", "pilot.json", "selection.json", "runtime.json",
         "curves.csv", "test_pairs.csv", "costs.csv")
METHODS = ("A", "PR", "PA", "PT", "PH", "ES", "EP")
# What this study covers. L3-L5 stay visible as not run.
LEVELS = ({"level": "L0", "what": "v0.6 회귀", "status": "REPRODUCED"},
          {"level": "L1 · L2", "what": "6축과 7축의 공통 작업 · 기둥 우회", "status": "CHECKED"},
          {"level": "L2-I", "what": "품목 8개 주 시험", "status": "COMPLETED"},
          {"level": "L3", "what": "물체 크기·질량·마찰 변경", "status": "NOT_RUN"},
          {"level": "L4", "what": "그리퍼 변경", "status": "NOT_RUN"},
          {"level": "L5", "what": "L2–L4의 미사용 조합", "status": "NOT_RUN"})
MEMBER_CAP = 32*1024*1024
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def ledger_path(folder, name):
    plain = folder/f"{name}.jsonl"
    return plain if plain.is_file() else folder/f"{name}.jsonl.gz"


def rows(folder, name):
    path = ledger_path(folder, name)
    with (gzip.open if path.suffix == ".gz" else open)(path, "rb") as f:
        raw = f.read(MEMBER_CAP+1)
    if len(raw) > MEMBER_CAP:
        raise ValueError("report member too large: "+name)
    return [json.loads(line) for line in raw.decode("utf-8").splitlines()]


def table(folder, name):
    with (folder/name).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _recompute(folder):
    path = ROOT/"docs/v0.7/transfer/recompute.py"
    spec = importlib.util.spec_from_file_location("brown_m4_recompute", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.recompute(folder)


def record(row):
    """A stored log as the typed record it was made from; its digest must match."""
    from transfer_v06.arms import Motion
    from transfer_v06.experience import Record

    def points(name):
        return tuple(None if p is None else tuple(p) for p in row[name])
    c = row["command"]
    log = Record(row["id"], row["device"], row["item"], tuple(row["goal"]),
                 Motion(tuple(c["pick"]), tuple(c["place"]), tuple(map(tuple, c["via"])), c["lift"], c["travel"]),
                 tuple(row["time"]), points("tool"), points("part"), points("disc"), tuple(row["left"]), tuple(row["right"]))
    if log.digest() != row["sha256"]:
        raise ValueError("source log does not match its hash: "+row["id"])
    return log


def same(a, b):
    """Equal, except that floats may differ by rounding.

    The linear algebra library picks its kernel by CPU. That moves the peak acceleration by
    about 3e-14, so an exact comparison would refuse a good report on another computer.
    """
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(same, a, b))
    if isinstance(a, float) and isinstance(b, float):
        return abs(a-b) <= 1e-9
    return type(a) is type(b) and a == b


def fingerprint(folder):
    paths = [folder/n for n in FILES]+[ledger_path(folder, n) for n in LEDGERS]
    return tuple((p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in paths)


@lru_cache(maxsize=2)
def _load(folder, _):
    summary = json.loads((folder/"summary.json").read_bytes())
    if (summary.get("schema") != SCHEMA or summary.get("scope") != "SIMULATION_ONLY"
            or summary.get("physical_reuse") != "BLOCKED"):
        raise ValueError("invalid simulation report")
    if summary.get("status") != "COMPLETED":
        raise ValueError("incomplete experiment")
    _recompute(folder)
    data = {n: rows(folder, n) for n in LEDGERS if n != "runs"}
    lineage = [{(r["seed"], r["record"] if "record" in r else r["id"]): r["sha256"] for r in data[n]}
               for n in ("logs", "transitions", "decisions")]
    listed = {(s["seed"], q["record"]) for s in data["source"] for q in s["source"]}
    if not lineage[0] == lineage[1] == lineage[2] or set(lineage[0]) != listed:
        raise ValueError("source logs, transitions and decisions do not belong together")
    for row in data["logs"]:
        record(row)
    return {
        "summary": summary, "runtime": json.loads((folder/"runtime.json").read_bytes()),
        "manifest": json.loads((folder/"manifest.json").read_bytes()),
        "curves": table(folder, "curves.csv"), "costs": table(folder, "costs.csv"), "source": data["source"],
        **{n: {r["record"] if "record" in r else r["id"]: r for r in data[n]} for n in ("logs", "transitions", "decisions")},
        "training": data["training"], "scenes": {r["id"]: r for r in data["scenes"] if r["split"] == "test"},
        "cells": {(r["seed"], r["method"], r["budget"]): r["runs"] for r in data["test_cells"]},
        "runs": {(r["seed"], r["run"]): (r["scene"], r["success"], r["reason"], r["violations"], r["travel_s"])
                 for r in rows(folder, "runs") if r["split"] == "test"},
    }


def load(folder):
    try:
        return _load(folder, fingerprint(folder))
    except (KeyError, IndexError, TypeError, AttributeError, EOFError, OSError, zlib.error) as exc:
        raise ValueError("unreadable study report: "+type(exc).__name__) from exc


def report(folder):
    data = load(folder)
    return {
        "kind": "study", "summary": data["summary"], "runtime": data["runtime"], "curves": data["curves"],
        "costs": data["costs"], "rules": data["manifest"]["rules"], "budgets": data["manifest"]["budgets"],
        "versions": data["manifest"]["versions"],
        "source": [{"seed": s["seed"], "logs": [q | {"verdict": data["decisions"][q["record"]]["verdict"]}
                                                for q in s["source"]]} for s in data["source"]],
        "examples": list(data["logs"]), "alignment": alignment_index(),
        "levels": LEVELS,
    }


def example(folder, key):
    """One source log, what was observed in it, what was decided, and which rows it became."""
    from dataclasses import asdict

    from transfer_v06.arms import Motion, route
    from transfer_v06.experience import SHIFT_ERROR, observe
    from transfer_v06.workcell import POST

    data = load(folder)
    if key not in data["logs"]:
        raise ValueError("unknown example")
    row, seen, decision = (data[n][key] for n in ("logs", "transitions", "decisions"))
    again = json.loads(json.dumps(asdict(observe(record(row)))))
    if not same(again, {k: v for k, v in seen.items() if k != "seed"}):
        raise ValueError("stored transition no longer follows from the log")
    lessons = [r for r in data["training"] if r["record"] == key and r["method"] != "target"]
    rebuilt = [r for r in lessons if r["method"] == "EP"]
    motion = decision["motion"]
    if rebuilt and any(rebuilt[0][k] != motion[k] for k in motion):
        raise ValueError("training row differs from the decision")

    def line(m):
        command = Motion(tuple(m["pick"]), tuple(m["place"]), tuple(map(tuple, m["via"])), m["lift"], m["travel"])
        return [[round(float(v), 5) for v in p] for p in route(command, 49)]
    logged = next(q for s in data["source"] for q in s["source"] if q["record"] == key)
    return {
        "kind": "study", "id": key, "seed": row["seed"], "item": row["item"], "device": row["device"],
        "sha256": row["sha256"], "command": row["command"], "goal": row["goal"],
        "samples": {k: row[k] for k in ("time", "tool", "part", "disc", "left", "right")},
        "transition": seen, "decision": decision, "proposal": line(motion) if motion else None,
        "commanded": line(row["command"]), "post": {"center": POST.center, "half": POST.half},
        "shift_error_m": SHIFT_ERROR, "log": logged,
        "lessons": [{"method": r["method"], "travel": r["travel"], "post": r["post"]} for r in lessons],
        "scope": "SIMULATION_ONLY", "physical_reuse": "BLOCKED",
    }


def scenes(folder, seed, budget, baseline):
    """The same test scenes for Brown and one other method. Refusals and failures stay in."""
    data = load(folder)
    pair = [data["cells"].get((seed, m, budget)) for m in ("EP", baseline)]
    if baseline == "EP" or None in pair:
        raise ValueError("unknown comparison")
    out, count = [], {"both": 0, "only_EP": 0, "only_baseline": 0, "neither": 0}
    for a, b in zip(*pair, strict=True):
        ep, other = data["runs"][seed, a], data["runs"][seed, b]
        kind = {(True, True): "both", (True, False): "only_EP", (False, True): "only_baseline",
                (False, False): "neither"}[ep[1], other[1]]
        count[kind] += 1
        if kind != "both":
            scene = data["scenes"][ep[0]]
            out.append({"scene": ep[0], "item": scene["item"], "kind": kind,
                        "EP": {"reason": ep[2], "violations": ep[3], "travel_s": ep[4]},
                        "baseline": {"reason": other[2], "violations": other[3], "travel_s": other[4]}})
    return {"seed": seed, "budget": budget, "baseline": baseline, "count": count, "scenes": out}


ALIGNMENT = ROOT/"docs/v0.7/alignment/7102/summary.json"


def alignment_index():
    summary = json.loads(ALIGNMENT.read_bytes())
    return {
        "status": summary["status"], "seed": summary["seed"], "limits": summary["limits"],
        "cells": [{"group": c["group"], "format": c["format"], "status": c["status"],
                   **{m: {k: c[m][k] for k in ("normal", "normal_usable", "refuse", "wrongly_accepted")} for m in "BC"}}
                  for c in summary["cells"]],
    }


def alignment(group, fmt, normal, index):
    """Replay one synthetic M1 recording: native values, converted values, calibration, bounds."""
    from math import degrees

    import numpy as np

    from transfer_v06.alignment import align
    from transfer_v06.alignment_cases import FORMATS, GROUPS, make_case

    if group not in GROUPS or fmt not in FORMATS or not 0 <= index < 100:
        raise ValueError("unknown alignment case")
    summary = json.loads(ALIGNMENT.read_bytes())
    recording, evidence, answer = make_case(summary["seed"], group, fmt, normal, index)
    recording["id"] = f"{group}-{fmt}-{'usable' if normal else 'refuse'}-{index:02}"
    recording, evidence = json.loads(json.dumps([recording, evidence], allow_nan=False))
    out = align(recording, evidence)

    def plain(v):
        return [None if not np.isfinite(p).all() else [round(float(x), 6) for x in p] for p in v]
    aligned = len(out["rows"]) > 0
    bounds = out["bounds"]
    return {
        "id": recording["id"], "scope": "SYNTHETIC_ONLY", "case": answer["kind"], "expected": "usable" if normal else "refuse",
        "status": out["status"], "accepted": out["accepted"], "reasons": out["reasons"], "breaks": out["breaks"],
        "units": recording["units"], "frame": recording["frame"], "clock": recording["clock"],
        "native": {"time": recording["time"], "marker": recording["marker_xyz"], "object": recording["object_xyz"]},
        "table": {"time": [round(float(v), 6) for v in out["time"]], "tool": plain(out["tool_xyz"]),
                  "object": plain(out["object_xyz"])} if aligned else None,
        "calibration": [
            {"what": "frame", "evidence": evidence["frame"]["evidence"], "valid": [evidence["frame"]["valid_from"], evidence["frame"]["valid_to"]]},
            {"what": "mount", "evidence": evidence["mount"]["evidence"], "valid": [evidence["mount"]["valid_from"], evidence["mount"]["valid_to"]]},
            {"what": "clock", "evidence": evidence["clock"]["evidence"], "valid": [evidence["clock"]["valid_from"], evidence["clock"]["valid_to"]]}],
        "bounds": {"position_mm": 1000*bounds["position_m"], "rotation_deg": degrees(bounds["rotation_rad"]),
                   "clock_ms": 1000*bounds["clock_s"]} if bounds else None,
        "limits": summary["limits"],
        "channels": [{"meaning": k, **v} for k, v in out["channels"].items()],
    }
