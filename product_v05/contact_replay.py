"""Pinned v0.3 replay for inspection. Never provides command supervision."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "brown-project.contact-experience.v0.3"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@lru_cache(maxsize=1)
def version():
    h = hashlib.sha256()
    for path in (Path(__file__), ROOT / "contact_v03/contact.py",
                 ROOT / "contact_v03/source_manifest.json"):
        h.update(path.read_text(encoding="utf-8").encode())
    return "brown.contact.inspection." + h.hexdigest()


@lru_cache(maxsize=1)
def pinned_files():
    rows = json.loads((ROOT / "contact_v03/source_manifest.json").read_bytes())
    return {(s["dataset"], s["path"]): s["sha256"] for s in rows if s["status"] == "acquired"}


def piper(path, rel, digest):
    from contact_v03.contact import PIPER, INDEX, matrix, clock

    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Piper source hash mismatch")
    import io
    df = pq.read_table(io.BytesIO(raw), columns=list(PIPER) + INDEX + ["next.done"]).to_pandas()
    clock(df.timestamp, df.frame_index, df["index"])
    if df.episode_index.nunique() != 1:
        raise ValueError("mixed Piper episode")
    t = df.timestamp.to_numpy(float)
    a = {"time_s": t-t[0], "source_global_index": df["index"].to_numpy(np.int64),
         "source_terminal": df["next.done"].to_numpy(bool)}
    channels = {}
    for key, (width, role, unit) in PIPER.items():
        v = matrix(df, key, width)
        a[key+"__value"] = v
        a[key+"__valid"] = np.isfinite(v)
        channels[key] = dict(width=width, role=role, unit=unit, frame="source_native_unregistered")
    return dict(schema=SCHEMA, source_path=rel, source_sha256=digest, channels=channels,
                outcome="unknown", contact_truth="unknown", skill_transfer="unverified"), a


def replay(m, arrays, root, cache, normalize):
    """Cache only inside one ingest invocation, never trust an uploaded proof."""
    from contact_v03.contact import replay_reassemble

    dataset = {"REASSEMBLE": "reassemble", "Piper insertion": "piper"}.get(m["dataset"])
    rel = m["source_path"]
    digest = pinned_files().get((dataset, rel))
    if not digest or m.get("source_sha256") != digest:
        raise ValueError("contact source not in pinned manifest")
    root = Path(root).resolve()
    path = (root / rel).resolve()
    if not path.is_relative_to(root):
        raise ValueError("contact source outside root")
    if dataset == "reassemble":
        if path not in cache:
            cache[path] = {j["source"]["id"]: (j, a)
                           for j, a, _, _ in replay_reassemble(root, shard=rel)}
        pair = cache[path].get(m["source_episode"])
        if not pair:
            raise ValueError("contact prefix absent from source replay")
    else:
        pair = piper(path, rel, digest)
    expected, values = normalize(*pair)
    for key, value in expected.items():
        if key != "source_integrity" and json.dumps(value, sort_keys=True) != json.dumps(m.get(key), sort_keys=True):
            raise ValueError("contact replay metadata mismatch: " + key)
    if set(arrays) != set(values):
        raise ValueError("contact replay keys mismatch")
    for key, v in values.items():
        w = np.asarray(arrays[key])
        if w.dtype != v.dtype or not np.array_equal(w, v, equal_nan=True):
            raise ValueError("contact replay value mismatch: " + key)
