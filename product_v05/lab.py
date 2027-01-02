"""Offline Workbench integration. Only fixed protocols, no paths from the browser."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
import re
import subprocess
import sys
from threading import Lock, Thread
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "transfer_v06/reference"
RUN_ID = re.compile(r"[0-9]{8}T[0-9]{6}Z-[a-f0-9]{10}")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def read_json(path):
    return json.loads(path.read_bytes())


def describe_demo(raw):
    from transfer_v06.evidence import Command, Episode, Observation, Sample, carry, translate
    from transfer_v06.policy import transfer

    row = json.loads(raw)
    source = row["native"]
    if source["id"] != row["scene"]["id"]:
        raise ValueError("demonstration identity mismatch")
    episode = Episode(source["id"], source["mapping"], Observation(**source["observation"]),
                      Command(**source["command"]), tuple(Sample(**x) for x in source["samples"]))
    common = translate(episode)
    event = carry(common)
    decision = None
    if row["split"] == "source":
        decision = asdict(transfer(common, event))
        for key, value in (("candidate", asdict(event) if event else None), ("transfer", decision)):
            if json.loads(json.dumps(value)) != row[key]:
                raise ValueError("stored demonstration no longer matches " + key)
    return {
        "id": episode.id, "split": row["split"], "mapping": episode.mapping,
        "samples": source["samples"], "common": [asdict(r) for r in common.samples],
        "carry": asdict(event) if event else None, "decision": decision,
        "outcome": row["outcome"], "sha256": hashlib.sha256(raw).hexdigest(),
        "scope": "SIMULATION_ONLY", "physical_reuse": "BLOCKED",
    }


def summarize(folder):
    summary = read_json(folder/"summary.json")
    if (summary.get("schema") != "brown.transfer.v0.6" or summary.get("scope") != "SIMULATION_ONLY"
            or summary.get("physical_reuse") != "BLOCKED"):
        raise ValueError("invalid simulation report")
    if summary.get("status") == "STOPPED_PREFLIGHT" or not summary.get("results"):
        raise ValueError("preflight failed or incomplete experiment")
    with (folder/"curves.csv").open(encoding="utf-8", newline="") as f:
        curves = list(csv.DictReader(f))
    by_key = {(r["split"], int(r["seed"]), r["arm"], int(r["budget"])): r for r in curves}
    expected = {(split, seed, arm, budget)
                for split in ("validation", "test") for seed in summary["seeds"]
                for arm in summary.get("arms", ["A", "B", "E"]) for budget in summary["budgets"]}
    if len(curves) != len(expected) or set(by_key) != expected:
        raise ValueError("missing or duplicate experiment rows")
    if [r["seed"] for r in summary["results"]] != summary["seeds"]:
        raise ValueError("seed mismatch")
    for result in summary["results"]:
        if set(result["arms"]) != set(summary.get("arms", ["A", "B", "E"])):
            raise ValueError("arm mismatch")
        for arm, selected in result["arms"].items():
            if selected["budget"] is None:
                continue
            measured = by_key["test", result["seed"], arm, selected["budget"]]
            if (int(measured["n"]) != summary["splits"]["test"][1]
                    or float(measured["rate"]) != selected["test_rate"]
                    or int(measured["violations"]) != selected["test_violations"]):
                raise ValueError("selection/curve mismatch")
    return {"summary": summary, "runtime": read_json(folder/"runtime.json"), "curves": curves}


class Lab:
    def __init__(self, store):
        self.root = Path(store).resolve() / "experiments"
        self.lock = Lock()
        self.active = None

    def _folder(self, key):
        if key in ("reference", "expanded"):
            return REFERENCE if key == "reference" else REFERENCE / "expanded"
        if not RUN_ID.fullmatch(key):
            raise ValueError("unknown experiment")
        run = self.root/key
        if run.is_symlink() or not (run/"complete.json").is_file():
            raise ValueError("experiment unavailable")
        return run / "output"

    def status(self):
        with self.lock:
            files = sorted((d.name for d in self.root.glob("*") if RUN_ID.fullmatch(d.name)
                            and (d/"complete.json").is_file()), reverse=True)
            return {"job": dict(self.active) if self.active else None,
                    "runs": files + ["expanded", "reference"]}

    def start(self, profile):
        if profile not in ("legacy", "expanded"):
            raise ValueError("unknown profile")
        with self.lock:
            if self.active and self.active["state"] == "running":
                raise ValueError("an experiment is already running")
            key = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:10]
            run = self.root/key
            run.mkdir(exist_ok=False, parents=True)
            self.active = {"id": key, "profile": profile, "state": "running"}
            Thread(target=self._execute, args=(key, profile), daemon=True).start()
            return dict(self.active)

    def _execute(self, key, profile):
        run = self.root / key
        result = {"id": key, "profile": profile}
        try:
            with (run/"console.log").open("xb") as log:
                subprocess.run([sys.executable, "-E", "-s", "-B", "-m", "transfer_v06", "run",
                                str(run/"output"), "--profile", profile], cwd=ROOT,
                               stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                               env=dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1"),
                               check=True, timeout=3600)
            report = summarize(run/"output")
            if report["summary"].get("profile", "legacy") != profile:
                raise ValueError("unexpected profile")
            result["state"] = "complete"
            (run/"complete.json").write_text(json.dumps(result), encoding="utf-8")
        except Exception as exc:
            result.update(state="failed", error=type(exc).__name__ + ": check experiments/" + key + "/console.log")
        finally:
            with self.lock:
                self.active = result

    def _demos(self, key):
        folder = self._folder(key)
        if key in ("reference", "expanded"):
            return ROOT / "product_v05/demo/transfer.jsonl"
        return folder / "demonstrations.jsonl"

    def report(self, key):
        data = summarize(self._folder(key))
        with self._demos(key).open("rb") as f:
            data["examples"] = [json.loads(line)["native"]["id"] for line in f
                                if key not in ("reference", "expanded")
                                or int(json.loads(line)["native"]["id"].split("-")[0]) in data["summary"]["seeds"]]
        return data

    def demo(self, key, example):
        with self._demos(key).open("rb") as f:
            for line in f:
                if json.loads(line)["native"]["id"] == example:
                    if key in ("reference", "expanded") and int(example.split("-")[0]) not in read_json(self._folder(key)/"summary.json")["seeds"]:
                        break
                    return describe_demo(line.rstrip(b"\r\n"))
        raise ValueError("unknown example")

    def download(self, key):
        folder = self._folder(key)
        report = self.report(key)
        buf = io.BytesIO()
        hashes = {}
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as out:
            for name in ("summary.json", "curves.csv", "runtime.json", "test_pairs.csv", "selection.json",
                         "test_trials.jsonl", "validation_trials.jsonl", "test_scenes.jsonl",
                         "validation_scenes.jsonl", "test_curves.jsonl", "validation_curves.jsonl",
                         "demonstrations.jsonl"):
                if not (folder/name).is_file():
                    continue
                raw = (folder/name).read_bytes()
                hashes[name] = hashlib.sha256(raw).hexdigest()
                out.writestr(name, raw)
            if key in ("reference", "expanded"):
                raw = b"".join(line for line in self._demos(key).read_bytes().splitlines(keepends=True)
                               if json.loads(line)["native"]["id"] in report["examples"])
                out.writestr("examples.jsonl", raw)
                hashes["examples.jsonl"] = hashlib.sha256(raw).hexdigest()
            out.writestr("manifest.json", json.dumps({
                "run": key, "status": report["summary"]["status"], "scope": "SIMULATION_ONLY",
                "physical_reuse": "BLOCKED", "field_cost_savings": None, "sha256": hashes,
            }, indent=2))
        return buf.getvalue()
