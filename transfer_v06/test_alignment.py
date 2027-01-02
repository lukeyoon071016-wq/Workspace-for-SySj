"""M1 alignment: hand-written references, refusal boundaries and sabotaged checks."""

import ast
import copy
import json
import tempfile
import unittest
from math import sqrt
from pathlib import Path
from unittest.mock import patch

import numpy as np

from transfer_v06 import alignment, alignment_cases, alignment_study
from transfer_v06.alignment import align, fit_rigid, normalize, rigid_bounds

HALF = sqrt(0.5)


def written_by_hand():
    """cm and s, device axes (y, -x), 10 ms late clock, tool 100 mm below the marker."""
    def channel(meaning, kind, checks, unit="bool"):
        return dict(meaning=meaning, kind=kind, unit=unit, scale=None, checks=checks,
                    evidence="e", valid_from=0, valid_to=10)

    force = dict(idle=0, squeeze_10N=10, push_wrist_10N=0)
    recording = dict(
        id="hand", units=dict(length="cm", time="s"), frame="F", clock="C", mount="M",
        accuracy=dict(position_m=0.0001, rotation_rad=0.0001),
        time=[1.01, 1.03, 1.05],
        marker_xyz=[[-10, -25, 18], [-10, -26, 18], [-10, -27, 18]],
        marker_quat_xyzw=[[0, 0, -HALF, HALF]] * 3,
        object_xyz=[[-10, -25, 7.7], [-10, -26, 7.7], [-10, -27, 7.7]],
        channels=dict(a=[False, True, True], b=[False, False, True], f=[0, 0, 9]),
    )
    evidence = dict(
        frame=dict(evidence="e", frame="F", unit="cm", valid_from=0, valid_to=10, accuracy_m=0.00005,
                   native=[[0, 0, 0], [-30, 0, 0], [0, -40, 0], [0, 0, 20], [30, -40, 20]],
                   table=[[0, 0, 0], [0, -0.3, 0], [0.4, 0, 0], [0, 0, 0.2], [0.4, 0.3, 0.2]]),
        mount=dict(evidence="e", mount="M", valid_from=0, valid_to=10, xyz_m=[0, 0, -0.1],
                   quat_xyzw=[0, 0, 0, 1], position_bound_m=0.0001, rotation_bound_rad=0.0001),
        clock=dict(evidence="e", clock="C", valid_from=0, valid_to=10, accuracy_s=0.0001,
                   native=[0.01, 5.01, 9.01], reference=[0, 5, 9]),
        channels=dict(
            a=channel("left_contact", "contact_switch",
                      dict(idle=False, press_left=True, press_right=False, close_empty=False)),
            b=channel("right_contact", "contact_switch",
                      dict(idle=False, press_left=False, press_right=True, close_empty=False)),
            f=channel("finger_force", "finger_force", force, "N"),
        ),
    )
    return recording, evidence


class HandWritten(unittest.TestCase):
    def test_both_methods_match_literal_table_values(self):
        for method in (normalize, align):
            out = method(*written_by_hand())
            self.assertTrue(out["accepted"], out["reasons"])
            np.testing.assert_allclose(out["time"], [1.00, 1.02, 1.04], atol=1e-9)
            np.testing.assert_allclose(out["tool_xyz"], [[0.25, -0.1, 0.08], [0.26, -0.1, 0.08], [0.27, -0.1, 0.08]], atol=1e-9)
            np.testing.assert_allclose(out["object_xyz"][0], [0.25, -0.1, 0.077], atol=1e-9)
            np.testing.assert_allclose(out["tool_R"], [np.eye(3)] * 3, atol=1e-7)
            self.assertEqual(out["values"]["left_contact"], [False, True, True])
            self.assertEqual(out["channels"]["wrist_force"]["reason"], "absent")

    def test_gap_boundary_is_60_ms(self):
        for late, status in ((1.09, "ALIGNED"), (1.0901, "PARTIAL"), (1.2, "PARTIAL")):
            rec, ev = written_by_hand()
            rec["time"] = [1.01, 1.03, late]
            out = align(rec, ev)
            self.assertEqual((out["status"], out["breaks"]), (status, [] if status == "ALIGNED" else [2]))

    def test_time_order_and_malformed_numbers(self):
        for times in ([1.01, 1.01, 1.05], [1.01, 1.05, 1.03], [1.01, 0.0, 0.02]):
            rec, ev = written_by_hand()
            rec["time"] = times
            out = align(rec, ev)
            self.assertEqual((out["status"], out["reasons"]), ("BLOCKED", ["non_increasing_time"]))
            self.assertTrue(out["breaks"])
        for key, value in (("time", [1.01, float("nan"), 1.05]), ("object_xyz", [[float("inf"), 0, 0]] * 3),
                           ("marker_quat_xyzw", [[0, 0, 0, 2]] * 3)):
            rec, ev = written_by_hand()
            rec[key] = value
            self.assertEqual(align(rec, ev)["status"], "BLOCKED")

    def test_missing_is_neither_zero_nor_false(self):
        for where in ("a", "marker_xyz", "object_xyz"):
            rec, ev = written_by_hand()
            (rec["channels"] if where == "a" else rec)[where][1] = None
            out = align(rec, ev)
            self.assertEqual((out["status"], out["breaks"], out["reasons"]), ("PARTIAL", [1], ["missing_samples"]))
        rec, ev = written_by_hand()
        rec["channels"]["a"][1] = 0
        self.assertIn("left_contact:not_boolean", align(rec, ev)["reasons"])

    def test_clock_that_jumped_between_pulses(self):
        """Found by study seed 7101: the claimed bound was under 5 ms, the error was 10 and 15 ms."""
        for fmt, index in (("ppp.mm.ms", 79), ("rpp.cm.s", 29)):
            rec, ev, answer = alignment_cases.make_case(7101, "clock", fmt, False, index)
            self.assertEqual(answer["kind"], "clock_step")
            out = align(json.loads(json.dumps(rec)), json.loads(json.dumps(ev)))
            self.assertEqual((out["status"], out["reasons"]), ("BLOCKED", ["pulses_contradict_one_clock"]))
        for jump, status in ((0, "ALIGNED"), (0.002, "BLOCKED"), (0.02, "BLOCKED")):
            rec, ev = written_by_hand()
            ev["clock"].update(native=[0.01, 3.01, 6.01, 9.01 + jump], reference=[0, 3, 6, 9])
            self.assertEqual(align(rec, ev)["status"], status)

    def test_one_moved_fiducial_contradicts_the_frame(self):
        rec, ev = written_by_hand()
        ev["frame"]["table"][4][0] += 0.0005
        self.assertEqual(align(rec, ev)["reasons"], ["fiducials_contradict_one_frame"])

    def test_each_evidence_link_is_required(self):
        def broken(change):
            rec, ev = written_by_hand()
            change(rec, ev)
            return align(rec, ev)["status"]

        changes = [
            lambda r, e: r.update(frame="other"), lambda r, e: r.update(mount="other"),
            lambda r, e: r.update(clock="other"), lambda r, e: r["units"].update(length=None),
            lambda r, e: r["units"].update(time="min"), lambda r, e: r.update(marker_quat_xyzw=None),
            lambda r, e: e["frame"].update(accuracy_m=None), lambda r, e: e["frame"].update(accuracy_m=0.003),
            lambda r, e: e["frame"].update(native=e["frame"]["native"][:3], table=e["frame"]["table"][:3]),
            lambda r, e: e["clock"].update(accuracy_s=0.006), lambda r, e: e["channels"]["f"].update(unit="kg"),
            lambda r, e: e["channels"]["b"].update(meaning="left_contact"),
            lambda r, e: e["channels"]["a"]["checks"].pop("close_empty"),
            *(lambda r, e, k=k, v=v: e[k].update(v) for k in ("frame", "mount", "clock")
              for v in (dict(valid_to=1.01), dict(valid_from=1.01))),
        ]
        for i, change in enumerate(changes):
            with self.subTest(i):
                self.assertEqual(broken(change), "BLOCKED")
        self.assertEqual(broken(lambda r, e: None), "ALIGNED")


class ErrorBound(unittest.TestCase):
    def test_bound_covers_real_error_and_can_be_reached(self):
        rng = np.random.default_rng(3)
        tightest = np.zeros(2)
        for _ in range(300):
            native = rng.uniform(-0.3, 0.3, (int(rng.integers(4, 9)), 3))
            truth, _ = np.linalg.qr(rng.normal(size=(3, 3)))
            truth *= np.sign(np.linalg.det(truth))
            offset = rng.uniform(-1, 1, 3)
            noise = rng.normal(size=native.shape)
            noise *= 0.0005 / np.linalg.norm(noise, axis=1, keepdims=True)
            fit = R, a, b = fit_rigid(native, native @ truth.T + offset + noise)
            distance, angle = rigid_bounds(native, native @ truth.T + offset + noise, fit, 0.0005)
            actual = np.linalg.norm(b - truth @ a - offset)
            turn = alignment_cases._angles(R[None], truth[None])[0]
            self.assertLessEqual(actual, distance)
            self.assertLessEqual(turn, angle)
            tightest = np.maximum(tightest, [actual / distance, turn / angle])
        self.assertTrue((tightest > 0.1).all(), tightest)


class Study(unittest.TestCase):
    COUNT = 10

    def cells(self):
        rows, cells, _, _ = alignment_study.evaluate(alignment_study.PILOT_SEED, self.COUNT)
        return rows, {(c["group"], c["format"]): c for c in cells}

    def test_reference_and_translator_do_not_import_each_other(self):
        for module, forbidden in ((alignment, "alignment_cases"), (alignment_cases, "alignment")):
            names = set()
            for node in ast.walk(ast.parse(Path(module.__file__).read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    names |= {a.name for a in node.names}
                elif isinstance(node, ast.ImportFrom):
                    names |= {node.module, *(a.name for a in node.names)}
            self.assertNotIn(forbidden, names)
            self.assertNotIn("alignment_study", names)
            if module is alignment_cases:
                self.assertEqual(names, {"math", "asin", "atan2", "cos", "pi", "sin", "sqrt", "numpy"} & names)

    def test_inputs_carry_no_answers_and_repeat(self):
        inputs, answers = alignment_study.build(5, 10)
        again, _ = alignment_study.build(5, 10)
        self.assertEqual(inputs, again)
        kinds = {k for g in alignment_cases.GROUPS.values() for names in g.values() for k in names}
        words = [set(t.replace('"', " ").replace(",", " ").replace(":", " ").split()) for t in inputs]
        schema = set.intersection(*words)  # field names such as "units", present in every input
        for text, answer, found in zip(inputs, answers, words):
            recording, evidence = json.loads(text)
            self.assertFalse((found - schema) & kinds)
            self.assertNotIn(answer["kind"], recording["id"])
            # Held-out pulses are not among the calibration pulses.
            self.assertFalse(set(answer["pulses"][1].tolist()) & set(evidence["clock"]["reference"]))

    def test_small_study_passes_and_partial_candidates_exist(self):
        rows, cells = self.cells()
        self.assertEqual(len(rows), 2 * 3 * 2 * 2 * self.COUNT)
        for cell in cells.values():
            self.assertEqual(cell["status"], "PASSED", cell["C"]["checks"])
        kept = [r for r in rows if r["method"] == "C" and r["status"] == "PARTIAL" and r["candidate"]]
        self.assertTrue(kept, "crossing check would be vacuous")
        # B and C share one conversion: accuracy must not be credited to C.
        by = {(r["method"], r["id"]): r for r in rows}
        for (method, key), row in by.items():
            if method == "C" and row["expected"] == "usable":
                self.assertEqual(row["position_mm"], by["B", key]["position_mm"])

    def test_sabotaged_checks_are_caught(self):
        weaker = {k: {} for k in alignment.CHECKS}
        cases = [
            (dict(MAX_GAP_S=0.3), "clock", ("no_wrong_acceptance", "no_candidate_across_break")),
            (dict(MAX_CLOCK_S=1.0, _agree=lambda *_: None), "clock", ("no_wrong_acceptance",)),
            (dict(MAX_POSITION_M=9.0, MAX_ROTATION_RAD=9.0), "coordinates", ("no_wrong_acceptance",)),
            (dict(CHECKS=weaker), "sensors", ("no_wrong_acceptance", "channels")),
            (dict(MAX_POSITION_M=0.0), "coordinates", ("normal_all_usable",)),
            (dict(LENGTH={"m": 1.0, "cm": 0.0101, "mm": 0.00101}), "coordinates", ("normal_all_usable",)),
        ]
        for change, group, failures in cases:
            with self.subTest(change=list(change)), patch.multiple(alignment, **change):
                _, cells = self.cells()
                for fmt in alignment_cases.FORMATS:
                    cell = cells[group, fmt]
                    self.assertEqual(cell["status"], "BLOCKED")
                    for name in failures:
                        self.assertFalse(cell["C"]["checks"][name], (name, change))

    def test_refusing_everything_fails(self):
        refuse = lambda rec, ev: alignment._refusal("no")  # noqa: E731
        with patch.dict(alignment_study.METHODS, C=refuse):
            _, cells = self.cells()
        self.assertTrue(all(c["status"] == "BLOCKED" for c in cells.values()))

    def test_scorer_sees_wrong_values(self):
        rec, ev, answer = alignment_cases.make_case(1, "clock", "rpp.cm.s", True, 0)
        good = align(json.loads(json.dumps(rec)), json.loads(json.dumps(ev)))
        base = alignment_cases.score(good, answer)
        self.assertEqual(base["contact_mismatches"], 0)
        moved = copy.deepcopy(good)
        moved["tool_xyz"][70, 0] += 0.003
        self.assertGreater(alignment_cases.score(moved, answer)["position_mm"], 2)
        late = copy.deepcopy(good)
        late["time"] = late["time"] + 0.006
        self.assertGreater(alignment_cases.score(late, answer)["sample_clock_ms"], 5)
        flipped = copy.deepcopy(good)
        flipped["values"]["left_contact"][5] = True
        self.assertGreater(alignment_cases.score(flipped, answer)["contact_mismatches"], 0)

    def test_new_folder_only_and_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                alignment_study.run(Path(tmp) / "x", count=15)
            out = Path(tmp) / "pilot"
            result = alignment_study.run(out, seed=alignment_study.PILOT_SEED, count=10)
            self.assertEqual((result["role"], result["status"]), ("pilot", "PASSED"))
            self.assertEqual({p.name for p in out.iterdir()}, {"alignment.csv", "summary.json", "runtime.json"})
            with self.assertRaises(FileExistsError):
                alignment_study.run(out, seed=alignment_study.PILOT_SEED, count=10)


if __name__ == "__main__":
    unittest.main()
