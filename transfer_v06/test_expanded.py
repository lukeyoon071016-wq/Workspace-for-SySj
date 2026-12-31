"""Short physics checks plus an optional audit of an existing full expanded run."""

import csv
import io
import json
import os
import sys
import tempfile
import unittest
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from dataclasses import replace
from math import nextafter
from pathlib import Path
from unittest.mock import patch

from transfer_v06 import experiment as exp
from transfer_v06.__main__ import main
from transfer_v06.evidence import GANTRY, POLAR, Command, Episode, Observation
from transfer_v06.policy import generic_source

PROFILE = exp.EXPANDED
REFERENCE = Path(__file__).with_name("reference") / "expanded"


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def records(path):
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def small_profile():
    splits = dict(PROFILE.splits)
    for split in ("validation", "test"):
        stream, _, conditions = splits[split]
        splits[split] = stream, len(conditions), conditions
    return replace(PROFILE, seeds=(601,), splits=splits)


class ExpandedProtocol(unittest.TestCase):
    def test_fresh_balanced_splits(self):
        self.assertEqual(PROFILE.arms, tuple("ABCDE"))
        self.assertEqual(PROFILE.seeds, tuple(range(601, 606)))
        self.assertTrue(set(PROFILE.seeds).isdisjoint(exp.SEEDS))
        all_scenes = []
        for seed in PROFILE.seeds:
            pools = {s: list(exp.scenes(seed, s, PROFILE)) for s in PROFILE.splits}
            for pool in pools.values():
                all_scenes.extend(pool)
            conditions = {
                s: Counter((r.mass_kg, r.friction) for r in pool) for s, pool in pools.items()
            }
            self.assertEqual(list(conditions["validation"].values()), [50] * 2)
            self.assertEqual(list(conditions["test"].values()), [25] * 4)
            seen = set(conditions["source"]) | set(conditions["target"])
            for split in ("validation", "test"):
                self.assertTrue(seen.isdisjoint(conditions[split]))
                seen.update(conditions[split])
        self.assertEqual(len({s.id for s in all_scenes}), len(all_scenes))
        self.assertEqual(len({s.observation for s in all_scenes}), len(all_scenes))

    def test_generic_source_uses_only_native_observations_and_commands(self):
        obs = Observation((250, -100), (350, 20))
        raw = Episode("source", GANTRY, obs, Command(obs.start, obs.goal, 85, 500), ())
        mapped = generic_source(raw)
        self.assertEqual(mapped.observation.start, (0.25, -0.10))
        self.assertAlmostEqual(mapped.command.place[0], 0.35)
        self.assertEqual((mapped.command.lift, mapped.command.travel), (0.085, 0.5))
        with self.assertRaises(ValueError):
            generic_source(replace(raw, mapping=POLAR))
        # Full Translator requires evidence, even if command fields alone are usable.
        with self.assertRaisesRegex(ValueError, "no samples"):
            exp.translate(raw)

    def test_d_filters_c_without_reconstructing_commands(self):
        carry = exp.carry

        def missing_first(log):
            return None if log.id.endswith("-00") else carry(log)

        small = replace(PROFILE, splits={"source": (1, 2, exp.TRAIN), "target": (2, 1, exp.TRAIN)})
        with patch.object(exp, "carry", missing_first):
            demos, rows, _ = exp.collect(601, small)
        self.assertEqual(rows["A"], [])
        self.assertEqual(rows["B"], rows["C"])
        self.assertEqual(len(rows["C"]), 2)
        self.assertEqual(rows["D"], rows["C"][1:])
        self.assertEqual(demos[0]["transfer"]["reason"], "no_linked_carry")
        self.assertEqual([r.id for r in rows["E"]], [rows["D"][0].id])
        self.assertNotEqual(rows["D"][0].command, rows["E"][0].command)

    def test_only_exact_commands_on_the_same_scene_share_physics(self):
        scene = next(exp.scenes(601, "validation", PROFILE))
        cmd = exp.demonstrate(exp.TARGET, scene.observation)
        close = replace(cmd, travel=nextafter(cmd.travel, 10))
        models = [
            ({"seed": 601, "arm": arm, "budget": 0}, command)
            for arm, command in zip("BCE", (cmd, replace(cmd), close))
        ]
        with (
            patch.object(exp, "predict", side_effect=lambda model, obs: model),
            patch.object(exp, "execute", wraps=exp.execute) as execute,
        ):
            trials = exp._evaluate_scene(models, True, scene)
            self.assertEqual(execute.call_count, 2)
            self.assertEqual(trials[1]["reused_from"], {"arm": "B", "budget": 0})
            self.assertIsNone(trials[2]["reused_from"])
            exp._evaluate_scene(models, True, replace(scene, id="other", mass_kg=0.1))
            self.assertEqual(execute.call_count, 4)
            direct = exp._evaluate_scene(models, False, scene)
            self.assertEqual(execute.call_count, 7)
            for a, b in zip(trials, direct, strict=True):
                self.assertEqual({k: a[k] for k in b}, b)

    def test_expanded_thresholds_and_primary_baselines(self):
        trials = [
            dict(
                scene=i, condition=0, success=i < 90, reason="miss", duration_s=1,
                collision=False, dropped=False, below_recommended=False,
            )
            for i in range(100)
        ]
        self.assertTrue(exp.summarize(trials, PROFILE)["passes"])
        trials[-1]["dropped"] = True
        self.assertFalse(exp.summarize(trials, PROFILE)["passes"])
        trials[-1]["dropped"] = False
        trials[89]["success"] = False
        self.assertFalse(exp.summarize(trials, PROFILE)["passes"])
        self.assertTrue(exp.summarize(trials)["passes"])
        base = {"minutes": 1, "test_rate": 0.95}
        effect = {"minutes": 0.70, "test_rate": 0.90}
        self.assertTrue(exp.savings(effect, base, PROFILE)["passes"])
        self.assertFalse(exp.savings(dict(effect, minutes=0.71), base, PROFILE)["passes"])
        self.assertFalse(exp.savings(effect, dict(base, test_rate=0.96), PROFILE)["passes"])
        rows = [
            dict(
                seed=s, arm=a, budget=b, target_minutes=b / 10, rate=1, wilson95=[0.96, 1],
                violations=0, worst_rate=1, passes=b >= {"A": 5, "B": 5, "E": 3}.get(a, 0),
            )
            for s in PROFILE.seeds for a in PROFILE.arms for b in exp.BUDGETS
        ]
        choices = exp.select(rows, PROFILE)
        status, result = exp.report(choices, rows, PROFILE)
        self.assertEqual(status, "SUPPORTED_IN_SIMULATION")
        self.assertEqual(result[0]["savings_vs"]["C"]["reason"], "ZERO_BASELINE_TIME")
        last = next(r for r in rows if r["seed"] == 605 and r["arm"] == "B" and r["budget"] == 5)
        last["target_minutes"] = 0
        self.assertEqual(exp.report(choices, rows, PROFILE)[0], "INCONCLUSIVE")

    def test_opposite_disagreements_survive_equal_rates(self):
        trials = [
            dict(seed=601, arm=arm, budget=0, scene=i, success=(i == (arm == "E")))
            for arm in PROFILE.arms for i in (0, 1)
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pairs.csv"
            exp.export_pairs(path, trials)
            last = read_csv(path)[-1]
            self.assertEqual((last["left_only"], last["right_only"], last["delta_rate"]), ("1", "1", "0.0"))
            with self.assertRaisesRegex(ValueError, "unpaired"):
                exp.export_pairs(Path(tmp) / "bad.csv", trials[:-1])


class ExpandedOutputs(unittest.TestCase):
    def check_run(self, out, protocol):
        summary = json.loads((out / "summary.json").read_bytes())
        runtime = json.loads((out / "runtime.json").read_bytes())
        self.assertEqual(summary["profile"], "expanded")
        self.assertEqual(summary["scope"], "SIMULATION_ONLY")
        self.assertEqual(summary["physical_reuse"], "BLOCKED")
        self.assertIsNone(summary["costs"]["net_savings"])
        self.assertEqual(summary["criteria"]["min_rate"], 0.90)
        self.assertEqual(summary["criteria"]["min_savings_percent"], 30)
        self.assertEqual(summary["criteria"]["max_violations"], 0)
        self.assertEqual(summary["criteria"]["primary_baselines"], ["A", "B"])
        demos = records(out / "demonstrations.jsonl")
        self.assertEqual(len(demos), 32 * len(protocol.seeds))
        self.assertEqual(len({d["native"]["id"] for d in demos}), len(demos))
        self.assertTrue(all(d["interventions"] == 0 for d in demos))
        durations = {d["native"]["id"]: d["outcome"]["duration_s"] for d in demos}
        sources = {}
        for seed in protocol.seeds:
            pool = [d for d in demos if d["native"]["id"].startswith(f"{seed}-source-")]
            sources[seed] = {
                "A": [],
                "B": [d["native"]["id"] for d in pool],
                "C": [d["native"]["id"] for d in pool],
                "D": [d["native"]["id"] for d in pool if d["candidate"]],
                "E": [d["native"]["id"] for d in pool if d["transfer"]["command"]],
            }
        self.assertEqual(runtime["processing"]["translate_target"]["calls"], 20 * len(protocol.seeds))
        for stage in ("generic_source", "translate_source", "abstract", "transfer"):
            self.assertEqual(runtime["processing"][stage]["calls"], 12 * len(protocol.seeds))
        for arm, stats in runtime["training"].items():
            self.assertEqual(stats["calls"], (5 if arm == "A" else 6) * len(protocol.seeds))
            rows = sum(len(sources[s][arm]) + b for s in protocol.seeds for b in exp.BUDGETS)
            self.assertEqual(stats["training_rows"], rows)
            self.assertGreaterEqual(stats["wall_s"], 0)
            self.assertGreaterEqual(stats["cpu_s"], 0)
        curves = {}
        for split in ("validation", "test"):
            scenes = records(out / f"{split}_scenes.jsonl")
            trials = records(out / f"{split}_trials.jsonl")
            curves[split] = records(out / f"{split}_curves.jsonl")
            n = protocol.splits[split][1]
            self.assertEqual(len(scenes), n * len(protocol.seeds))
            self.assertEqual(Counter(t["scene"] for t in trials), {s["id"]: 30 for s in scenes})
            counts = summary["evaluation"][split]
            self.assertEqual(counts["trials"], len(trials))
            self.assertEqual(counts["interventions"], 0)
            self.assertEqual(counts["drops"], sum(t["dropped"] for t in trials))
            self.assertEqual(counts["collisions"], sum(t["collision"] for t in trials))
            self.assertGreater(counts["reused_rollouts"], 0)
            self.assertEqual(counts["executed"], counts["physics_rollouts"] + counts["reused_rollouts"])
            self.assertEqual(
                counts["physics_rollouts"],
                sum(t["duration_s"] > 0 and t["reused_from"] is None for t in trials),
            )
            groups = defaultdict(dict)
            for t in trials:
                groups[t["seed"], t["arm"], t["budget"]][t["scene"]] = t
                if origin := t["reused_from"]:
                    source = groups[t["seed"], origin["arm"], origin["budget"]][t["scene"]]
                    self.assertEqual(t, dict(source, arm=t["arm"], budget=t["budget"], reused_from=origin))
            for row in curves[split]:
                seed, arm, budget = row["seed"], row["arm"], row["budget"]
                group = groups[seed, arm, budget]
                self.assertEqual(len(group), n)
                self.assertTrue(all(s.startswith(f"{seed}-{split}-") for s in group))
                self.assertEqual(row["target_ids"], [f"{seed}-target-{i:02}" for i in range(budget)])
                minutes = sum(durations[i] for i in row["target_ids"]) / 60
                self.assertEqual(row["target_minutes"], round(minutes, 9))
                self.assertEqual(row["source_ids"], sources[seed][arm])
                self.assertEqual(row["successes"], sum(t["success"] for t in group.values()))
                severe = sum(t["collision"] or t["dropped"] for t in group.values())
                self.assertEqual(row["violations"], severe)
                self.assertEqual(row["passes"], row["successes"] / n >= 0.90 and severe == 0)
        selected = json.loads((out / "selection.json").read_bytes())
        self.assertEqual(selected, exp.select(curves["validation"], protocol))
        status, results = exp.report(selected, curves["test"], protocol)
        self.assertEqual((summary["status"], summary["results"]), (status, results))
        self.assertEqual(len(read_csv(out / "curves.csv")), len(protocol.seeds) * 60)
        pairs = read_csv(out / "test_pairs.csv")
        self.assertEqual(len(pairs), len(protocol.seeds) * 30)
        for pair in pairs:
            seed, budget = int(pair["seed"]), int(pair["budget"])
            left = groups[seed, pair["left"], budget]
            right = groups[seed, pair["right"], budget]
            self.assertEqual(left.keys(), right.keys())
            delta = [left[s]["success"] - right[s]["success"] for s in left]
            self.assertEqual(int(pair["n"]), len(delta))
            self.assertEqual(int(pair["left_only"]), delta.count(1))
            self.assertEqual(int(pair["right_only"]), delta.count(-1))
            self.assertEqual(float(pair["delta_rate"]), sum(delta) / len(delta))

    def test_cli_with_small_physics_run_freezes_before_test(self):
        protocol = small_profile()
        generate = exp.scenes
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "expanded"

            def guard(seed, split, profile):
                if split == "test":
                    self.assertEqual(len(json.loads((out / "selection.json").read_bytes())), 5)
                return generate(seed, split, profile)

            with (
                patch.dict(exp.PROFILES, expanded=protocol),
                patch.object(exp, "scenes", guard),
                patch.object(sys, "argv", ["transfer_v06", "run", str(out), "--profile", "expanded"]),
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(main(), 0)
            self.check_run(out, protocol)
            with self.assertRaises(FileExistsError):
                exp.run(out, "expanded")

    @unittest.skipUnless(os.environ.get("BROWN_EXPANDED_RUN"), "set BROWN_EXPANDED_RUN to audit a full run")
    def test_full_run_against_reference(self):
        out = Path(os.environ["BROWN_EXPANDED_RUN"])
        self.check_run(out, PROFILE)
        for file in ("curves.csv", "test_pairs.csv"):
            self.assertEqual(read_csv(out / file), read_csv(REFERENCE / file))
        self.assertEqual(
            json.loads((out / "summary.json").read_bytes()),
            json.loads((REFERENCE / "summary.json").read_bytes()),
        )
