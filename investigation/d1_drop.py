"""How a scene reacts to command changes far below any physical precision."""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from transfer_v06 import experiment as exp  # noqa: E402
from transfer_v06 import simulator  # noqa: E402
from transfer_v06.evidence import Command, Observation  # noqa: E402

kept = {}
original = simulator.score


def score(sensors, *args):
    kept["s"] = sensors.copy()
    return original(sensors, *args)


simulator.score = score


def rows(path):
    with path.open(encoding="utf-8") as f:
        return [json.loads(x) for x in f]


def load(run, split, seed, arm, budget, name):
    s = next(s for s in rows(run / f"{split}_scenes.jsonl") if s["id"] == name)
    t = next(t for t in rows(run / f"{split}_trials.jsonl")
             if (t["seed"], t["arm"], t["budget"], t["scene"]) == (seed, arm, budget, name))
    obs = Observation(*(tuple(s["observation"][k]) for k in ("start", "goal")))
    return simulator.Scene(name, obs, tuple(s["true_start"]), s["mass_kg"], s["friction"]), t["command"]


def execute(scene, v):
    cmd = Command((v[0], v[1]), (v[2], v[3]), v[4], v[5])
    result, _ = simulator.execute(exp.TARGET, scene, cmd)
    s = kept["s"]
    left, right, table = (s[:, 8:11] > 0).T
    height = s[:, 2] - simulator.HALF_HEIGHT
    lifted = np.maximum.accumulate((left & right) & (height >= 0.030))
    free = lifted & ~(left | right | table) & (height > 0.008)
    steps = np.flatnonzero(free)
    release = 0.38 + 0.2 + 0.1 + 0.4 + cmd.travel + 0.4 + 0.1
    return result, steps, height, release, s


def describe(label, scene, v):
    r, steps, height, release, s = execute(scene, v)
    text = f"{label}: {r.reason}, final error {1000 * r.final_error_m:.2f} mm"
    if len(steps):
        gap = s[steps, :3] - s[steps, 3:6]
        text += (f", unsupported {len(steps)} steps ({2 * len(steps)} ms) from t={steps[0] * 0.002:.3f} s"
                 f" (release begins {release:.3f} s), height {1000 * height[steps].max():.1f}->{1000 * height[steps].min():.1f} mm"
                 f", part-tool offset {1000 * np.linalg.norm(gap, axis=1).max():.1f} mm")
    print(text)
    return r


def main():
    run = Path(sys.argv[1])
    rng = np.random.default_rng(1)
    for spec in sys.argv[2:]:
        split, seed, arm, budget, name = spec.split(",")
        scene, c = load(run, split, int(seed), arm, int(budget), name)
        v = np.array([*c["pick"], *c["place"], c["lift"], c["travel"]])
        print(f"\n# {spec} mass {scene.mass_kg} friction {scene.friction}")
        describe("recorded command", scene, v.tolist())
        for size in (1e-16, 1e-12, 1e-9, 1e-6, 1e-4):
            outcomes, first = {}, None
            for _ in range(60):
                delta = rng.uniform(-1, 1, 6) * size if size > 1e-16 else rng.integers(-2, 3, 6) * np.spacing(v)
                w = (v + delta).tolist()
                reason = execute(scene, w)[0].reason
                outcomes[reason] = outcomes.get(reason, 0) + 1
                if reason != "success" and first is None:
                    first = w
            print(f"  perturbation {size:g} ({'last digits' if size == 1e-16 else 'm or s'}): {outcomes}")
            if first and size <= 1e-12:
                describe("    example failure", scene, first)


if __name__ == "__main__":
    main()
