import hashlib
import json
from pathlib import Path
import runpy
import ssl
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

import acquire_pose
import brown_download
import rangezip


class DownloadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_expired_certificate_is_not_bypassed(self):
        err = urllib.error.URLError(ssl.SSLCertVerificationError(1, "certificate has expired"))
        with patch("urllib.request.OpenerDirector.open", side_effect=err) as request:
            with self.assertRaisesRegex(RuntimeError, "certificate has expired"):
                acquire_pose.main(self.root)
            with self.assertRaisesRegex(RuntimeError, "certificate has expired"):
                rangezip.RangeFile().read(1)
            self.assertEqual(request.call_count, 2)

    def test_bad_pose_offline(self):
        (self.root / "tuwien_poses.zip").write_bytes(bytes(89431))
        with patch("urllib.request.urlopen") as request:
            with self.assertRaises(ValueError):
                acquire_pose.main(self.root, offline=True)
            request.assert_not_called()

    def test_native_offline(self):
        entry = dict(name="data/test.h5", compressed=3, uncompressed=3,
                     crc32="12345678", header_offset=4)
        ref = dict(entry, sha256=hashlib.sha256(b"abc").hexdigest())
        (self.root / "member_manifest.json").write_text(json.dumps({"entries":[ref]}))
        path = self.root / "test.h5"
        with patch.object(brown_download, "ROOT", self.root), patch("urllib.request.urlopen") as request:
            path.write_bytes(b"abc")
            rows, size, calls = rangezip.offline_members(self.root, [entry])
            self.assertEqual((rows[0]["sha256"], size, calls), (ref["sha256"], 0, 0))
            path.write_bytes(b"abd")
            with self.assertRaises(ValueError):
                rangezip.offline_members(self.root, [entry])
            request.assert_not_called()

    def test_failed_member_exits_nonzero(self):
        args = ["rangezip.py", str(self.root), "--select", str(brown_download.ROOT/"native_selection.json")]
        with patch("sys.argv", args), patch("zipfile.ZipFile") as archive:
            archive.return_value.__enter__.return_value.open.side_effect = OSError("lost connection")
            with self.assertRaises(SystemExit) as result:
                runpy.run_path(rangezip.__file__, run_name="__main__")
            self.assertTrue(result.exception.code)
            self.assertFalse((self.root/"member_manifest.json").exists())
