"""Collect distinct scene/command pairs from completed runs for replay on other machines."""
import gzip
import json
import sys
from pathlib import Path

out, *runs = map(Path, sys.argv[1:])
LIMIT = {"expanded": {(601, "E", 0), (605, "B", 10)}}  # curves that changed in the Linux report
seen = set()
with gzip.GzipFile(out, "wb", mtime=0) as g:
    for run in runs:
        profile = json.loads((run / "summary.json").read_bytes()).get("profile", "legacy")
        for split in ("validation", "test"):
            scenes = {}
            for line in (run / f"{split}_scenes.jsonl").open(encoding="utf-8"):
                s = json.loads(line)
                scenes[s["id"]] = s
            for line in (run / f"{split}_trials.jsonl").open(encoding="utf-8"):
                t = json.loads(line)
                key = (t["seed"], t["arm"], t["budget"])
                same = (t["scene"], json.dumps(t["command"]))
                if t["duration_s"] <= 0 or same in seen or key not in LIMIT.get(profile, {key}):
                    continue
                seen.add(same)
                g.write((json.dumps(dict(key=[profile, *key, t["scene"]], scene=scenes[t["scene"]], command=t["command"])) + "\n").encode())
print(len(seen), out.stat().st_size)
