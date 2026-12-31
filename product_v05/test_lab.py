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

    def test_http_access(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(Catalog(self.root)))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        for path in ("/lab", "/lab.js", "/lab.css", "/api/lab/report?id=expanded",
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
