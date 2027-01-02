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
import tempfile
from threading import Lock, Thread
import uuid
import zipfile
import zlib

import study

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "transfer_v06/reference"
BUILT_IN = {"adaptive": study.REFERENCE, "expanded": REFERENCE/"expanded", "reference": REFERENCE}
COMMANDS = {"legacy": ("run", "--profile", "legacy"), "expanded": ("run", "--profile", "expanded"),
            "adaptive": ("transfer",)}
HOURS = {"adaptive": 8}
V06_FILES = ("summary.json", "curves.csv", "runtime.json", "test_pairs.csv", "selection.json",
             "test_trials.jsonl", "validation_trials.jsonl", "test_scenes.jsonl",
             "validation_scenes.jsonl", "test_curves.jsonl", "validation_curves.jsonl",
             "demonstrations.jsonl", "examples.jsonl")
# A ZIP entry cannot be called manifest.json twice, so the study's own manifest travels renamed.
STUDY_MANIFEST = "study_manifest.json"
TOTAL_CAP = 96*1024*1024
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


def is_study(folder):
    return read_json(folder/"summary.json").get("schema") == study.SCHEMA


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
        if key in BUILT_IN:
            return BUILT_IN[key]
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
            imported = [k for k in files if read_json(self.root/k/"complete.json").get("imported")]
            return {"job": dict(self.active) if self.active else None,
                    "runs": files + list(BUILT_IN), "imported": imported}

    def start(self, profile):
        if profile not in COMMANDS:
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
                command, *options = COMMANDS[profile]
                subprocess.run([sys.executable, "-E", "-s", "-B", "-m", "transfer_v06", command,
                                str(run/"output"), *options], cwd=ROOT,
                               stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                               env=dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1"),
                               check=True, timeout=3600*HOURS.get(profile, 1))
            if is_study(run/"output"):
                found = "adaptive" if study.load(run/"output") else None
            else:
                found = summarize(run/"output")["summary"].get("profile", "legacy")
            if found != profile:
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
        # A report downloaded from a built-in result carries two examples instead of every demonstration.
        full = folder / "demonstrations.jsonl"
        return full if full.is_file() else folder / "examples.jsonl"

    def report(self, key):
        if is_study(self._folder(key)):
            return study.report(self._folder(key))
        data = summarize(self._folder(key))
        with self._demos(key).open("rb") as f:
            data["examples"] = [json.loads(line)["native"]["id"] for line in f
                                if key not in ("reference", "expanded")
                                or int(json.loads(line)["native"]["id"].split("-")[0]) in data["summary"]["seeds"]]
        return data

    def scenes(self, key, seed, budget, baseline):
        if not is_study(self._folder(key)):
            raise ValueError("this report has no scene comparison")
        return study.scenes(self._folder(key), seed, budget, baseline)

    def demo(self, key, example):
        if is_study(self._folder(key)):
            return study.example(self._folder(key), example)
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
        names = V06_FILES
        if report.get("kind") == "study":
            names = (*study.FILES, *(study.ledger_path(folder, n).name for n in study.LEDGERS))
        buf = io.BytesIO()
        hashes = {}
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as out:
            for name in names:
                if not (folder/name).is_file():
                    continue
                raw = (folder/name).read_bytes()
                name = STUDY_MANIFEST if name == "manifest.json" else name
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
                **({"levels": report["levels"]} if "levels" in report else {}),
            }, indent=2))
        return buf.getvalue()

    def load_zip(self, raw):
        """Open a downloaded report in this store. Same content, same entry."""
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                files = self._members(z)
        except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, zlib.error) as exc:
            raise ValueError("not a readable report ZIP") from exc
        # The ZIP itself differs on every download (entry times), its files do not.
        content = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
        digest = hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
        for run in self.root.glob("*-" + digest[:10]):
            if (run/"complete.json").is_file() and read_json(run/"complete.json").get("sha256") == digest:
                return {"id": run.name, "added": False}
        key = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + digest[:10]
        self.root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".import-", dir=self.root) as tmp:
            output = Path(tmp)/"run"/"output"
            output.mkdir(parents=True)
            for name, data in files.items():
                (output/name).write_bytes(data)
            try:
                self._check(output)
            except (KeyError, IndexError, TypeError, AttributeError, OSError) as exc:
                raise ValueError("incomplete or malformed report: " + type(exc).__name__) from exc
            (output.parent/"complete.json").write_text(json.dumps(
                {"id": key, "state": "complete", "imported": True, "sha256": digest}), encoding="utf-8")
            output.parent.rename(self.root/key)
        return {"id": key, "added": True}

    @staticmethod
    def _check(output):
        if is_study(output):
            study.load(output)
            return
        summarize(output)
        demos = output/"demonstrations.jsonl"
        with (demos if demos.is_file() else output/"examples.jsonl").open("rb") as f:
            for line in f:
                describe_demo(line.rstrip(b"\r\n"))

    @staticmethod
    def _members(z):
        """Every member named, sized and hashed by the report's own manifest; nothing else."""
        infos = z.infolist()
        names = [i.filename for i in infos]
        allowed = {*V06_FILES, *study.FILES, STUDY_MANIFEST, "manifest.json",
                   *(n + end for n in study.LEDGERS for end in (".jsonl", ".jsonl.gz"))}
        if len(set(names)) != len(names) or not set(names) <= allowed or "manifest.json" not in names:
            raise ValueError("not a Brown experiment report")
        if any(i.file_size > study.MEMBER_CAP for i in infos) or sum(i.file_size for i in infos) > TOTAL_CAP:
            raise ValueError("report too large")
        manifest = json.loads(z.read("manifest.json"))
        if not isinstance(manifest, dict) or not isinstance(manifest.get("sha256"), dict):
            raise ValueError("invalid report manifest")
        if manifest.get("scope") != "SIMULATION_ONLY" or manifest.get("physical_reuse") != "BLOCKED":
            raise ValueError("not a simulation-only report")
        if set(manifest["sha256"]) != set(names) - {"manifest.json"}:
            raise ValueError("manifest does not list every file")
        files = {}
        for name, expected in manifest["sha256"].items():
            data = z.read(name)
            if hashlib.sha256(data).hexdigest() != expected:
                raise ValueError("changed report file: " + name)
            files["manifest.json" if name == STUDY_MANIFEST else name] = data
        if "summary.json" not in files:
            raise ValueError("report has no summary")
        return files
