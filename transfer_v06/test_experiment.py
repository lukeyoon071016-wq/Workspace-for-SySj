import json
import tempfile
import unittest
from dataclasses import fields
from pathlib import Path
from unittest.mock import patch

from transfer_v06 import experiment as exp
from transfer_v06.evidence import Episode, Observation
from transfer_v06.policy import Example


def curve_row(seed, arm, budget, passes):
    return {
        "seed": seed,
        "arm": arm,
        "budget": budget,
        "passes": passes,
        "rate": 1.0 if passes else 0.5,
        "target_minutes": budget * 0.05,
        "violations": 0,
        "wilson95": [0.2, 1],
        "worst_rate": 0.5,
    }


class Protocol(unittest.TestCase):
    def test_split_identity_and_conditions(self):
        pools = {s: [scene for seed in exp.SEEDS for scene in exp.scenes(seed, s)] for s in exp.SPLITS}
        all_scenes = [s for pool in pools.values() for s in pool]
        self.assertEqual(len(all_scenes), len({s.id for s in all_scenes}))
        self.assertEqual(len(all_scenes), len({s.observation for s in all_scenes}))
        self.assertEqual(list(exp.scenes(61, "target")), pools["target"][:20])
        self.assertEqual(len(pools["test"]), 72)
        conditions = {k: {(s.mass_kg, s.friction) for s in pool} for k, pool in pools.items()}
        for split in ("validation", "test"):
            self.assertTrue(conditions[split].isdisjoint(conditions["source"] | conditions["target"]))
        self.assertTrue(conditions["test"].isdisjoint(conditions["validation"]))

    def test_learner_boundary(self):
        self.assertEqual({f.name for f in fields(Observation)}, {"start", "goal"})
        self.assertEqual({f.name for f in fields(Example)}, {"id", "observation", "command"})
        self.assertEqual(
            {f.name for f in fields(Episode)}, {"id", "mapping", "samples", "observation", "command"}
        )
        self.assertIsNone(exp.fit([]))

    def test_same_prefix_same_minutes_and_no_test_input(self):
        demos, rows, seconds = exp.collect(61)
        self.assertEqual(len(demos), 32)
        self.assertGreater(len(rows["E"]), 0)
        self.assertEqual(len(rows["B"]), 12)
        self.assertTrue({r.id for r in rows["E"]} <= {r.id for r in rows["B"]})
        for meta, model in exp.train(61, rows, seconds):
            n = meta["budget"]
            self.assertEqual(meta["target_ids"], [f"61-target-{i:02}" for i in range(n)])
            self.assertAlmostEqual(meta["target_minutes"], sum(seconds["target"][:n]) / 60)
            self.assertTrue(all("-source-" in s for s in meta["source_ids"]))
            if meta["arm"] == "A":
                self.assertFalse(meta["source_ids"])
                self.assertEqual(model is None, n == 0)
        with self.assertRaises(ValueError):
            list(exp.train(61, rows, {"target": []}))

    def test_freeze_first_budget_no_test_reselection(self):
        validation = [curve_row(s, a, b, b >= 3) for s in exp.SEEDS for a in exp.ARMS for b in exp.BUDGETS]
        chosen = exp.select(validation)
        self.assertEqual([c["budget"] for c in chosen], [3] * 9)
        test = [curve_row(61, "A", b, b != 3) for b in exp.BUDGETS]
        result = exp.confirm(chosen[0], test)
        self.assertEqual((result["status"], result["minutes"]), ("TEST_NOT_CONFIRMED", None))
        self.assertEqual(result["max_minutes"], 1.0)
        with self.assertRaises(ValueError):
            exp.select(validation[:-1])
        for row in validation:
            row["passes"] = False
        self.assertEqual(exp.confirm(exp.select(validation)[0], test)["status"], "VALIDATION_NOT_REACHED")

    def test_zero_unknown_negative_and_exact_boundaries(self):
        def duration(minutes, rate=0.9):
            return {"minutes": minutes, "test_rate": rate}

        self.assertEqual(exp.savings(duration(0), duration(0))["reason"], "ZERO_BASELINE_TIME")
        for a, b in ((None, 1), (0, None)):
            self.assertEqual(
                exp.savings(duration(a), duration(b)), {"percent": None, "reason": "UNCONFIRMED_TIME"}
            )
        self.assertEqual(exp.savings(duration(3), duration(2))["percent"], -50)
        self.assertEqual(exp.savings(duration(0), duration(2))["percent"], 100)
        self.assertTrue(exp.savings(duration(0.8, 0.85), duration(1))["passes"])
        self.assertFalse(exp.savings(duration(0.7, 0.84), duration(1))["passes"])

    def test_all_seeds_and_both_baselines_required(self):
        rows = [
            curve_row(s, a, b, b >= (3 if a == "E" else 5))
            for s in exp.SEEDS
            for a in exp.ARMS
            for b in exp.BUDGETS
        ]
        chosen = exp.select(rows)
        self.assertEqual(exp.report(chosen, rows)[0], "SUPPORTED_IN_SIMULATION")
        last = next(r for r in rows if (r["seed"], r["arm"], r["budget"]) == (63, "B", 5))
        last["target_minutes"] = 0.1
        self.assertEqual(exp.report(chosen, rows)[0], "NOT_SUPPORTED")
        last["passes"] = False
        self.assertEqual(exp.report(chosen, rows)[0], "INCONCLUSIVE")

    def test_safety_veto_worst_condition_and_duplicate_detection(self):
        trials = [
            {
                "scene": i,
                "condition": i % 2,
                "success": i != 0,
                "collision": False,
                "dropped": False,
                "reason": "miss",
                "duration_s": 1.5,
                "below_recommended": False,
            }
            for i in range(5)
        ]
        summary = exp.summarize(trials)
        self.assertTrue(summary["passes"])
        self.assertEqual(summary["worst_rate"], 2 / 3)
        self.assertEqual(summary["failures"], {"miss": 1})
        self.assertEqual(exp.wilson(24, 24), [0.862024, 1])
        trials[0]["collision"] = True
        self.assertFalse(exp.summarize(trials)["passes"])
        with self.assertRaises(ValueError):
            exp.summarize(trials + trials)

    def test_preflight_stops_and_existing_output_is_untouched(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "결과"
            with (
                patch.object(exp, "preflight", return_value=[{"success": False}]),
                patch.object(exp, "collect") as collect,
            ):
                result = exp.run(output)
                self.assertEqual(result["status"], "STOPPED_PREFLIGHT")
                collect.assert_not_called()
            with self.assertRaises(FileExistsError):
                exp.run(output)
            self.assertEqual(
                json.loads((output / "summary.json").read_bytes())["status"], "STOPPED_PREFLIGHT"
            )
            self.assertFalse((output / "selection.json").exists())
