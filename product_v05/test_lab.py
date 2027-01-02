import base64
import gzip
import hashlib
from io import BytesIO
import json
from pathlib import Path
import shutil
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from core import Catalog
import study
from lab import Lab, REFERENCE, describe_demo
from server import handler


class LabTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.lab = Lab(self.root)

    def test_references_and_manifest(self):
        for key, size in (("expanded", 300), ("reference", 108)):
            data = self.lab.report(key)
            self.assertEqual(len(data["curves"]), size)
            self.assertEqual(data["summary"]["status"], "INCONCLUSIVE")
            for row in data["summary"]["results"]:
                self.assertIsNone(row["savings_vs"]["B"]["percent"])
            with zipfile.ZipFile(BytesIO(self.lab.download(key))) as z:
                manifest = json.loads(z.read("manifest.json"))
                self.assertIsNone(manifest["field_cost_savings"])
                self.assertEqual(manifest["physical_reuse"], "BLOCKED")
                for path, digest in manifest["sha256"].items():
                    self.assertEqual(hashlib.sha256(z.read(path)).hexdigest(), digest)
                self.assertEqual(len(z.read("examples.jsonl").splitlines()), 2)

    def test_demo_replay_and_disagreement(self):
        for key in ("expanded", "reference"):
            for example in self.lab.report(key)["examples"]:
                d = self.lab.demo(key, example)
                self.assertEqual(len(d["samples"]), len(d["common"]))
                self.assertIsNotNone(d["carry"])
                if d["split"] == "source":
                    self.assertEqual(d["decision"]["status"], "SIMULATION_ONLY")
                else:
                    self.assertIsNone(d["decision"])
        with self.lab._demos("expanded").open("rb") as f:
            bad = json.loads(next(f))
        bad["candidate"]["first"] += 1
        with self.assertRaises(ValueError):
            describe_demo(json.dumps(bad).encode())

    def test_only_fixed_profiles_and_complete_runs(self):
        for name in ("../records", "", "/tmp", "20261231T000000Z-0123456789"):
            with self.assertRaises(ValueError):
                self.lab.report(name)
            with self.assertRaises(ValueError):
                self.lab.start(name)
        with patch("lab.Thread.start"):
            job = self.lab.start("expanded")
            with self.assertRaises(ValueError):
                self.lab.start("legacy")
            with self.assertRaises(ValueError):
                self.lab.report(job["id"])
        with patch("lab.subprocess.run", side_effect=OSError("fixture")):
            self.lab._execute(job["id"], "expanded")
        self.assertEqual(self.lab.status()["job"]["state"], "failed")
        self.assertNotIn(job["id"], self.lab.status()["runs"])
        with patch("lab.Thread.start"):
            job = self.lab.start("expanded")
        target = self.lab.root/job["id"]/"output"
        shutil.copytree(REFERENCE/"expanded", target)
        shutil.copyfile(self.lab._demos("expanded"), target/"demonstrations.jsonl")
        with patch("lab.subprocess.run"):
            self.lab._execute(job["id"], "expanded")
        self.assertEqual(self.lab.status()["job"]["state"], "complete")
        self.assertIn(job["id"], Lab(self.root).status()["runs"])
        (target/"curves.csv").write_text("split,seed,arm,budget\n")
        with self.assertRaises(ValueError):
            self.lab.report(job["id"])

    @staticmethod
    def rezip(raw, change=None, drop=(), add=None):
        """A report edited by someone who also fixes up the file hashes."""
        with zipfile.ZipFile(BytesIO(raw)) as z:
            files = {n: z.read(n) for n in z.namelist() if n not in drop}
        for name, edit in (change or {}).items():
            packed = name.endswith(".gz")
            data = edit(gzip.decompress(files[name]) if packed else files[name])
            files[name] = gzip.compress(data) if packed else data
        files.update(add or {})
        manifest = json.loads(files["manifest.json"])
        manifest["sha256"] = {n: hashlib.sha256(b).hexdigest() for n, b in files.items() if n != "manifest.json"}
        files["manifest.json"] = json.dumps(manifest).encode()
        out = BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in files.items():
                z.writestr(name, data)
        return out.getvalue()

    def test_study_reopens_and_traces_in_a_new_store(self):
        built_in = self.lab.report("adaptive")
        summary = built_in["summary"]
        self.assertEqual([summary[h]["verdict"] for h in ("hypothesis_1", "hypothesis_2")], ["NOT_SUPPORTED"]*2)
        self.assertFalse(summary["brown_specific_claim"])
        self.assertEqual(summary["cost_verdict"], "UNMEASURED_COST")
        raw = self.lab.download("adaptive")
        with zipfile.ZipFile(BytesIO(raw)) as z:
            manifest = json.loads(z.read("manifest.json"))
        self.assertEqual([r["level"] for r in manifest["levels"] if r["status"] == "NOT_RUN"], ["L3", "L4", "L5"])
        opened = self.lab.load_zip(raw)
        self.assertTrue(opened["added"])
        self.assertEqual(self.lab.load_zip(raw), {"id": opened["id"], "added": False})
        fresh = Lab(self.root)
        self.assertEqual(fresh.load_zip(fresh.download(opened["id"])), {"id": opened["id"], "added": False})
        self.assertEqual(fresh.status()["imported"], [opened["id"]])
        again = fresh.report(opened["id"])
        self.assertEqual(again, built_in)
        first = {}
        for seed in again["source"]:
            for log in seed["logs"]:
                first.setdefault(log["verdict"], log["record"])
        self.assertGreater(len(first), 1)
        for verdict, record in first.items():
            d = fresh.demo(opened["id"], record)
            self.assertEqual(d["decision"]["verdict"], verdict)
            self.assertEqual(d["sha256"], d["transition"]["sha256"])
            self.assertEqual(d["sha256"], d["decision"]["sha256"])
            used = {r["method"] for r in d["lessons"]}
            self.assertEqual("EP" in used, verdict in ("REUSABLE", "ADAPTABLE"))
            self.assertEqual(d["proposal"] is None, "EP" not in used)

    def test_trace_tolerates_rounding_only(self):
        data = study.load(study.REFERENCE)
        key, seen = next((k, v) for k, v in data["transitions"].items() if v["peak_acceleration"])
        for change, good in (({"peak_acceleration": seen["peak_acceleration"]+3.3e-14}, True),
                             ({"peak_acceleration": seen["peak_acceleration"]+1e-6}, False),
                             ({"peak_acceleration": None}, False), ({"peak_acceleration": float("nan")}, False),
                             ({"stages": seen["stages"] | {"carry": [seen["stages"]["carry"][0]+1, seen["stages"]["carry"][1]]}}, False),
                             ({"problems": ["cargo_unobserved"]}, False)):
            edited = data | {"transitions": data["transitions"] | {key: seen | change}}
            with self.subTest(change), patch("study.load", return_value=edited):
                if good:
                    self.assertEqual(study.example(study.REFERENCE, key)["id"], key)
                else:
                    with self.assertRaises(ValueError):
                        study.example(study.REFERENCE, key)

    def test_study_scene_comparison_keeps_failures(self):
        d = self.lab.scenes("adaptive", 701, 0, "PH")
        self.assertEqual(sum(d["count"].values()), 104)
        self.assertEqual(d["count"]["both"]+d["count"]["only_EP"], 92)
        self.assertEqual(len(d["scenes"]), 104-d["count"]["both"])
        for args in (("adaptive", 701, 3, "PH"), ("adaptive", 1, 0, "PH"), ("adaptive", 701, 0, "EP"), ("expanded", 601, 0, "A")):
            with self.assertRaises(ValueError):
                self.lab.scenes(*args)

    def test_changed_reports_are_refused(self):
        raw = self.lab.download("adaptive")

        def flip(data):
            lines = data.splitlines()
            at = next(i for i, x in enumerate(lines) if json.loads(x)["split"] == "test" and not json.loads(x)["success"])
            lines[at] = json.dumps(json.loads(lines[at]) | {"success": True, "reason": "success"}).encode()
            return b"\n".join(lines)+b"\n"

        def nudge(data):
            lines = data.splitlines()
            row = json.loads(lines[0])
            row["tool"][5][0] += 0.01
            return b"\n".join([json.dumps(row).encode(), *lines[1:]])+b"\n"
        supported = {"summary.json": lambda b: b.replace(b'"NOT_SUPPORTED"', b'"SUPPORTED_IN_SIMULATION"')}
        bad = {
            "verdict": self.rezip(raw, supported),
            "scene": self.rezip(raw, {"runs.jsonl.gz": flip}),
            "log": self.rezip(raw, {"logs.jsonl.gz": nudge}),
            "missing": self.rezip(raw, drop=("decisions.jsonl.gz",)),
            "extra": self.rezip(raw, add={"../escape.txt": b"x"}),
            "not json": self.rezip(raw, {"summary.json": lambda b: b"[]"}),
            "truncated": raw[:len(raw)//2], "empty": b"",
        }
        with zipfile.ZipFile(BytesIO(raw)) as z:
            out = BytesIO()
            with zipfile.ZipFile(out, "w") as other:
                for n in z.namelist():
                    other.writestr(n, z.read(n)+(b" " if n == "curves.csv" else b""))
        bad["hash"] = out.getvalue()
        for name, data in bad.items():
            with self.subTest(name), self.assertRaises(ValueError):
                self.lab.load_zip(data)
        self.assertEqual(self.lab.status()["imported"], [])
        self.assertEqual(list(self.lab.root.glob("*")), [])

    def test_older_reports_reopen(self):
        for key in ("expanded", "reference"):
            opened = self.lab.load_zip(self.lab.download(key))["id"]
            before, after = self.lab.report(key), self.lab.report(opened)
            self.assertEqual(after, before)
            for example in after["examples"]:
                self.assertEqual(self.lab.demo(opened, example), self.lab.demo(key, example))

    def test_alignment_evidence(self):
        for cell in study.alignment_index()["cells"]:
            for normal in (True, False):
                d = study.alignment(cell["group"], cell["format"], normal, 0)
                self.assertEqual(d["scope"], "SYNTHETIC_ONLY")
                if normal:
                    self.assertTrue(d["accepted"])
                    self.assertLessEqual(d["bounds"]["position_mm"], 1000*d["limits"]["position_m"])
        with self.assertRaises(ValueError):
            study.alignment("coordinates", "unknown", True, 0)

    def test_study_runs_as_a_job(self):
        with patch("lab.Thread.start"):
            job = self.lab.start("adaptive")
        output = self.lab.root/job["id"]/"output"
        with patch("lab.subprocess.run", side_effect=lambda *_, **__: shutil.copytree(study.REFERENCE, output)) as run:
            self.lab._execute(job["id"], "adaptive")
        self.assertEqual(run.call_args.args[0][-3:], ["transfer_v06", "transfer", str(output)])
        self.assertEqual(self.lab.status()["job"]["state"], "complete")
        self.assertEqual(self.lab.report(job["id"])["summary"], self.lab.report("adaptive")["summary"])
        self.assertEqual(self.lab.status()["imported"], [])

    def test_http_access(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(Catalog(self.root)))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        for path in ("/lab", "/lab.js", "/study.js", "/lab.css", "/api/lab/report?id=expanded",
                     "/api/lab/report?id=adaptive", "/api/lab/example?id=adaptive&example=701-11-00",
                     "/api/lab/scenes?id=adaptive&seed=701&budget=0&baseline=PH",
                     "/api/lab/alignment?group=clock&format=rpp.cm.s&expected=refuse",
                     "/api/lab/example?id=expanded&example=601-source-00",
                     "/api/lab/status", "/api/lab/download?id=reference"):
            with urllib.request.urlopen(base+path, timeout=10) as response:
                self.assertEqual(response.status, 200)
                self.assertIn("script-src 'self'", response.headers["Content-Security-Policy"])
        for origin, payload, status in (("https://example.org", {"profile":"expanded"}, 403),
                                        (base, {"profile":"legacy", "out":"custom"}, 400)):
            req = urllib.request.Request(base+"/api/lab/start", data=json.dumps(payload).encode(),
                                         headers={"Origin":origin, "Content-Type":"application/json"})
            with self.assertRaises(urllib.error.HTTPError) as exc:
                urllib.request.urlopen(req, timeout=5)
            self.assertEqual(exc.exception.code, status)
        for data, status in ((self.lab.download("reference"), 201), (b"not a report", 400)):
            req = urllib.request.Request(base+"/api/lab/import", data=json.dumps({"data": base64.b64encode(data).decode()}).encode(),
                                         headers={"Origin": base, "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=10) as response:
                    self.assertEqual(response.status, status)
            except urllib.error.HTTPError as exc:
                self.assertEqual(exc.code, status)
