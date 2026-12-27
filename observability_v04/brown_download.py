"""Verified TU Wien downloads and offline cache checks for Brown v0.4."""
import hashlib
import json
from pathlib import Path
import ssl
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent


def open_verified(request, timeout):
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except (urllib.error.URLError, ssl.SSLCertVerificationError) as exc:
        reason = getattr(exc, "reason", exc)
        if not isinstance(reason, ssl.SSLCertVerificationError):
            raise
        detail = getattr(reason, "verify_message", None) or str(reason)
        raise RuntimeError(
            f"researchdata.tuwien.ac.at TLS verification failed ({detail}). "
            "Check system date/time, trusted CAs and network proxy. "
            "Use --offline with previously verified files."
        ) from exc


def check_pose(data):
    evidence = json.loads((ROOT / "source_evidence.json").read_text(encoding="utf-8"))
    expected = evidence["poses_archive"]["archive_sha256"]
    if len(data) != 89431 or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("poses.zip size or SHA-256 mismatch")


def check_native(path, entry, digest=None):
    manifest = json.loads((ROOT / "member_manifest.json").read_text(encoding="utf-8"))
    reference = next((row for row in manifest["entries"] if row["name"] == entry["name"]), None)
    if reference is None:
        if digest is None:
            raise ValueError("offline mode requires a pinned recording")
        return digest
    if any(entry[key] != reference[key] for key in
           ("compressed", "uncompressed", "crc32", "header_offset")):
        raise ValueError("native selection differs from pinned recording")
    if path.stat().st_size != reference["uncompressed"]:
        raise ValueError("native size mismatch")
    if digest is None:
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != reference["sha256"]:
        raise ValueError("native SHA-256 mismatch")
    return digest
