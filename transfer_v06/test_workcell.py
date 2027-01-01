"""M2 arms and task: independent kinematics, every violation by hand, and sabotaged runs."""

import json
import re
import tempfile
import unittest
from dataclasses import replace
from math import atan2, cos, hypot, pi, sin
from pathlib import Path
from unittest.mock import patch

import numpy as np

from transfer_v06 import workcell as w
from transfer_v06.arms import SEVEN, SIX, Motion, Refusal, Solver, plan, route, shortest_travel
from transfer_v06.simulator import HALF_HEIGHT, mujoco

ARMS = (SIX, SEVEN)
STRAIGHT = Motion((0.46, -0.18), (0.54, 0.18), ((0.4867, -0.06), (0.5133, 0.06)), 0.085, 2.4)


def roll(a):
    return np.array([[cos(a), -sin(a), 0], [sin(a), cos(a), 0], [0, 0, 1]])


def bend(a):
    return np.array([[cos(a), 0, sin(a)], [0, 1, 0], [-sin(a), 0, cos(a)]])


def product_of_rotations(arm, q):
    """Forward kinematics without MuJoCo."""
    frame, point = np.eye(3), np.array([*arm.base, 0.0])
    for joint, angle in zip(arm.joints, q, strict=True):
        point = point + frame @ (0, 0, joint.offset)
        frame = frame @ (roll(angle) if joint.axis == "z" else bend(angle))
    return point + frame @ (0, 0, arm.tool), frame


def closed_form(arm, point):
    """Elbow-up planar solution for a downward tool, with every middle roll at zero."""
    bends = [i for i, j in enumerate(arm.joints) if j.axis == "y"]
    shoulder = sum(j.offset for j in arm.joints[: bends[0] + 1])
    upper = sum(j.offset for j in arm.joints[bends[0] + 1 : bends[1] + 1])
    lower = sum(j.offset for j in arm.joints[bends[1] + 1 : bends[2] + 1])
    x, y = point[0] - arm.base[0], point[1] - arm.base[1]
    r, z = hypot(x, y), point[2] + arm.tool - shoulder
    elbow = np.arccos((r * r + z * z - upper**2 - lower**2) / (2 * upper * lower))
    first = atan2(r, z) - atan2(lower * sin(elbow), upper + lower * cos(elbow))
    q = np.zeros(len(arm.joints))
    q[bends] = first, elbow, pi - first - elbow
    q[0] = q[-1] = atan2(y, x)
    return q


class Kinematics(unittest.TestCase):
    def test_model_matches_independent_forward_kinematics(self):
        rng = np.random.default_rng(1)
        for arm in ARMS:
            solver = Solver(arm)
            for _ in range(50):
                q = rng.uniform(arm.limits("low"), arm.limits("high"))
                position, frame = solver.forward(q)
                expected, turned = product_of_rotations(arm, q)
                np.testing.assert_allclose(position, expected, atol=1e-12)
                np.testing.assert_allclose(frame, turned, atol=1e-12)

    def test_inverse_matches_closed_form_from_any_start(self):
        rng = np.random.default_rng(2)
        for arm in ARMS:
            solver = Solver(arm)
            for _ in range(30):
                point = rng.uniform([0.38, -0.24, 0.028], [0.58, 0.24, 0.178])
                expected = closed_form(arm, point)
                np.testing.assert_allclose(solver.solve(point), expected, atol=1e-6)
                near = expected + rng.uniform(-0.15, 0.15, solver.n)
                np.testing.assert_allclose(solver.solve(point, near), expected, atol=1e-6)

    def test_unreachable_and_out_of_range_points_are_refused(self):
        for arm in ARMS:
            solver = Solver(arm)
            with self.assertRaisesRegex(Refusal, "unreachable"):
                solver.solve(np.array([1.4, 0, 0.1]))
            narrow = replace(arm, joints=(replace(arm.joints[0], high=0.1), *arm.joints[1:]))
            with self.assertRaisesRegex(Refusal, "joint_range"):
                Solver(narrow).solve(np.array([0.45, 0.2, 0.1]))


class Planning(unittest.TestCase):
    def test_route_passes_every_point_and_keeps_a_line_straight(self):
        curve = route(STRAIGHT, 301)
        direction = np.subtract(STRAIGHT.place, STRAIGHT.pick)
        offset = curve - STRAIGHT.pick
        self.assertLess(np.abs(offset[:, 0] * direction[1] - offset[:, 1] * direction[0]).max(), 1e-4)
        bent = replace(STRAIGHT, via=((0.40, -0.065), (0.40, 0.065)))
        curve = route(bent, 2001)
        for p in (bent.pick, *bent.via, bent.place):
            self.assertLess(np.linalg.norm(curve - p, axis=1).min(), 2e-4)

    def test_reference_stays_on_the_route_between_solved_points(self):
        for arm in ARMS:
            timed = plan(arm, STRAIGHT)
            solver = Solver(arm)
            for q, tool in zip(timed.position[::37], timed.tool[::37], strict=True):
                position, frame = solver.forward(q)
                self.assertLess(np.linalg.norm(position - tool), 1e-4)
                self.assertLess(frame[2, 2], -1 + 1e-6)
            # Reported derivatives are those of the reference itself.
            inside = slice(timed.marks["carry"] + 2, timed.marks["lower"] - 2)
            numeric = np.gradient(timed.position, 0.002, axis=0)
            np.testing.assert_allclose(numeric[inside], timed.speed[inside], atol=2e-3)
            numeric = np.gradient(timed.speed, 0.002, axis=0)
            np.testing.assert_allclose(numeric[inside], timed.acceleration[inside], atol=5e-2)

    def test_each_declared_limit_refuses(self):
        cases = {
            "lift_out_of_range": replace(STRAIGHT, lift=0.2),
            "invalid_travel_time": replace(STRAIGHT, travel=0.05),
            "invalid_command": replace(STRAIGHT, via=((float("nan"), 0), (0.5, 0.06))),
            "repeated_route_point": replace(STRAIGHT, via=(STRAIGHT.pick, (0.5, 0.06))),
            "unreachable": replace(STRAIGHT, place=(1.3, 0.2)),
        }
        for reason, motion in cases.items():
            for arm in ARMS:
                with self.subTest(reason=reason, arm=arm.name), self.assertRaisesRegex(Refusal, reason):
                    plan(arm, motion)
        loose = dict(speed=99, acceleration=999)
        for field, reason in (("speed", "joint_speed"), ("acceleration", "joint_acceleration")):
            tight = tuple(replace(j, **{**loose, field: 0.3}) for j in SEVEN.joints)
            with self.subTest(reason=reason), self.assertRaisesRegex(Refusal, reason):
                plan(replace(SEVEN, joints=tight, tool_speed=99), STRAIGHT)
        with self.assertRaisesRegex(Refusal, "tool_speed"):
            plan(replace(SEVEN, tool_speed=0.1), STRAIGHT)

    def test_shortest_travel_is_legal_and_binding(self):
        for arm in ARMS:
            seconds = shortest_travel(arm, STRAIGHT)
            plan(arm, replace(STRAIGHT, travel=seconds))
            with self.assertRaises(Refusal):
                plan(arm, replace(STRAIGHT, travel=seconds * 0.7))


class Cell(unittest.TestCase):
    def test_nothing_holds_or_moves_the_part_but_contact(self):
        for arm in ARMS:
            for post in (None, w.POST):
                model = w.model_for(arm, 0.08, 1.0, post)
                self.assertEqual((model.neq, model.nmocap, model.ntendon), (0, 0, 0))
                free = [i for i in range(model.njnt) if model.jnt_type[i] == mujoco.mjtJoint.mjJNT_FREE]
                self.assertEqual([model.body(model.jnt_bodyid[i]).name for i in free], ["part"])
                self.assertEqual(model.nexclude, 1)
                # MuJoCo 3.17 plane contacts are unreliable for an upright cylinder (D1).
                self.assertNotIn(mujoco.mjtGeom.mjGEOM_PLANE, model.geom_type)
                self.assertEqual(model.nu, len(arm.joints) + 2)

    def test_contact_sensors_see_self_table_and_post(self):
        for arm in ARMS:
            model = w.model_for(arm, 0.08, 1.0, w.POST)
            cols, n = w.columns(model, arm), len(arm.joints)
            data = mujoco.MjData(model)
            bends = [i for i, j in enumerate(arm.joints) if j.axis == "y"]

            def read(q, model=model, data=data, cols=cols, n=n):
                data.qpos[:n], data.qpos[n : n + 2] = q, 0.03
                data.qpos[n + 2 :] = [-0.6, 0, HALF_HEIGHT, 1, 0, 0, 0]
                mujoco.mj_forward(model, data)
                return {k: data.sensordata[c] > 0 for k, c in cols.items() if k.startswith("arm_")}

            clear = closed_form(arm, (0.50, 0.2, 0.15))
            self.assertFalse(any(read(clear).values()))
            inside_post = closed_form(arm, (*w.POST.center, 0.15))
            self.assertTrue(read(inside_post)["arm_post"])
            self.assertTrue(read(closed_form(arm, (0.5, 0.2, 0.015)))["arm_table"])
            folded = clear.copy()
            folded[bends] = 1.5, 2.6, 0.5
            self.assertTrue(read(folded)["arm_self"])


class Scoring(unittest.TestCase):
    """Hand-written readings. No simulation and no arm controller."""

    def readings(self, arm):
        n, steps = len(arm.joints), 600
        s = np.zeros((steps, 27 + 3 * n))
        cols = dict(arm_table=22, arm_part=23, arm_self=24, arm_post=25, part_post=26)
        for k, key in enumerate("qvt"):
            cols[key] = list(range(27 + k * n, 27 + (k + 1) * n))
        t = np.arange(steps)
        held = (t >= 50) & (t < 400)
        height = np.interp(t, [50, 150, 300, 390], [0, 0.08, 0.08, 0])
        s[:, 0] = np.interp(t, [150, 300], [0.2, 0.4])
        s[:, 2] = HALF_HEIGHT + height
        s[:, 8] = s[:, 9] = held
        s[:, 10] = height < 1e-9
        s[:, 15] = 1
        s[:, 23] = s[:, 8] + s[:, 9]
        s[:, cols["q"]] = (arm.limits("low") + arm.limits("high")) / 2
        return s, cols

    def check(self, change, expected, arm=SEVEN, mass=0.1):
        s, cols = self.readings(arm)
        change(s, cols)
        return self.assertEqual(w.judge(arm, s, cols, (0.4, 0), mass, 1.2).violations, expected)

    def test_clean_trace_succeeds_and_each_violation_is_named(self):
        for arm in ARMS:
            s, cols = self.readings(arm)
            result = w.judge(arm, s, cols, (0.4, 0), 0.1, 1.2)
            self.assertEqual((result.success, result.reason, result.violations), (True, "success", ()))
            for name in ("arm_table", "arm_self", "arm_post", "part_post"):
                s, cols = self.readings(arm)
                s[333, cols[name]] = 1  # one physics step is enough
                result = w.judge(arm, s, cols, (0.4, 0), 0.1, 1.2)
                self.assertEqual((result.success, result.reason, result.violations), (False, name, (name,)))

    def test_body_contact_with_the_part_is_not_hidden_by_the_pads(self):
        def palm(s, cols):
            s[200, cols["arm_part"]] += 1

        self.check(palm, ("arm_part",))

    def test_limits_use_measured_state(self):
        def shift(key, joint, value):
            def change(s, cols):
                s[100, cols[key][joint]] = value

            return change

        low = SEVEN.joints[3].low
        self.check(shift("q", 3, low - 0.0019), ())
        self.check(shift("q", 3, low - 0.0021), ("joint_range",))
        self.check(shift("v", 6, -2.59), ())
        self.check(shift("v", 6, -2.61), ("joint_speed",))
        self.check(shift("t", 5, 11.9), ())
        self.check(shift("t", 5, 12.0), ("joint_torque",))
        self.check(lambda s, c: None, ("payload",), mass=0.31)
        self.check(lambda s, c: None, (), arm=SIX, mass=0.31)

    def test_drop_and_missed_goal_keep_the_v06_definitions(self):
        def drop(s, cols):
            s[200:, 8:10] = s[200:, 23:24] = 0

        self.check(drop, ("drop",))
        s, cols = self.readings(SIX)
        result = w.judge(SIX, s, cols, (0.4111, 0), 0.1, 1.2)
        self.assertEqual((result.success, result.reason, result.violations), (False, "miss", ()))


class Physics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scene = next(w.scenes(w.DEV_SEED, 1))

    def sabotage(self, arm, change):
        """Execute with an edited control table; the scorer is not told."""
        def edited(a, motion):
            timed = plan(a, motion)
            controls = timed.controls.copy()
            change(controls, timed.marks)
            return replace(timed, controls=controls)

        with patch.object(w, "plan", edited):
            return w.execute(arm, self.scene, w.demonstrate(arm, self.scene.observation))[0]

    def test_both_arms_succeed_and_sabotage_fails(self):
        for arm in ARMS:
            motion = w.demonstrate(arm, self.scene.observation)
            good, _ = w.execute(arm, self.scene, motion)
            self.assertTrue(good.success, good)
            self.assertLess(good.tracking_m, 0.002)

            def let_go(c, m):
                c[(m["carry"] + m["lower"]) // 2 :, -2:] = arm.opening / 2

            def never_close(c, m):
                c[:, -2:] = arm.opening / 2

            def press_down(c, m):
                c[m["approach"] : m["close"], 1] += np.linspace(0, 0.12, m["close"])

            self.assertIn("drop", self.sabotage(arm, let_go).violations)
            self.assertEqual(self.sabotage(arm, never_close).reason, "no_bilateral_lift")
            self.assertIn("arm_table", self.sabotage(arm, press_down).violations)
            off = replace(motion, place=(motion.place[0] + 0.015, motion.place[1]))
            self.assertEqual(w.execute(arm, self.scene, off)[0].reason, "miss")
            heavy = replace(self.scene, mass_kg=arm.payload + 0.01)
            self.assertIn("payload", w.execute(arm, heavy, motion)[0].violations)

    def test_post_blocks_the_line_and_leaves_a_way_around(self):
        obs = self.scene.observation
        straight, _ = w.execute(SEVEN, self.scene, w.demonstrate(SEVEN, obs), w.POST)
        self.assertFalse(straight.success)
        self.assertIn("arm_post", straight.violations)
        around, _ = w.execute(SEVEN, self.scene, w.demonstrate(SEVEN, obs, w.POST), w.POST)
        self.assertTrue(around.success, around)

    def test_refusal_is_a_failure_without_a_violation(self):
        motion = w.demonstrate(SEVEN, self.scene.observation)
        for bad, reason in ((None, "no_proposal"), (replace(motion, travel=0.2), "joint_")):
            result, _ = w.execute(SEVEN, self.scene, bad)
            self.assertFalse(result.success)
            self.assertIn(reason, result.reason)
            self.assertEqual((result.duration_s, result.violations), (0, ()))


class Scenes(unittest.TestCase):
    def test_rule_is_geometric_repeatable_and_outside_the_main_study(self):
        self.assertTrue({w.DEV_SEED, w.PILOT_SEED}.isdisjoint(range(701, 711)))
        pool = list(w.scenes(w.DEV_SEED, 200))
        self.assertEqual(pool, list(w.scenes(w.DEV_SEED, 200)))
        self.assertEqual(pool[:10], list(w.scenes(w.DEV_SEED)))
        self.assertEqual(len({s.observation for s in pool}), 200)
        for s in pool:
            goal = s.observation.goal
            self.assertLess(s.true_start[1] * goal[1], 0)
            # Independent check: dense points of the straight carry against the square post.
            line = np.linspace(s.true_start, goal, 2001)
            gap = np.maximum(np.abs(line - w.POST.center) - w.POST.half, 0)
            self.assertLess(np.hypot(*gap.T).min(), 0.018)
            self.assertGreater(min(abs(s.true_start[1]), abs(goal[1])), w.POST.half + 0.1)
        self.assertEqual({(s.mass_kg, s.friction) for s in pool}, set(w.OBJECTS))

    def test_objects_exclude_the_v06_test_split(self):
        from transfer_v06.experiment import SPLITS

        self.assertTrue(set(w.OBJECTS).isdisjoint(SPLITS["test"][2]))


class Pilot(unittest.TestCase):
    def test_published_pilot_reproduces(self):
        folder = Path(__file__).resolve().parents[1] / "docs/v0.7/workcell/pilot-700"
        published = json.loads((folder / "summary.json").read_bytes())
        self.assertEqual((published["status"], published["seed"]), ("PASSED", w.PILOT_SEED))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "again"
            self.assertEqual(w.run(out)["status"], "PASSED")
            runs = [[json.loads(x) for x in (p / "trials.jsonl").read_text(encoding="utf-8").splitlines()]
                    for p in (folder, out)]
            self.assertEqual(len(runs[0]), w.COUNT * len(w.TASKS))
            for old, new in zip(*runs, strict=True):
                self.assertEqual((old["task"], old["scene"]), (new["task"], new["scene"]))
                self.assertEqual(old["motion"]["travel"], new["motion"]["travel"])
                self.assertEqual(old["outcome"]["success"], new["outcome"]["success"])
                # How a crash into the post ends is chaotic; a required task must match in full.
                if old["outcome"]["success"]:
                    self.assertAlmostEqual(old["outcome"]["final_error_m"], new["outcome"]["final_error_m"], 3)
            for path in folder.glob("*.xml"):
                self.assertEqual(path.read_text(encoding="utf-8"), (out / path.name).read_text(encoding="utf-8"))

    def test_small_run_keeps_every_trial_and_blocks_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "pilot"
            summary = w.run(out, seed=w.DEV_SEED, count=2)
            self.assertEqual(summary["status"], "PASSED")
            self.assertEqual((summary["scope"], summary["physical_reuse"]), ("SIMULATION_ONLY", "BLOCKED"))
            trials = [json.loads(x) for x in (out / "trials.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(trials), 2 * len(w.TASKS))
            for cell in summary["cells"]:
                rows = [t["outcome"] for t in trials if t["task"] == cell["task"]]
                self.assertEqual(cell["successes"], sum(r["success"] for r in rows))
                self.assertEqual(cell["violation_scenes"], sum(bool(r["violations"]) for r in rows))
            for name in summary["models_sha256"]:
                mujoco.MjModel.from_xml_path(str(out / f"{name}.xml"))
                self.assertIsNone(re.search("mesh|include|file=", (out / f"{name}.xml").read_text()))
            with self.assertRaises(FileExistsError):
                w.run(out)
            lost = w.Outcome(False, "drop", 1.0, ("drop",))
            with patch.object(w, "execute", return_value=(lost, None)):
                self.assertEqual(w.run(Path(tmp) / "bad", seed=w.DEV_SEED, count=1)["status"], "BLOCKED")


if __name__ == "__main__":
    unittest.main()
