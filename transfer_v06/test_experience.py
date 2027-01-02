"""M3: hand-written logs for every verdict, the shared route search and the published study."""

import json
import unittest
from dataclasses import fields, replace
from pathlib import Path

import numpy as np

from transfer_v06 import cargo as c
from transfer_v06 import experience as x
from transfer_v06 import experience_study as s
from transfer_v06 import planner
from transfer_v06 import workcell as w
from transfer_v06.arms import SEVEN, SIX, Motion, smooth
from transfer_v06.simulator import HALF_HEIGHT

LINE = Motion((0.5, -0.18), (0.5, 0.18), ((0.5, -0.06), (0.5, 0.06)), 0.085, 2.4)
TARGET = x.Target(SEVEN, w.POST)
OPEN = x.Target(SEVEN, None)


def written(slide=0.0, fall=0.0, motion=LINE, goal=(0.5, 0.18), at=2.5, hz=50):
    """A log built from formulas: 0.7 s rest, 0.5 s lift, carry, 0.5 s lower, 0.8 s rest."""
    end = 1.2 + motion.travel
    time = np.arange(0, end + 1.3, 1 / hz)
    along = smooth(np.clip((time - 1.2) / motion.travel, 0, 1))[0]
    xy = np.add(motion.pick, along[:, None] * np.subtract(motion.place, motion.pick))
    up = smooth(np.clip((time - 0.7) / 0.5, 0, 1))[0] - smooth(np.clip((time - end) / 0.5, 0, 1))[0]
    part = np.column_stack([xy, HALF_HEIGHT + motion.lift * up])
    tool = part + (0, 0, 0.003)
    disc = part + (0, 0, c.SEAT)
    disc[time >= at] += (slide, 0, -fall)
    held = ((time >= 0.66) & (time <= end + 0.52)).tolist()

    def points(a):
        return tuple(map(tuple, (np.round(a / x.RESOLUTION) * x.RESOLUTION).tolist()))

    return x.Record("made", SIX.name, 0, goal, motion, tuple(time.tolist()), points(tool), points(part), points(disc),
                    tuple(held), tuple(held))


def decide(log, target=OPEN, **more):
    return x.decide(log, x.observe(log), target, **more)


class Observing(unittest.TestCase):
    def test_stages_effects_and_acceleration(self):
        for hz in (25, 50, 100):
            log = written(hz=hz)
            seen = x.observe(log)
            self.assertEqual(seen.problems, ())
            rows = [seen.stages[n] for n in x.STAGES]
            self.assertEqual((rows[0][0], rows[-1][1]), (0, len(log.time) - 1))
            for a, b in zip(rows, rows[1:], strict=False):
                self.assertIn(b[0] - a[1], (0, 1))
            np.testing.assert_allclose(seen.delta, (0, 0.36), atol=0.001)
            self.assertAlmostEqual(seen.rise, 0.085, 3)
            self.assertLess(seen.cargo_shift, x.SHIFT_ERROR)
            true = 10 / 3**0.5 * 0.36 / 2.4**2
            # Reported only; decisions do not use this noisy estimate.
            self.assertLess(abs(seen.peak_acceleration / true - 1), 0.15 if hz == 25 else 0.1)

    def test_types_cannot_hold_an_outcome(self):
        for kind in (x.Record, x.Transition, x.Decision, x.Target):
            names = {f.name for f in fields(kind)}
            self.assertTrue(names.isdisjoint({"outcome", "success", "slip", "friction", "violations"}), names)

    def test_missing_is_not_false_or_zero(self):
        log = written()
        n = len(log.time)
        seen = x.observe(s.blank(log, "left", [n - 3]))
        self.assertIsNone(seen.stages["after"])
        self.assertIsNone(seen.goal_error)
        seen = x.observe(s.blank(log, "disc", [5]))
        self.assertEqual((seen.cargo_shift, seen.cargo_fell), (None, None))


class Deciding(unittest.TestCase):
    def test_five_verdicts(self):
        cases = {
            "REUSABLE": decide(written()),
            "ADAPTABLE": decide(written(), TARGET),
            "PARTIAL": decide(written(slide=0.010)),
            "INSUFFICIENT_EVIDENCE": decide(written(), replace(OPEN, diameter=None)),
            "INCOMPATIBLE": decide(written(), replace(OPEN, load=0.31)),
        }
        for name, result in cases.items():
            self.assertEqual(result.verdict, name, result)
            self.assertEqual(result.teaches, name in ("REUSABLE", "ADAPTABLE"))
            self.assertEqual(result.motion is not None, result.teaches)
            self.assertEqual(result.scope, "SIMULATION_ONLY")

    def test_contradiction_outranks_missing_evidence_and_change(self):
        target = replace(TARGET, diameter=0.07, load=None)
        self.assertEqual(decide(written(slide=0.010), target).reasons, ("gripper_opening",))
        target = replace(TARGET, load=None)
        self.assertEqual(decide(written(slide=0.010), target).reasons, ("unknown_object_spec",))

    def test_cargo_shift_is_judged_with_its_measurement_error(self):
        for slide, reason in ((0.003, "inside_every_checked_limit"), (0.0045, "cargo_move_within_measurement_error"),
                              (0.0055, "cargo_move_within_measurement_error"), (0.007, "cargo_moved")):
            with self.subTest(slide=slide):
                self.assertEqual(decide(written(slide=slide)).reasons, (reason,))
        result = decide(written(fall=0.008))
        self.assertEqual(result.reasons, ("cargo_moved",))
        self.assertEqual((result.kept, result.excluded), (("before", "lift"), ("carry", "lower", "after")))

    def test_missed_goal_and_broken_stages(self):
        self.assertEqual(decide(written(goal=(0.5, 0.195))).reasons, ("goal_missed",))
        log = written()
        cut = s.keep(log, [i for i, t in enumerate(log.time) if t < 3.0])
        result = decide(cut)
        self.assertEqual(result.verdict, "PARTIAL")
        self.assertEqual(result.reasons, ("lowering_unobserved", "release_unobserved"))

    def test_sixty_milliseconds_is_the_boundary(self):
        log = written()
        for dropped, verdict in ((2, "REUSABLE"), (3, "PARTIAL")):
            rows = [i for i in range(len(log.time)) if not 110 <= i < 110 + dropped]
            self.assertEqual(decide(s.keep(log, rows)).verdict, verdict)

    def test_every_damaged_record_gets_its_verdict(self):
        log = written()
        other = written(motion=replace(LINE, pick=(0.47, -0.2), travel=3.4))
        names = set()
        for name, bad, view, target, limit, expected in s.damaged(log, x.observe(log), other):
            with self.subTest(name=name):
                result = x.decide(bad, view, target, **({"limit": limit} if limit else {}))
                self.assertEqual(result.verdict, expected, result)
                names.add(name)
        self.assertEqual(len(names), 17)

    def test_command_is_checked_against_positions_at_every_rate(self):
        slow = replace(LINE, travel=5.0)  # where differentiated positions misled the first version
        for hz in (25, 50, 100):
            for motion in (LINE, slow):
                log = written(motion=motion, hz=hz)
                self.assertEqual(decide(log).verdict, "REUSABLE")
                for travel in (0.9 * motion.travel, 1.1 * motion.travel, 9.0):
                    wrong = replace(log, command=replace(motion, travel=travel))
                    self.assertEqual(decide(wrong).reasons, ("command_contradicts_observation",))
                shifted = replace(motion, place=(0.5, 0.19))
                self.assertEqual(decide(replace(log, command=shifted)).reasons, ("command_contradicts_observation",))

    def test_adapted_motion_keeps_the_demonstrated_acceleration(self):
        log = written()
        result = decide(log, TARGET)
        self.assertEqual(result.changed, ("carry_route", "carry_time"))
        self.assertEqual((result.motion.pick, result.motion.place), (LINE.pick, LINE.place))
        pace = c.unit_acceleration(result.motion) / result.motion.travel**2
        self.assertLessEqual(pace, c.unit_acceleration(LINE) / LINE.travel**2 + 1e-9)
        self.assertEqual(log, written())  # the source record is never edited


class Planning(unittest.TestCase):
    def test_straight_without_a_post_and_around_it_otherwise(self):
        found = planner.search(SEVEN, LINE.pick, LINE.place, 0.085)
        self.assertEqual((found.candidate, found.reason), (0, "found"))
        found = planner.search(SEVEN, LINE.pick, LINE.place, 0.085, w.POST)
        self.assertGreater(found.candidate, 0)
        self.assertEqual(dict(found.refused)[0], "hits_post")
        self.assertGreater(s.clearance(found.motion), planner.MARGIN)
        self.assertEqual(found, planner.search(SEVEN, LINE.pick, LINE.place, 0.085, w.POST))

    def test_budget_and_impossible_goals_are_told_apart(self):
        short = planner.search(SEVEN, LINE.pick, LINE.place, 0.085, w.POST, limit=1)
        self.assertEqual((short.motion, short.reason), (None, "PLANNER_TIMEOUT"))
        far = planner.search(SEVEN, LINE.pick, (1.3, 0.2), 0.085, w.POST)
        self.assertEqual((far.motion, far.reason), (None, "no_path"))


class Study(unittest.TestCase):
    def test_simple_rule_reads_the_disc_only(self):
        self.assertTrue(s.simple_rule(written()))
        self.assertTrue(s.simple_rule(written(slide=0.0045)))
        self.assertFalse(s.simple_rule(written(slide=0.0055)))
        self.assertFalse(s.simple_rule(s.blank(written(), "disc", range(len(written().time)))))

    def test_label_joins_a_bounce_but_not_a_real_release(self):
        pads = np.zeros((1000, 11))
        pads[100:400, 9:] = pads[404:600, 9:] = 1
        np.testing.assert_allclose(s.held_interval(pads), (0.2, 1.198))
        pads[400:450, 9:] = 0
        np.testing.assert_allclose(s.held_interval(pads), (0.2, 0.798))
        self.assertIsNone(s.held_interval(np.zeros((50, 11))))

    def test_published_summary_follows_from_its_rows(self):
        folder = Path(__file__).resolve().parents[1] / "docs/v0.7/experience"
        if not folder.exists():
            self.skipTest("not published yet")
        rows = {n: [json.loads(line) for line in (folder / f"{n}.jsonl").read_text(encoding="utf-8").splitlines()]
                for n in ("graded", "decisions", "transitions")}
        summary = json.loads((folder / "summary.json").read_bytes())
        self.assertEqual(tuple(summary["seeds"]), s.SEEDS)
        self.assertEqual(len(rows["graded"]), len(s.SEEDS) * (32 + s.EMPTY))
        for graded, decision, seen in zip(rows["graded"], rows["decisions"], rows["transitions"], strict=True):
            self.assertEqual(graded["record"], decision["record"])
            self.assertEqual((seen["record"], seen["sha256"]), (decision["record"], decision["sha256"]))
            self.assertEqual(graded["rates"]["50"]["teaches"], decision["motion"] is not None)
        for hz, row in summary["rates"].items():
            good = [r["rates"][hz]["teaches"] for r in rows["graded"] if r["scorer"] == "success"]
            bad = [r["rates"][hz]["teaches"] for r in rows["graded"] if r["scorer"] != "success"]
            self.assertEqual((sum(good), len(good), sum(bad), len(bad)),
                             (row["kept"], row["scorer_passed"], row["wrongly_kept"], row["scorer_failed"]))


if __name__ == "__main__":
    unittest.main()
