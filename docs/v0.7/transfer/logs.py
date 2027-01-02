"""Restore the source logs behind the published main study, so each decision can be traced.

    python docs/v0.7/transfer/logs.py RESULT_DIR

The study stored the SHA-256 of every source log but not the log. Demonstrations are
deterministic, so the logs are generated again and kept only if all hashes match. Nothing is
trained, evaluated or decided here, and no result file is touched.
"""

import gzip
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from transfer_v06 import items as t  # noqa: E402
from transfer_v06 import transfer_study as s  # noqa: E402
from transfer_v06.arms import SIX  # noqa: E402


def restore(seed):
    source = t.demonstrations(seed, SIX, t.SOURCE, s.SOURCES, rushed=t.RUSHED)
    return [{"seed": seed, "sha256": log.digest(), **asdict(log)} for log in s.source_logs(seed, source, t.frictions(seed))]


def main(folder):
    folder = Path(folder)
    with gzip.open(folder / "transitions.jsonl.gz", "rt", encoding="utf-8") as f:
        wanted = [(r["seed"], r["record"], r["sha256"]) for r in map(json.loads, f)]
    with ProcessPoolExecutor(5) as pool:
        logs = [r for part in pool.map(restore, sorted({w[0] for w in wanted})) for r in part]
    if [(r["seed"], r["id"], r["sha256"]) for r in logs] != wanted:
        raise SystemExit("the restored logs differ from the logs used in the study; nothing written")
    raw = "".join(json.dumps(r, separators=(",", ":"), allow_nan=False) + "\n" for r in logs).encode()
    with (folder / "logs.jsonl.gz").open("xb") as f:
        f.write(gzip.compress(raw, mtime=0))
    print(len(logs), "logs match;", len(raw), "bytes,", (folder / "logs.jsonl.gz").stat().st_size, "compressed")


if __name__ == "__main__":
    main(*sys.argv[1:])
