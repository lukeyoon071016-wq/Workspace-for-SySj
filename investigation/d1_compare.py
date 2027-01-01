"""Compare probe folders with a baseline: demonstrations, commands, then outcomes."""
import json
import sys
from pathlib import Path


def rows(path):
    with path.open(encoding="utf-8") as f:
        return [json.loads(x) for x in f]


def flat(v):
    if isinstance(v, dict):
        v = list(v.values())
    if isinstance(v, (list, tuple)):
        return [y for x in v for y in flat(x)]
    return [v]


def compare(base, other):
    env = json.loads((other / "environment.json").read_bytes())
    blas = [(b["architecture"], b["version"]) for b in env["blas"] if b["architecture"]]
    print(f"\n## {other.name}: {env['cpu']} | {env['os'][:28]} | scipy {env['scipy']} | {blas} | {env['settings']}")
    if (base / "replay.jsonl").exists() and (other / "replay.jsonl").exists():
        a, b = rows(base / "replay.jsonl"), rows(other / "replay.jsonl")
        print(f"  replay, same commands: n={len(a)} controls differ {sum(x['controls'] != y['controls'] for x, y in zip(a, b))},"
              f" sensors differ {sum(x['sensors'] != y['sensors'] for x, y in zip(a, b))},"
              f" verdict differs {[(x['key'], x['reason'], y['reason']) for x, y in zip(a, b) if x['reason'] != y['reason']]}")
    for profile in ("legacy", "expanded"):
        p, q = base / profile, other / profile
        if not (p.exists() and q.exists()):
            continue
        d, e = rows(p / "demonstrations.jsonl"), rows(q / "demonstrations.jsonl")
        print(f"  {profile}: demonstrations differ {sum(x != y for x, y in zip(d, e))}/{len(d)};"
              f" curves equal {(p / 'curves.csv').read_bytes() == (q / 'curves.csv').read_bytes()}")
        for split in ("validation", "test"):
            s, t = rows(p / f"{split}_trials.jsonl"), rows(q / f"{split}_trials.jsonl")
            gap = [max((abs(u - v) for u, v in zip(flat(x["command"]), flat(y["command"]))), default=0)
                   if x["command"] and y["command"] else 0 for x, y in zip(s, t)]
            changed = [(x["seed"], x["arm"], x["budget"], x["scene"], x["reason"], y["reason"], f"{g:.1e}")
                       for x, y, g in zip(s, t, gap) if x["reason"] != y["reason"]]
            print(f"    {split}: commands differ {sum(g > 0 for g in gap)}/{len(gap)}, max {max(gap):.1e}; verdicts {changed}")


if __name__ == "__main__":
    first, *others = map(Path, sys.argv[1:])
    for folder in others:
        compare(first, folder)
