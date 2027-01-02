"""Run the entire fixed protocol. Optional external data are never downloaded."""

import csv
import io
import json
import os
import tempfile
import unittest
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from transfer_v06 import experiment as exp

REFERENCE = Path(__file__).with_name("reference")


# The way a failed grasp ends (drop, miss, no lift) is contact-chaotic and can differ between
# CPUs and operating systems. Only these curve columns may differ; they are reported, not hidden.
FAILURE_DETAIL = ("violations", "failures")


def records(path):
    return [json.loads(row) for row in path.read_text(encoding="utf-8").splitlines()]


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def outcomes(out):
    """Scene-ordered success bits for every split/seed/arm/budget."""
    bits = {}
    for split in ("validation", "test"):
        order = {s["id"]: i for i, s in enumerate(records(out / f"{split}_scenes.jsonl"))}
        groups = {}
        for t in records(out / f"{split}_trials.jsonl"):
            groups.setdefault((t["seed"], t["arm"], t["budget"]), {})[order[t["scene"]]] = t["success"]
        for key, row in groups.items():
            bits["/".join(map(str, (split, *key)))] = "".join(str(int(row[i])) for i in sorted(row))
    return bits


def check_reproduction(case, out, reference):
    """Every scene's success, every selection and the verdict must match exactly."""
    actual, expected = (json.loads((p / "summary.json").read_bytes()) for p in (out, reference))
    for key in ("status", "results", "demonstrations", "criteria", "splits", "seeds", "budgets"):
        case.assertEqual(actual[key], expected[key], key)
    case.assertEqual(
        [(p["scene"], p["device"], p["reason"]) for p in actual["preflight"]],
        [(p["scene"], p["device"], p["reason"]) for p in expected["preflight"]],
    )
    case.assertEqual(outcomes(out), json.loads((reference / "outcomes.json").read_bytes()))
    rows, wanted = read_csv(out / "curves.csv"), read_csv(reference / "curves.csv")
    case.assertEqual(
        [{k: v for k, v in r.items() if k not in FAILURE_DETAIL} for r in rows],
        [{k: v for k, v in r.items() if k not in FAILURE_DETAIL} for r in wanted],
    )
    if (reference / "test_pairs.csv").exists():
        case.assertEqual(read_csv(out / "test_pairs.csv"), read_csv(reference / "test_pairs.csv"))
    for a, b in zip(rows, wanted, strict=True):
        if a["failures"] != b["failures"]:
            print("failure detail differs:", *(a[k] for k in ("split", "seed", "arm", "budget")),
                  "|", a["failures"], "| reference", b["failures"], flush=True)


class Reproduction(unittest.TestCase):
    def test_full_run_against_reference(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "trial"
            # Verify that the disk selection precedes first access to test scenes.
            generate = exp.scenes

            def guard(seed, split, protocol):
                if split == "test":
                    self.assertEqual(len(json.loads((out / "selection.json").read_bytes())), 9)
                return generate(seed, split, protocol)

            with patch.object(exp, "scenes", guard):
                result = exp.run(out)
            check_reproduction(self, out, REFERENCE)
            self.assertEqual(result["physical_reuse"], "BLOCKED")
            self.assertEqual(len(records(out / "demonstrations.jsonl")), 96)
            self.assertEqual(len(read_csv(out / "curves.csv")), 108)
            for split, n in (("validation", 36), ("test", 72)):
                scenes = records(out / f"{split}_scenes.jsonl")
                trials = records(out / f"{split}_trials.jsonl")
                self.assertEqual(len(scenes), n)
                self.assertEqual(Counter(t["scene"] for t in trials), {s["id"]: 18 for s in scenes})
                for r in records(out / f"{split}_curves.jsonl"):
                    paired = [t for t in trials if all(t[k] == r[k] for k in ("seed", "arm", "budget"))]
                    self.assertEqual(sum(t["success"] for t in paired), r["successes"])
                    self.assertEqual(r["n"], n // 3)
                    self.assertEqual(
                        r["passes"],
                        r["successes"] / r["n"] >= 0.8
                        and not any(t["dropped"] or t["collision"] for t in paired),
                    )
            self.check_sensitivity(out)

    def check_sensitivity(self, out):
        """A changed failure type passes; one scene flipped with equal totals does not."""
        curves = (out / "curves.csv").read_text(encoding="utf-8")
        self.assertIn("no_bilateral_lift:", curves)
        (out / "curves.csv").write_text(curves.replace("no_bilateral_lift:", "drop:"), encoding="utf-8")
        with redirect_stdout(io.StringIO()) as log:  # Deliberate edits, not real differences.
            check_reproduction(self, out, REFERENCE)
        self.assertIn("failure detail differs", log.getvalue())
        path = out / "test_trials.jsonl"
        trials = records(path)
        group = [t for t in trials if (t["seed"], t["arm"], t["budget"]) == (61, "A", 5)]
        for success in (True, False):
            next(t for t in group if t["success"] is success)["success"] = not success
        path.write_text("".join(json.dumps(t) + "\n" for t in trials), encoding="utf-8")
        with self.assertRaises(AssertionError):
            check_reproduction(self, out, REFERENCE)


@unittest.skipUnless(
    os.environ.get("BROWN_RAW") and os.environ.get("BROWN_NORMALIZED"),
    "set BROWN_RAW and BROWN_NORMALIZED to test actual NAD replay",
)
class RealNAD(unittest.TestCase):
    def test_all_records_preserve_unknowns_and_splits(self):
        from transfer_v06.nad import audit_nad

        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "audit.json"
            actual = audit_nad(Path(os.environ["BROWN_NORMALIZED"]), Path(os.environ["BROWN_RAW"]), out)
            self.assertEqual(actual, json.loads((REFERENCE / "nad_audit.json").read_bytes()))
            self.assertEqual(actual["verified_records"], 60)
            self.assertEqual(actual["eligible_episodes"], 0)
            self.assertEqual(actual["physical_reuse"], "BLOCKED")
            self.assertIsNone(actual["policy_success"])
            self.assertIsNone(actual["demonstration_savings"])
            self.assertTrue(all(n == 60 for n in actual["missing"].values()))
            for robot in actual["robots"].values():
                self.assertEqual(robot["splits"], {"train": 24, "validation": 3, "test": 3})

    def test_missing_or_corrupt_normalized_evidence_writes_no_report(self):
        from transfer_v06.nad import audit_nad

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            out = path / "audit.json"
            raw = Path(os.environ["BROWN_RAW"])
            with self.assertRaises(FileNotFoundError):
                audit_nad(path, raw, out)
            first = "omx_pick_place_200_test_001"
            src = Path(os.environ["BROWN_NORMALIZED"])
            meta = json.loads((src / (first + ".json")).read_bytes())
            meta["channels"]["arm_joint_position"]["unit"] = "rda"
            (path / (first + ".json")).write_text(json.dumps(meta), encoding="utf-8")
            (path / (first + ".npz")).write_bytes((src / (first + ".npz")).read_bytes())
            with self.assertRaisesRegex(ValueError, "replay channel semantics"):
                audit_nad(path, raw, out)
            self.assertFalse(out.exists())
