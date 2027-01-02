import unittest
from dataclasses import replace
from math import nan

import numpy as np

from transfer_v06.evidence import (
    COMMON,
    GANTRY,
    POLAR,
    Command,
    Episode,
    Observation,
    Sample,
    carry,
    native,
    translate,
)
from transfer_v06.policy import SOURCE, TARGET, demonstrate, transfer
from transfer_v06.simulator import HALF_HEIGHT, HOLD_STEPS, Scene, _model, execute, mujoco, score


def trajectory(hz=50):
    rows = []
    for i in range(hz + 1):
        t = i / hz
        point = (0.25 + 0.070 * t, -0.10, 0.025 + 0.08 * min(1, 4 * t, 4 - 4 * t))
        rows.append(Sample(t, point, point, True, True))
    obs = Observation((0.25, -0.10), (0.32, -0.10))
    return Episode("trace", COMMON, obs, Command(obs.start, obs.goal, 0.08, 0.2), tuple(rows))


class TableContact(unittest.TestCase):
    def test_upright_part_never_gets_a_false_deep_contact(self):
        # On a plane, MuJoCo 3.17 drops this contact or reports it up to 7 mm too deep.
        model = _model(TARGET, 0.08, 0.85)
        data = mujoco.MjData(model)
        pair = {model.geom("table").id, model.geom("part").id}
        rng = np.random.default_rng(0)
        for tilt in (1e-15, 3e-15, 1e-14, 1e-12):
            for turn, spin in rng.uniform(0, 2 * np.pi, (200, 2)):
                quat = np.zeros(4)
                mujoco.mju_mulQuat(
                    quat,
                    np.array([1, tilt / 2 * np.cos(turn), tilt / 2 * np.sin(turn), 0]),
                    np.array([np.cos(spin / 2), 0, 0, np.sin(spin / 2)]),
                )
                data.qpos[:] = [0, 0.4, 0.1, 0.03, 0.03, 0.3, 0, HALF_HEIGHT - 6.4e-6, *quat]
                mujoco.mj_forward(model, data)
                touching = [c.dist for c in data.contact if {c.geom1, c.geom2} == pair]
                self.assertTrue(touching)
                self.assertGreater(min(touching), -1e-5)


class Translation(unittest.TestCase):
    def test_independent_native_reference(self):
        for mapping, start, goal, height, seconds in (
            (GANTRY, (250, -100), (320, -100), 80, 200),
            (POLAR, (-10, -25), (-10, -32), 8, 0.2),
        ):
            row = Sample(seconds, (*start, height), None, False, None)
            raw = Episode(
                "r", mapping, Observation(start, goal), Command(start, goal, height, seconds), (row,)
            )
            log = translate(raw)
            self.assertEqual(log.observation, trajectory().observation)
            self.assertEqual(log.command, trajectory().command)
            self.assertEqual(log.samples[0], Sample(0.2, (0.25, -0.10, 0.08), None, False, None))

    def test_both_logs_preserve_source_and_boundaries(self):
        for mapping in (GANTRY, POLAR):
            event = carry(translate(native(trajectory(), mapping)))
            self.assertEqual((event.source, event.first, event.last), ("trace", 0, 50))
            self.assertEqual((event.start_s, event.end_s), (0.0, 1.0))
            np.testing.assert_allclose(event.delta_m, [0.070, 0])

    def test_unknown_frame_and_bad_clock_fail(self):
        log = native(trajectory(), GANTRY)
        with self.assertRaises(ValueError):
            translate(replace(log, mapping="unknown"))
        with self.assertRaises(ValueError):
            carry(log)
        for time in (0.0, -1.0, nan, True):
            with self.assertRaises(ValueError):
                translate(replace(log, samples=(log.samples[0], replace(log.samples[1], time=time))))

    def test_malformed_values_are_not_missing_or_boolean(self):
        log = native(trajectory(), POLAR)
        for change in ({"left": 1}, {"right": "true"}, {"object_xyz": (0, nan, 1)}):
            with self.assertRaises(ValueError):
                translate(replace(log, samples=(replace(log.samples[0], **change),)))


class Evidence(unittest.TestCase):
    def test_elapsed_time_not_adjacent_step(self):
        for hz in (20, 50, 100, 200):
            event = carry(trajectory(hz))
            self.assertEqual((event.first, event.last), (0, hz))
            self.assertAlmostEqual(event.rise_m, 0.08)
            self.assertAlmostEqual(event.delta_m[0], 0.07)

    def test_breaks_on_gap_missing_position_or_contact(self):
        log = trajectory()
        mid = log.samples[25]
        for change in (
            {"left": False},
            {"right": None},
            {"object_xyz": None},
            {"tool_xyz": None},
            {"tool_xyz": (0, 0, 0)},
        ):
            rows = (*log.samples[:25], replace(mid, **change), *log.samples[26:])
            self.assertIsNone(carry(replace(log, samples=rows)))
        self.assertIsNone(carry(replace(log, samples=log.samples[:24] + log.samples[27:])))
        self.assertIsNone(carry(trajectory(10)))  # 100 ms gaps exceed this sensor contract

    def test_no_carry_for_slide_or_short_motion(self):
        log = trajectory()
        flat = tuple(
            replace(s, object_xyz=(*s.object_xyz[:2], 0.025), tool_xyz=(*s.tool_xyz[:2], 0.025))
            for s in log.samples
        )
        self.assertIsNone(carry(replace(log, samples=flat)))
        self.assertIsNone(
            carry(replace(log, samples=tuple(replace(s, time=s.time / 5) for s in log.samples)))
        )

    def test_target_constraints_and_unknowns(self):
        log = trajectory()
        event = carry(log)
        for invalid in (None, replace(event, source="other")):
            self.assertEqual(transfer(log, invalid).status, "NEEDS_EVIDENCE")
        self.assertEqual(transfer(log, event, load=None).status, "NEEDS_EVIDENCE")
        for device, reason in (
            (replace(TARGET, opening=0.03), "gripper_opening"),
            (replace(TARGET, payload=0.10), "payload"),
            (replace(TARGET, max_z=0.08), "lift_out_of_range"),
            (replace(TARGET, second_axis=(0.4, 0.5)), "outside_workspace"),
        ):
            d = transfer(log, event, device)
            self.assertEqual((d.status, d.reason, d.command), ("INCOMPATIBLE", reason, None))

    def test_reconstruction_uses_measured_effect_and_target_timing(self):
        log = trajectory()
        other = replace(log, command=replace(log.command, place=(0.22, 0.20), lift=0.05))
        decision = transfer(other, carry(other))
        self.assertEqual(decision.status, "SIMULATION_ONLY")
        self.assertEqual(decision.command.place, log.command.place)
        self.assertAlmostEqual(decision.command.lift, 0.08)
        self.assertGreater(decision.command.travel, log.command.travel)


class Scoring(unittest.TestCase):
    def setUp(self):
        self.sensors = np.zeros((HOLD_STEPS + 2, 22))
        self.sensors[:, 2] = HALF_HEIGHT
        self.sensors[:, 15] = 1  # upright
        self.sensors[0, 8:10] = 1  # both contact pairs
        self.sensors[0, 2] += 0.035
        self.sensors[1:, 10] = 1  # table support

    def test_terminal_pose_alone_does_not_pass(self):
        self.assertTrue(score(self.sensors, (0, 0), 1).success)
        self.sensors[0, 8] = 0
        self.assertEqual(score(self.sensors, (0, 0), 1).reason, "no_bilateral_lift")

    def test_every_sample_of_last_quarter_second_required(self):
        for channel, value in (
            (0, 0.011),
            (2, 0.030),
            (8, 1),
            (9, 1),
            (10, 0),
            (15, 0.9),
            (16, 0.021),
            (21, 0.51),
        ):
            sensors = self.sensors.copy()
            sensors[-HOLD_STEPS, channel] = value
            self.assertFalse(score(sensors, (0, 0), 1).success, channel)

    def test_collision_or_drop_even_with_good_placement(self):
        self.sensors[1, 2] += 0.015
        self.sensors[1, 10] = 0
        result = score(self.sensors, (0, 0), 1)
        self.assertTrue(result.dropped)
        self.assertFalse(result.success)
        self.sensors[1, 11] = 1
        self.assertTrue(score(self.sensors, (0, 0), 1).collision)

    def test_two_devices_lift_and_release_but_wrong_pick_fails(self):
        obs = Observation((0.25, -0.08), (0.36, 0.09))
        scene = Scene("pilot", obs, obs.start, 0.08, 1.10)
        for device in (SOURCE, TARGET):
            cmd = demonstrate(device, obs)
            success, raw = execute(device, scene, cmd, record=True)
            self.assertTrue(success.success and success.lifted)
            self.assertGreater(success.duration_s, cmd.travel)
            self.assertIsNotNone(carry(translate(raw)))
            failure, raw = execute(device, replace(scene, true_start=(0.42, -0.12)), cmd, record=True)
            self.assertFalse(failure.success)
            self.assertIsNone(carry(translate(raw)))
            rejected, raw = execute(device, scene, replace(cmd, place=(10.0, 0)))
            self.assertEqual((rejected.reason, rejected.duration_s, raw), ("outside_workspace", 0, None))
