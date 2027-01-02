"""The M4 study: who may read what, the freeze, and the contract's verdict rules."""

import importlib.util
import json
import tempfile
import unittest
from collections import Counter
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np

from transfer_v06 import cargo as c
from transfer_v06 import experience as x
from transfer_v06 import items as t
from transfer_v06 import transfer_study as s
from transfer_v06 import workcell as w
from transfer_v06.arms import SEVEN, SIX, Motion, Refusal
from transfer_v06.experiment import SPLITS
from transfer_v06.planner import Found

OK = c.Outcome(True, "success", 5.0)
SEEDS = range(10)


def study(seconds=10.0, **budgets):
    """Synthetic cells: a method passes validation and test from its budget on."""
    budgets = {"A": 16, "PR": 16, "PA": 16, "PT": 0, "PH": 0, "ES": 0, "EP": 0} | budgets
    cells = []
    for seed in SEEDS:
        for method, need in budgets.items():
            need = need[seed] if isinstance(need, list) else need
            for n in t.BUDGETS:
                good = need is not None and n >= need
                cells.append({"seed": seed, "method": method, "budget": n, "n": 104, "successes": 104 if good else 60,
                              "violation_scenes": 0})
    return cells, {seed: [seconds] * 32 for seed in SEEDS}


def judged(cells, target_s, test=None):
    needs = s.confirm(s.select(cells), test or cells, target_s)
    return needs, s.verdict(needs, test or cells, list(SEEDS))


class Sources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(c, "execute", return_value=OK):
            cls.demos = t.demonstrations(790, SIX, t.SOURCE, s.SOURCES, rushed=t.RUSHED)
        cls.logs, cls.decisions = [], []
        for i, d in enumerate(cls.demos):
            goal = d.task.scene.observation.goal
            points = ((*goal, 0.1), (*goal, 0.025))
            disc = tuple((p[0] + (0.02 if i % 4 == 0 and k else 0), p[1], p[2] + c.SEAT) for k, p in enumerate(points))
            cls.logs.append(x.Record(d.task.scene.id, SIX.name, d.task.item, goal, d.motion, (0.0, 0.02), points, points,
                                     disc, (False, False), (False, False)))
            cls.decisions.append(x.Decision(d.task.scene.id, "", SEVEN.name, "PARTIAL" if i % 5 == 0 else "ADAPTABLE",
                                            (), motion=replace(d.motion, travel=3.0)))
        cls.rows = [s.blind(d) for d in cls.demos]

    def test_cut_share_follows_the_measured_logs_and_ignores_pace(self):
        for seed in range(790, 796):
            short = s.cuts(seed)
            self.assertEqual(short, s.cuts(seed))
            kinds = Counter((a is not None, b is not None) for a, b in short.values())
            self.assertEqual(kinds, {(True, True): 4, (True, False): 2, (False, True): 6})
        self.assertAlmostEqual(6 / 32, 25 / 128, delta=1 / 32)
        self.assertAlmostEqual(10 / 32, 40 / 128, delta=1 / 32)

    def test_cut_touches_observations_only(self):
        d = self.demos[0]
        time = tuple(round(i * 0.02, 6) for i in range(400))
        many = {k: (self.logs[0].__getattribute__(k)[0],) * 400 for k in ("tool", "part", "disc", "left", "right")}
        log = replace(self.logs[0], time=time, **many)
        short = s.cut(log, 0.2, None)
        self.assertEqual((short.command, short.goal, short.item), (d.motion, log.goal, log.item))
        self.assertAlmostEqual(short.time[0], 0.2)
        self.assertEqual(short.time[-1], time[-1])
        ended = s.cut(log, None, 0.3)
        self.assertEqual(ended.time[0], 0)
        self.assertLess(ended.time[-1], time[-1])

    def test_only_the_curated_method_receives_marks(self):
        marks = [True] * s.SOURCES
        for method in s.METHODS:
            with self.assertRaises(ValueError):
                s.lessons(method, self.logs, self.rows, self.decisions, None if method == "PH" else marks)
        self.assertEqual(s.lessons("PH", self.logs, self.rows, self.decisions, [False] * s.SOURCES), [])

    def test_outcomes_and_scene_truth_never_reach_a_lesson(self):
        for lie in (c.Outcome(False, "drop", 1.0, ("drop",)), OK):
            rows = [s.blind(replace(d, outcome=lie)) for d in self.demos]
            for method in s.METHODS:
                marks = [True] * s.SOURCES if method == "PH" else None
                for got, want in zip(s.lessons(method, self.logs, rows, self.decisions, marks),
                                     s.lessons(method, self.logs, self.rows, self.decisions, marks), strict=True):
                    self.assertEqual((got.record, got.row.motion, got.row.post), (want.record, want.row.motion, want.row.post))
                    self.assertIsNone(got.row.outcome)
                    self.assertTrue(np.isnan([*got.row.task.scene.true_start, got.row.task.scene.mass_kg,
                                              got.row.task.scene.friction]).all())

    def test_each_method_takes_its_own_records(self):
        def ids(method):
            return [k.record for k in s.lessons(method, self.logs, self.rows, self.decisions)]
        names = [log.id for log in self.logs]
        self.assertEqual(ids("A"), [])
        self.assertEqual(ids("PR"), names)
        self.assertEqual(ids("PA"), names)
        self.assertEqual(ids("PT"), [n for i, n in enumerate(names) if i % 4])
        self.assertEqual(ids("ES"), [n for i, n in enumerate(names) if i % 5])
        self.assertEqual(ids("ES"), ids("EP"))
        plain, rebuilt = (s.lessons(m, self.logs, self.rows, self.decisions)[0].row for m in ("ES", "EP"))
        self.assertEqual((plain.post, rebuilt.post, rebuilt.motion.travel), (False, True, 3.0))
        away = replace(self.logs[0], goal=(0.0, 0.0))
        self.assertFalse(s.arrived(away))


class SharedRoute(unittest.TestCase):
    def test_demonstrator_and_every_method_get_the_planner_route(self):
        def planned(arm, pick, place, lift, obstacle):
            return Found(Motion(pick, place, ((0.4, 0.06), (0.4, -0.06)), lift, 1.0), "found", 1, ())

        s.route.cache_clear()
        self.addCleanup(s.route.cache_clear)
        with patch.object(s.planner, "search", side_effect=planned) as search, patch.object(c, "execute", return_value=OK):
            rows = t.demonstrations(790, SEVEN, t.TARGET, 8, obstacle=w.POST, draft=s.route)
            self.assertEqual({r.motion.via for r in rows}, {((0.4, 0.06), (0.4, -0.06))})
            task = rows[0].task
            motion = t.propose(t.fit([s.blind(r) for r in rows]), task, draft=s.route)
            self.assertEqual(motion.pick, task.scene.observation.start)  # exact, so the cached route is reused
            self.assertEqual(motion.via, rows[0].motion.via)
            self.assertEqual(search.call_count, 8)
        s.route.cache_clear()
        with patch.object(s.planner, "search", return_value=Found(None, "no_path", None, ())), self.assertRaises(Refusal):
            s.route(SEVEN, task.scene.observation, w.POST)

    def test_refused_scene_stays_in_the_denominator(self):
        with patch.object(s, "SCENES", 8):
            bench = s.Bench(790, t.TEST, w.OBJECTS)
        with patch.object(t, "propose", side_effect=Refusal("no_path")):
            ids = bench.cell(None)
        self.assertEqual(len(ids), 8)
        self.assertEqual({(r["success"], r["reason"]) for r in bench.runs}, {(False, "no_path")})


class Order(unittest.TestCase):
    def test_failed_pilot_stops_before_any_study_seed(self):
        failed = {"seed": 790, "passed": False}
        with tempfile.TemporaryDirectory() as folder, patch.object(s, "pilot", return_value=failed), patch.object(
                s, "ProcessPoolExecutor", side_effect=AssertionError("study started")):
            result = s.run(Path(folder) / "out", dev=True)
        self.assertEqual(result["status"], "BLOCKED")

    def test_test_scenes_are_opened_after_the_selection_is_written(self):
        class Stop(Exception):
            pass

        class Serial:
            def __init__(self, *_): pass
            def __enter__(self): return self
            def __exit__(self, *_): return False
            map = staticmethod(map)

        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "out"

            def prepare(job):
                self.assertFalse((out / "selection.json").exists())
                cells = [r | {"reasons": {}, "runs": []} for r in study()[0] if r["seed"] == 0]
                return {"cells": [r | {"seed": job[0]} for r in cells], "training": [], "taught": {}, "target": []}

            def examine(job):
                self.assertTrue((out / "selection.json").exists())
                raise Stop

            with patch.multiple(s, pilot=lambda _: {"passed": True}, ProcessPoolExecutor=Serial, prepare=prepare,
                                examine=examine), self.assertRaises(Stop):
                s.run(out, dev=True)

    def test_main_seeds_and_test_cylinders_are_kept_out_of_development(self):
        self.assertTrue(set(s.DEV_SEEDS).isdisjoint(s.SEEDS))
        self.assertNotIn(s.DEV_PILOT, (*s.SEEDS, s.PILOT))
        self.assertEqual(len({t.SOURCE, t.TEST, t.TARGET, s.VALIDATION}), 4)
        self.assertTrue(set(w.OBJECTS).isdisjoint(SPLITS["test"][2]))
        self.assertLessEqual(max(m for m, _ in SPLITS["test"][2]) + c.DISC_MASS, s.JOB.load + 1e-12)


class Verdict(unittest.TestCase):
    def test_smallest_passing_budget_is_selected(self):
        cells, _ = study(EP=4, PR=None)
        chosen = s.select(reversed(cells))
        self.assertEqual((chosen[0, "EP"], chosen[0, "A"], chosen[0, "PR"]), (4, 16, None))
        edge = {"successes": 94, "n": 104, "violation_scenes": 0}
        self.assertTrue(s.passes(edge))
        self.assertFalse(s.passes(edge | {"successes": 93}))
        self.assertFalse(s.passes(edge | {"successes": 104, "violation_scenes": 1}))

    def test_clear_win_supports_both(self):
        _, result = judged(*study(PT=None))
        self.assertEqual(result["hypothesis_1"]["verdict"], "SUPPORTED_IN_SIMULATION")
        self.assertEqual(result["hypothesis_1"]["saving_vs_A"], 1.0)
        self.assertEqual(result["hypothesis_2"]["verdict"], "SUPPORTED_IN_SIMULATION")
        self.assertTrue(result["brown_specific_claim"])

    def test_no_brown_claim_when_the_simple_rule_does_as_well(self):
        _, result = judged(*study())
        self.assertTrue(result["hypothesis_2"]["passed"] and result["one_threshold_rule"]["passed"])
        self.assertFalse(result["brown_specific_claim"])

    def test_one_unconfirmed_seed_rejects_both(self):
        cells, seconds = study()
        test = [r | {"violation_scenes": 1} if (r["seed"], r["method"]) == (3, "EP") else r for r in cells]
        needs, result = judged(cells, seconds, test)
        self.assertEqual((needs[3, "EP"]["status"], needs[3, "EP"]["seconds"]), ("NOT_CONFIRMED", None))
        self.assertEqual({result[k]["verdict"] for k in ("hypothesis_1", "hypothesis_2")}, {"NOT_SUPPORTED"})
        self.assertNotIn("saving_vs_PR", result["hypothesis_2"])

    def test_every_seed_must_save_against_a(self):
        _, result = judged(*study(EP=[16] + [0] * 9))
        self.assertEqual(result["hypothesis_1"]["verdict"], "NOT_SUPPORTED")
        self.assertEqual(result["hypothesis_1"]["per_seed"][0]["saving_vs_A"], 0)

    def test_negative_saving_is_reported(self):
        _, result = judged(*study(EP=32))
        self.assertEqual(result["hypothesis_1"]["per_seed"][0]["saving_vs_A"], -1)

    def test_unreached_baseline_counts_as_a_lower_bound(self):
        needs, result = judged(*study(A=None))
        self.assertEqual((needs[0, "A"]["seconds"], needs[0, "A"]["lower_bound_s"]), (None, 320))
        self.assertEqual(result["hypothesis_1"]["per_seed"][0]["baseline"], "LOWER_BOUND")
        self.assertEqual(result["hypothesis_1"]["verdict"], "SUPPORTED_IN_SIMULATION")

    def test_zero_baselines(self):
        _, result = judged(*study(A=0))
        self.assertEqual(result["hypothesis_1"]["verdict"], "INCONCLUSIVE")
        _, result = judged(*study(PR=0))
        self.assertIsNone(result["hypothesis_2"]["saving_vs_PR"])
        self.assertEqual(result["hypothesis_2"]["verdict"], "NOT_SUPPORTED")

    def test_distance_to_the_curated_method(self):
        # 10% of A's 1600 s is 160 s: sixteen extra demonstrations pass, thirty-two do not.
        self.assertTrue(judged(*study(EP=[8, 8] + [0] * 8))[1]["hypothesis_2"]["passed"])
        self.assertFalse(judged(*study(EP=[8] * 4 + [0] * 6))[1]["hypothesis_2"]["passed"])

    def test_lower_success_than_the_curated_method_fails(self):
        cells, seconds = study()
        for r in cells:
            if r["method"] == "EP" and r["seed"] == 5:
                r["successes"] = 98  # 5.8 points below 104
        _, result = judged(cells, seconds)
        self.assertEqual(result["hypothesis_2"]["seeds_worse_than_PH"], [5])
        self.assertEqual((result["hypothesis_1"]["verdict"], result["hypothesis_2"]["verdict"]), ("NOT_SUPPORTED",) * 2)



class Published(unittest.TestCase):
    """The main study, recomputed from its scene ledger by code that does not import the study."""

    folder = Path(__file__).resolve().parents[1] / "docs/v0.7/transfer"

    def test_verdict_follows_from_the_ledger(self):
        spec = importlib.util.spec_from_file_location("recompute", self.folder / "recompute.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        result = module.recompute(self.folder / "main-701-710")
        self.assertEqual(tuple(result["seeds"]), s.SEEDS)
        self.assertEqual((result["hypothesis_1"], result["hypothesis_2"], result["one_threshold_rule"]), (False,) * 3)

    def test_failure_is_published_as_a_failure(self):
        summary = json.loads((self.folder / "main-701-710/summary.json").read_text(encoding="utf-8"))
        self.assertEqual((summary["purpose"], summary["status"]), ("MAIN_STUDY", "COMPLETED"))
        self.assertFalse(summary["ep_confirmed_on_every_seed"] or summary["brown_specific_claim"])
        self.assertEqual(summary["cost_verdict"], "UNMEASURED_COST")
        lost = [n for n in summary["needs"] if n["method"] == "EP" and n["status"] != "CONFIRMED"]
        self.assertEqual([(n["seed"], n["test_successes"], n["seconds"]) for n in lost], [(701, 92, None)])


if __name__ == "__main__":
    unittest.main()
