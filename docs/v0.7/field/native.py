"""How often does an original robot log break off during a demonstration?

    python docs/v0.7/field/native.py OUT_DIR

Written after `measure.py` found one 683 ms hole in the tool-pose stream of one of the two
original REASSEMBLE recordings. Two recordings cannot tell a rare fault from a common one, so
this opens eight more. Each is fetched from the published archive by verified range requests,
checked against its ZIP CRC, read and deleted. Only the numbers below are kept.

Rules, fixed before any of the eight was fetched:

    sample          eight names drawn with seed 0 from the 147 recordings not opened before,
                    including those the authors list as faulty
    demonstration   one annotated segment, except "No action."
    gap             inside a segment, two neighbouring samples of the tool pose or of the joint
                    positions are more than 60 ms apart
    clock, lost     same definitions as in `measure.py`, for the same two streams

The share used for the main study is pooled over the 128 NAD demonstrations and the segments
of these eight recordings. The two recordings that raised the question are reported but not
counted. The threshold stays 1/32. If a gap is added, its lengths are drawn from the gaps
found here and it is placed in the stream or streams in which it was found.
"""

import hashlib
import io
import json
import random
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import h5py
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from observability_v04 import rangezip  # noqa: E402

SEEN = ("2025-01-09-19-14-15", "2025-01-13-19-04-46")
SAMPLE, SEED, GAP_S = 8, 0, 0.060
BLOCK = 16 * 1024 * 1024  # one range request; the archive allows 1000 requests per window
STREAMS = ("pose", "joint_positions")


def text(value):
    return value.decode() if isinstance(value, bytes) else str(value)


def read(path):
    with h5py.File(path, "r") as f:
        streams = {n: (np.asarray(f["timestamps"][n], float), np.asarray(f["robot_state"][n], float)) for n in STREAMS}
        segments = [(text(s["text"][()]), float(s["start"][()]), float(s["end"][()]))
                    for s in (f["segments_info"][k] for k in sorted(f["segments_info"], key=int))]
    out = {"duration_s": round(float(streams["pose"][0][-1] - streams["pose"][0][0]), 2), "streams": {}, "segments": []}
    for name, (time, x) in streams.items():
        step = np.diff(time)
        out["streams"][name] = {"samples": len(time), "median_step_ms": round(1000 * float(np.median(step)), 3),
                                "gaps_ms": np.round(1000 * step[step > GAP_S], 1).tolist(),
                                "clock_faults": int((~(step > 0)).sum()), "lost_cells": int((~np.isfinite(x)).sum())}
    for label, start, end in segments:
        row = {"text": label, "counts": label != "No action.", "duration_s": round(end - start, 3), "gaps": {}}
        for name, (time, _) in streams.items():
            i = np.flatnonzero((np.diff(time) > GAP_S) & (time[:-1] < end) & (time[1:] > start))
            row["gaps"][name] = [[round(float(time[k] - start), 3), round(1000 * float(time[k + 1] - time[k]), 1)] for k in i]
        out["segments"].append(row)
    return out


def fetch(entry, folder):
    name = Path(entry["name"]).stem
    done, tmp = folder / f"{name}.json", folder / f"{name}.h5"
    if not done.exists():
        remote = rangezip.RangeFile(cap=entry["compressed"] + 4 * BLOCK)
        digest = hashlib.sha256()
        try:
            # Reading a member to its end makes zipfile verify its CRC.
            with zipfile.ZipFile(io.BufferedReader(remote, BLOCK)) as z, z.open(entry["name"]) as src, tmp.open("wb") as f:
                while block := src.read(8 * 1024 * 1024):
                    digest.update(block)
                    f.write(block)
            row = {"recording": name, "compressed": entry["compressed"], "crc32": entry["crc32"],
                   "sha256": digest.hexdigest(), **read(tmp)}
        finally:
            tmp.unlink(missing_ok=True)
        done.write_text(json.dumps(row, indent=1, allow_nan=False) + "\n", encoding="utf-8", newline="\n")
        print("done", name, flush=True)
    return json.loads(done.read_text(encoding="utf-8"))


def main(out):
    folder = Path(out)
    folder.mkdir(parents=True, exist_ok=True)
    entries = {Path(e["name"]).stem: e for e in rangezip.index()[0]}
    names = random.Random(SEED).sample(sorted(set(entries) - set(SEEN)), SAMPLE)
    print(len(entries), "recordings;", names, round(sum(entries[n]["compressed"] for n in names) / 1e9, 2), "GB", flush=True)
    with ThreadPoolExecutor(3) as pool:
        rows = list(pool.map(lambda n: fetch(entries[n], folder), names))
    counted = [s for r in rows for s in r["segments"] if s["counts"]]
    hit = [s for s in counted if any(s["gaps"].values())]
    print("demonstrations", len(counted), "with a gap", len(hit), {n: sum(bool(s["gaps"][n]) for s in hit) for n in STREAMS})
    for r in rows:
        print(r["recording"], r["duration_s"], sum(s["counts"] for s in r["segments"]),
              sum(s["counts"] and any(s["gaps"].values()) for s in r["segments"]), r["streams"])


if __name__ == "__main__":
    main(*sys.argv[1:])
