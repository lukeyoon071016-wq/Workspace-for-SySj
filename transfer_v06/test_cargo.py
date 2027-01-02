"""The loose-disc task: its scorer by hand, and the sliding limit against the textbook value."""

import unittest
from dataclasses import fields, replace
from math import dist

import numpy as np

from transfer_v06 import cargo as c
from transfer_v06 import workcell as w
from transfer_v06.arms import SEVEN, SIX, Motion, plan, shortest_travel
from transfer_v06.evidence import Observation
from transfer_v06.simulator import HALF_HEIGHT, Scene, mujoco

LINE = Motion((0.5, -0.18), (0.5, 0.18), ((0.5, -0.06), (0.5, 0.06)), 0.085, 2.0)
LAYOUTS = ((SIX, None), (SEVEN, None), (SEVEN, w.POST))


class Scoring(unittest.TestCase):
    def verdict(self, move=(0, 0, 0), touched=False, base=None):
        part = np.tile([0.5, 0.0, HALF_HEIGHT], (100, 1))
        disc = part + (0.001, 0, c.SEAT)
        disc[60:] += move
        hit = np.zeros(100)
        hit[70] = touched
        return c.judge(base or w.Outcome(True, "success", 1.0), part, disc, hit)

    def test_slide_fails_and_fall_or_arm_contact_is_a_violation(self):
        cases = (
            ((0.0049, 0, 0), False, True, "success", ()),
            ((0.0051, 0, 0), False, False, "disc_shift", ()),
            ((0, 0, -0.0029), False, True, "success", ()),
            ((0, 0, -0.0031), False, False, "disc_drop", ("disc_drop",)),
            ((0, 0, 0), True, False, "arm_disc", ("arm_disc",)),
        )
        for move, touched, success, reason, violations in cases:
            with self.subTest(move=move, touched=touched):
                result = self.verdict(move, touched)
                self.assertEqual((result.success, result.reason, result.violations), (success, reason, violations))

    def test_m2_failures_and_violations_are_kept(self):
        base = w.Outcome(False, "drop", 1.0, ("drop",))
        result = self.verdict((0, 0, -0.01), base=base)
        self.assertEqual((result.success, result.reason, result.violations), (False, "drop", ("drop", "disc_drop")))


class Pace(unittest.TestCase):
    def test_unit_acceleration_matches_the_minimum_jerk_formula(self):
        # A straight minimum-jerk move peaks at 10/sqrt(3) * L / T^2.
        self.assertAlmostEqual(c.unit_acceleration(LINE), 10 / 3**0.5 * 0.36, 3)
        self.assertAlmostEqual(c.length(LINE), 0.36, 6)

    def test_demonstrator_stays_below_the_limit_and_the_arm_limit_wins(self):
        scene = next(w.scenes(w.DEV_SEED, 1))
        for arm, post in LAYOUTS:
            motion = c.demonstrate(arm, scene.observation, 0.05, 0.7, post)
            self.assertLessEqual(c.unit_acceleration(motion) / motion.travel**2, 0.7 * 0.05 * c.G)
            fast = c.demonstrate(arm, scene.observation, 5.0, 0.7, post)
            self.assertEqual(fast.travel, shortest_travel(arm, fast))

    def test_hidden_friction_is_not_part_of_what_a_method_sees(self):
        names = {f.name for kind in (Scene, Observation) for f in fields(kind)}
        self.assertEqual(names, {"id", "observation", "true_start", "mass_kg", "friction", "start", "goal"})
        values = [c.hidden_slip(s) for s in range(790, 796)]
        self.assertEqual(values, [c.hidden_slip(s) for s in range(790, 796)])
        self.assertEqual(len(set(values)), 6)
        self.assertTrue(all(c.FRICTION[0] <= v <= c.FRICTION[1] for v in values))


class Physics(unittest.TestCase):
    def test_disc_is_held_by_contact_only(self):
        for arm, post in LAYOUTS:
            model = c.model_for(arm, 0.08, 1.0, post, 0.05)
            self.assertEqual((model.neq, model.nmocap, model.ntendon), (0, 0, 0))
            free = [model.body(model.jnt_bodyid[i]).name for i in range(model.njnt)
                    if model.jnt_type[i] == mujoco.mjtJoint.mjJNT_FREE]
            self.assertEqual(free, ["part", "disc"])
            self.assertNotIn(mujoco.mjtGeom.mjGEOM_PLANE, model.geom_type)

    def test_drives_ramp_between_periods_and_hit_every_command(self):
        for arm in (SIX, SEVEN):
            held = plan(arm, LINE).controls
            hold = round(arm.period / 0.002)
            ramp = c.interpolated(arm, held)
            np.testing.assert_allclose(ramp[::hold], held[::hold], atol=1e-12)
            # The largest command step shrinks by the number of physics steps per period.
            self.assertAlmostEqual(np.abs(np.diff(ramp[:, 0])).max() * hold, np.abs(np.diff(held[:, 0])).max(), 9)

    def test_disc_slides_when_the_carry_exceeds_friction_times_gravity(self):
        scenes = list(w.scenes(w.DEV_SEED, 2))
        for arm, post in LAYOUTS:
            for scene in scenes:
                with self.subTest(arm=arm.name, post=post is not None, scene=scene.id):
                    calm = c.demonstrate(arm, scene.observation, 0.04, 0.9, post)
                    result = c.execute(arm, scene, calm, 0.04, post)
                    self.assertTrue(result.success, result)
                    rushed = c.demonstrate(arm, scene.observation, 0.04, 1.5, post)
                    result = c.execute(arm, scene, rushed, 0.04, post)
                    self.assertFalse(result.success)
                    self.assertGreater(result.shift_m, c.SHIFT_LIMIT)
                    # The same fast carry is fine when the disc grips.
                    self.assertTrue(c.execute(arm, scene, rushed, 0.5, post).success)

    def test_refusal_and_missed_goal(self):
        scene = next(w.scenes(w.DEV_SEED, 1))
        self.assertEqual(c.execute(SEVEN, scene, None, 0.05).reason, "no_proposal")
        motion = c.demonstrate(SEVEN, scene.observation, 0.05, 0.7)
        refused = c.execute(SEVEN, scene, replace(motion, travel=0.2), 0.05)
        self.assertEqual((refused.success, refused.duration_s, refused.violations), (False, 0, ()))
        off = replace(motion, place=(motion.place[0] + 0.015, motion.place[1]))
        self.assertGreater(dist(off.place, scene.observation.goal), 0.01)
        self.assertEqual(c.execute(SEVEN, scene, off, 0.05).reason, "miss")


if __name__ == "__main__":
    unittest.main()
