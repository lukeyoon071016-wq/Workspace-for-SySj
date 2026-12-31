"""Run the entire fixed protocol. Optional external data are never downloaded."""

import csv
import json
import os
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from transfer_v06 import experiment as exp

REFERENCE = Path(__file__).with_name("reference")


def records(path):
    return [json.loads(row) for row in path.read_text(encoding="utf-8").splitlines()]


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
            reference = json.loads((REFERENCE / "summary.json").read_bytes())
            self.assertEqual(result["status"], reference["status"])
            self.assertEqual(result["results"], reference["results"])
            self.assertEqual(result["demonstrations"], reference["demonstrations"])
            self.assertEqual(result["physical_reuse"], "BLOCKED")
            self.assertEqual(len(records(out / "demonstrations.jsonl")), 96)
            with (out / "curves.csv").open(encoding="utf-8") as f:
                actual = list(csv.DictReader(f))
            with (REFERENCE / "curves.csv").open(encoding="utf-8") as f:
                self.assertEqual(actual, list(csv.DictReader(f)))
            self.assertEqual(len(actual), 108)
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
