"""The eight-item task: item draw, pace window, label handling and information limits."""

import json
import unittest
from collections import Counter
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np

from transfer_v06 import cargo as c
from transfer_v06 import items as t
from transfer_v06 import workcell as w
from transfer_v06.arms import SEVEN, SIX, shortest_travel
from transfer_v06.evidence import Observation

OK = c.Outcome(True, "success", 5.0)


def planned(count=24, seed=790, arm=SEVEN, obstacle=w.POST, rushed=0):
    """Demonstrations without physics."""
    with patch.object(c, "execute", return_value=OK):
        return t.demonstrations(seed, arm, t.TARGET, count, obstacle=obstacle, rushed=rushed)


class Draw(unittest.TestCase):
    def test_items_span_the_range_and_appear_evenly(self):
        edges = np.geomspace(*t.FRICTION, t.ITEMS + 1)
        for seed in range(790, 796):
            values = t.frictions(seed)
            self.assertEqual(values, t.frictions(seed))
            for low, value, high in zip(edges, sorted(values), edges[1:], strict=False):
                self.assertTrue(low <= value <= high)
            pool = t.tasks(seed, t.TEST, 40)
            self.assertEqual(Counter(x.item for x in pool), {i: 5 for i in range(t.ITEMS)})
            self.assertEqual({x.item for x in pool[:8]}, set(range(t.ITEMS)))
        self.assertEqual(len({t.SOURCE, t.TEST, t.TARGET}), 3)

    def test_no_single_pace_fits_every_item(self):
        # Time scales with 1/sqrt(friction): the window is narrower than the range of items.
        self.assertGreater((t.FRICTION[1] / t.FRICTION[0]) ** 0.5, t.SLOW)
        self.assertLess(1 / c.PACE[0] ** 0.5, t.SLOW)  # every careful operator is fast enough

    def test_rushed_count_is_exact(self):
        slips = t.frictions(790)
        rows = planned(32, arm=SIX, obstacle=None, rushed=t.RUSHED)
        fast = [c.unit_acceleration(r.motion) / r.motion.travel**2 > 0.9 * slips[r.task.item] * c.G for r in rows]
        self.assertLessEqual(sum(fast), t.RUSHED)
        self.assertGreaterEqual(sum(fast), t.RUSHED - 3)  # the arm limit can hold a rushed operator back


class Scoring(unittest.TestCase):
    def test_slow_carry_fails_without_a_violation(self):
        task = t.tasks(790, t.TEST, 1)[0]
        slips = [0.05] * t.ITEMS
        motion = w.demonstrate(SEVEN, task.scene.observation, w.POST)
        limit = t.fastest(SEVEN, motion, 0.05)
        self.assertGreaterEqual(limit, shortest_travel(SEVEN, motion))
        with patch.object(c, "execute", return_value=OK):
            good = t.execute(SEVEN, task, replace(motion, travel=1.39 * limit), slips, w.POST)
            slow = t.execute(SEVEN, task, replace(motion, travel=1.41 * limit), slips, w.POST)
        self.assertTrue(good.success)
        self.assertEqual((slow.success, slow.reason, slow.violations), (False, "too_slow", ()))
        slid = c.Outcome(False, "disc_shift", 5.0)
        with patch.object(c, "execute", return_value=slid):
            self.assertEqual(t.execute(SEVEN, task, replace(motion, travel=8.0), slips, w.POST), slid)

    def test_arrival_check_cannot_see_the_disc(self):
        for reason in ("disc_shift", "disc_drop", "arm_disc"):
            self.assertTrue(t.arrived(c.Outcome(False, reason, 5.0)))
        for reason in ("miss", "drop", "no_bilateral_lift", "arm_post"):
            self.assertFalse(t.arrived(c.Outcome(False, reason, 5.0)))

    def test_physics_separates_the_items(self):
        slips = t.frictions(790)
        slick, grippy = int(np.argmin(slips)), int(np.argmax(slips))
        task = t.tasks(790, t.TEST, 1)[0]
        for arm, post in ((SIX, None), (SEVEN, w.POST)):
            for item, other in ((slick, "too_slow"), (grippy, "disc")):
                with self.subTest(arm=arm.name, item=item):
                    own = replace(task, item=item)
                    motion = c.demonstrate(arm, task.scene.observation, slips[item], 0.7, post)
                    self.assertTrue(t.execute(arm, own, motion, slips, post).success)
                    swapped = replace(task, item=grippy if item == slick else slick)
                    self.assertIn(other, t.execute(arm, swapped, motion, slips, post).reason)


class Learner(unittest.TestCase):
    def test_learns_a_pace_per_item_and_keeps_the_observed_points(self):
        rows = planned()
        model = t.fit(rows)
        slips = t.frictions(790)
        for task in t.tasks(790, t.TEST, 16):
            motion = t.propose(model, task)
            np.testing.assert_allclose(motion.pick, task.scene.observation.start, atol=1e-6)
            np.testing.assert_allclose(motion.place, task.scene.observation.goal, atol=1e-6)
            load = c.unit_acceleration(motion) / motion.travel**2 / (slips[task.item] * c.G)
            self.assertTrue(0.4 < load < 1.1, load)
        self.assertIsNone(t.propose(t.fit([]), task))

    def test_outcomes_and_scene_truth_do_not_change_a_proposal(self):
        rows = planned()
        task = t.tasks(790, t.TEST, 1)[0]
        before = t.propose(t.fit(rows), task)
        wrong = [replace(r, outcome=c.Outcome(False, "drop", 1.0, ("drop",)),
                         task=replace(r.task, scene=replace(r.task.scene, true_start=(9, 9), mass_kg=9, friction=9)))
                 for r in rows]
        hidden = replace(task, scene=replace(task.scene, true_start=(9, 9), mass_kg=9, friction=9))
        self.assertEqual(t.propose(t.fit(wrong), hidden), before)
        moved = replace(task, scene=replace(task.scene, observation=Observation((0.5, 0.2), (0.5, -0.2))))
        self.assertNotEqual(t.propose(t.fit(rows), moved), before)


class Published(unittest.TestCase):
    def test_probe_table_follows_from_its_cells(self):
        path = Path(__file__).resolve().parents[1] / "docs/v0.7/workcell/items.json"
        report = json.loads(path.read_bytes())
        self.assertFalse(report["brown_method_run"])
        self.assertTrue(all(report["gates"].values()))
        for i, seed in enumerate(report["seeds"]):
            self.assertNotIn(seed["seed"], range(701, 711))
            np.testing.assert_allclose(seed["frictions"], t.frictions(seed["seed"]), atol=1e-5)
            for cell in seed["cells"]:
                self.assertEqual(cell["n"], sum(cell["reasons"].values()))
                self.assertEqual(cell["successes"], sum(cell["successes_by_item"]))
                good = cell["successes"] >= 0.9 * cell["n"] and cell["violation_scenes"] == 0
                self.assertEqual(cell["passes"], good)
            for method, needs in report["needs"].items():
                passed = [x["demos"] for x in seed["cells"] if x["method"] == method and x["passes"]]
                self.assertEqual(needs[i], min(passed, default=None))
                if passed:
                    spent = sum(seed["log"]["target_s"][: needs[i]])
                    self.assertAlmostEqual(report["seconds"][method][i], spent, 2)


if __name__ == "__main__":
    unittest.main()
