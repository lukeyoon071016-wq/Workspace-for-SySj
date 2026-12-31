"""v0.5.2: storage fault injection and real, pinned contact mutations."""
import copy
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
import core
from test_properties import generated


class Stability(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = self.root / "store"
        self.catalog = core.Catalog(self.store)

    def test_C03_no_clobber_even_on_publication_race(self):
        i, _ = self.catalog.register(*generated(0))
        for name in ("raw.csv", "existing.zip", "source.npz", "notes"):
            path = self.root / name
            path.write_bytes(b"original")
            with self.assertRaises(ValueError):
                core.export(self.catalog, [i], path)
            self.assertEqual(path.read_bytes(), b"original")
        publish = core.publish_new

        def race(tmp, dest):
            dest.write_bytes(b"published first")
            publish(tmp, dest)

        path = self.root / "new.zip"
        with patch.object(core, "publish_new", race), self.assertRaises(ValueError):
            core.export(self.catalog, [i], path)
        self.assertEqual(path.read_bytes(), b"published first")

    def test_C06_candidate_row_and_time_provenance(self):
        m, a = generated(10)
        c = dict(start_sample=0, end_sample=1, source_rows=a["source_row"][:2].tolist())
        m["candidates"] = [c]
        core.validate(m, a)
        for key, value in (("start_sample", True), ("end_sample", 1.0), ("start_s", "0"),
                           ("source_rows", [-1, 0]), ("duration_s", 1e8), ("validity", None),
                           ("executable", 0), ("validity", {"executable": "false"})):
            with self.subTest(key=key), self.assertRaises(ValueError):
                core.validate(dict(m, candidates=[dict(c, **{key: value})]), a)

    def test_C09_C17_schema(self):
        for key in ("x", r"\u0078"):
            with self.assertRaisesRegex(ValueError, "duplicate"):
                core.strict_json('{"a":[{"x":1,"'+key+'":2}]}')
        m, a = generated(0, 3, 1)
        for fields in ("x", [False], [{}], [""]):
            m["channels"]["observed"]["fields"] = fields
            with self.assertRaises(ValueError):
                self.catalog.register(m, a)

    def test_C18_failed_commit_and_write(self):
        # A deferred FK violation occurs at COMMIT, after publishing the file.
        with self.catalog.db() as db:
            db.execute("CREATE TABLE bad(id TEXT REFERENCES records(id) DEFERRABLE INITIALLY DEFERRED)")
            db.execute("CREATE TRIGGER inject AFTER INSERT ON records BEGIN INSERT INTO bad VALUES('not-present'); END")
        connect = sqlite3.connect

        def enforce(*args, **kwargs):
            db = connect(*args, **kwargs)
            db.execute("PRAGMA foreign_keys=ON")
            return db

        with patch.object(sqlite3, "connect", enforce), self.assertRaises(sqlite3.IntegrityError):
            self.catalog.register(*generated(0))
        with patch.object(core.os, "fsync", side_effect=OSError("write failed")), self.assertRaises(OSError):
            self.catalog.register(*generated(0))
        self.assertEqual(self.catalog.list(), [])
        self.assertFalse(list((self.store/"records").iterdir()))

    def test_C18_recover_interrupted_publication_without_deleting_bytes(self):
        i, _ = self.catalog.register(*generated(1))
        folder = self.store / "records"
        for name in (("a"*32)+".npz", ".brown-abc123.pending", "unrelated.npz"):
            (folder/name).write_bytes(name.encode())
        recovered = core.Catalog(self.store)
        self.assertEqual(len(recovered.recovered), 2)
        for p in recovered.recovered:
            self.assertEqual(p.read_bytes(), p.name.encode())
        self.assertTrue((folder/"unrelated.npz").exists())
        self.assertEqual(core.Catalog(self.store).recovered, [])
        recovered.get(i, True)

    def test_C10_quarantine_without_original(self):
        m, a = generated(2)
        m.update(source_schema=core.contact_replay.SCHEMA, scope="episode", dataset="Piper insertion",
                 truth=dict(physical_reuse="blocked", contact_truth="unknown", object_state="unknown"))
        i, _ = self.catalog.register(dict(m, contact_replay="matched", evidence_level="PHYSICAL_VALIDATED"), a)
        self.assertEqual(self.catalog.get(i)[0]["contact_replay"], "quarantined")
        with self.assertRaisesRegex(ValueError, "quarantined"):
            core.export(self.catalog, [i], self.root/"unverified.zip")

    @unittest.skipUnless(os.getenv("BROWN_CONTACT_RAW") and os.getenv("BROWN_CONTACT_NORMALIZED"),
                         "pinned v0.3 corpus unavailable")
    def test_C10_actual_contact_replay(self):
        for directory, dataset in (("segments", "reassemble"), ("piper", "piper")):
            root = Path(os.environ["BROWN_CONTACT_RAW"]) / dataset
            p = sorted((Path(os.environ["BROWN_CONTACT_NORMALIZED"])/directory).glob("*.json"))[0]
            j = json.loads(p.read_bytes())
            a = core.checked_npz(p.with_suffix(".npz").read_bytes())
            m, v = core.normalize_pair(j, a, source_root=root)
            cache = {}
            i, _ = self.catalog._register(m, v, source_root=root, contact_cache=cache)
            q = self.catalog.get(i)[0]
            self.assertEqual(q["contact_replay"], "matched")
            self.assertEqual(q["qualification"]["qualification"], "inspection_only")
            core.export(self.catalog, [i], self.root / (dataset+".zip"))
            for case in (["truth", "force", "label", "candidate", "rows"] if directory == "segments" else ["truth", "effort"]):
                jj, aa = copy.deepcopy((j, a))
                if case == "truth": jj["contact_truth"] = "verified_contact"
                if case == "force": aa["observation.force.base__value"][0, 0] += 1
                if case == "effort": aa["observation.effort__value"][0, 0] += 1
                if case == "label": jj["source"]["label"] ^= 1
                if case == "candidate": jj["candidates"][0]["state"] += 1
                if case == "rows": jj["candidates"][0]["source_global_rows"] = [-1, -1]
                with self.subTest(dataset=dataset, case=case), self.assertRaisesRegex(ValueError, "contact|lineage"):
                    mm, vv = core.normalize_pair(jj, aa, source_root=root)
                    self.catalog._register(mm, vv, source_root=root, contact_cache=cache)
