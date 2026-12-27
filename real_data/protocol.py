"""Shared NAD evaluation rules. No policy execution or savings inference."""
import json
from pathlib import Path


def check_inventory(rows):
    inventory = json.loads(Path(__file__).with_name("source_manifest.json").read_bytes())
    expected = {r["id"]: r for r in inventory
                if r["robot"] in ("omx", "so101") and r["kind"] == "payload"}
    seen = set()
    for r in rows:
        name = r["episode"]
        pin = expected.get(name)
        if name in seen or not pin or (
            r["robot"], r["task"], r["mass"], r["split"], r["sha256"]
        ) != (pin["robot"], pin["task"], pin["mass_g"], pin["split"], pin["sha256"]):
            raise ValueError(f"duplicate or mismatched pilot record: {name}")
        seen.add(name)
    return seen == set(expected)


def fold(rows, robot, mass, legacy=False):
    # Only the historical reproduction pools original splits.
    test = [r for r in rows if r["robot"] == robot and r["mass"] == mass
            and (legacy or r["split"] == "test")]
    train = [r for r in rows if r["mass"] != mass and (legacy or r["split"] == "train")]
    if {r["sha256"] for r in train} & {r["sha256"] for r in test}:
        raise ValueError("train/test source overlap")
    source = [r for r in train if r["robot"] != robot]
    pool = {task: [r for r in train if r["robot"] == robot and r["task"] == task]
            for task in ("lift_hold", "pick_place")}
    return test, source, pool


def assessment(primary, complete, legacy, passed, records):
    limit = 1 - max(primary["A"], primary["B"]) if primary else None
    status = "INCOMPLETE"
    if complete:
        status = ("SUPPORTED" if passed else "NOT_SUPPORTED") if legacy else "DESCRIPTIVE_ONLY"
    return dict(status=status, split_policy="legacy_mass_only" if legacy else "original_split_and_mass",
                target="offline_task_recognition", policy_success=None, demonstration_savings=None,
                distinct_test_episodes=len({i for rec in records for i in rec["test_ids"]}),
                historical_margin=0.05, maximum_improvement=limit,
                historical_margin_feasible=None if limit is None else limit >= 0.05 - 1e-12)
