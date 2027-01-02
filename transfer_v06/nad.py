"""Read-only observation audit. Real records never enter the simulation."""

import json
from collections import Counter
from pathlib import Path

from product_v05.core import (
    artifact_digest,
    checked_npz,
    normalize_pair,
    safe_path,
    validate,
)
from product_v05.qualification import registry, verify_nad


def missing_evidence(meta):
    """Only explicit evidence qualifies. A motor angle never measures a held part."""
    missing = []
    if meta["truth"]["object_state"] == "unknown":
        missing.append("object_trajectory")
    if meta["truth"]["contact_truth"] == "unknown":
        missing.append("bilateral_contact")
    if meta["source_label"] is None:
        missing.append("independent_outcome")
    if not any(c["frame"] == "calibrated_table" for c in meta["channels"].values()):
        missing.append("table_frame")
    return missing


def _record(spec, normalized, raw):
    name = spec["id"]
    header = json.loads(safe_path(normalized, name + ".json").read_bytes())
    arrays = checked_npz(safe_path(normalized, name + ".npz").read_bytes())
    meta, data = normalize_pair(header, arrays, source_root=raw)
    quality = validate(meta, data)
    evidence = verify_nad(meta, data, raw, artifact_digest(meta, data))
    if not evidence or evidence["source_id"] != name or evidence["source_sha256"] != spec["sha256"]:
        raise ValueError(f"{name}: expected pinned source replay")
    missing = missing_evidence(meta)
    if not missing:
        raise ValueError(f"{name}: observation contract changed; review required")
    return {
        "id": name,
        "sha256": spec["sha256"],
        "robot": spec["robot"],
        "split": evidence["source_split"],
        "rows": evidence["rows"],
        "duration_s": quality["duration_s"],
        "missing": missing,
        "qualification": evidence["qualification"],
        "transfer": "NEEDS_EVIDENCE",
    }


def audit_nad(normalized: Path, raw: Path, out: Path):
    pinned, digest = registry()
    specs = [
        s
        for s in pinned.values()
        if s["robot"] in ("omx", "so101") and s["task"] == "pick_place" and s["kind"] == "payload"
    ]
    if len(specs) != 60 or len({r["id"] for r in specs}) != len(specs):
        raise ValueError("expected 60 distinct pinned pick-place records")
    records = [_record(s, normalized, raw) for s in sorted(specs, key=lambda s: s["id"])]
    counts = {}
    for robot in ("omx", "so101"):
        subset = [r for r in records if r["robot"] == robot]
        counts[robot] = {
            "records": len(subset),
            "splits": dict(Counter(r["split"] for r in subset)),
            "rows": sum(r["rows"] for r in subset),
            "recorded_minutes": round(sum(r["duration_s"] for r in subset) / 60, 6),
        }
    report = {
        "schema": "brown.nad.transfer_audit.v0.6",
        "status": "NEEDS_EVIDENCE",
        "registry_sha256": digest,
        "physical_reuse": "BLOCKED",
        "eligible_episodes": 0,
        "verified_records": len(records),
        "robots": counts,
        "missing": dict(Counter(reason for r in records for reason in r["missing"])),
        "policy_success": None,
        "demonstration_savings": None,
        "records": records,
    }
    with out.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, indent=2, allow_nan=False)
        f.write("\n")
    return report
