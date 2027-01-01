"""Trace a failing release, then estimate how often last-digit changes trigger one."""
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

import d1_drop as d
from d1_drop import exp, load, simulator
from transfer_v06.evidence import Command


def main():
    count = int(sys.argv[1])
    for spec in sys.argv[2:]:
        folder, split, seed, arm, budget, name = spec.split(",")
        scene, c = load(Path(folder), split, int(seed), arm, int(budget), name)
        v = np.array([*c["pick"], *c["place"], c["lift"], c["travel"]])
        d.describe(f"\n# {name} {arm}{budget}, mass {scene.mass_kg}, friction {scene.friction}", scene, v.tolist())
        s = d.kept["s"]
        opening = 0.38 + 0.2 + 0.1 + 0.4 + v[5] + 0.4 + 0.1
        print("  t after opening starts | part z-25mm | tool z | xy offset | left right table contact | tilt deg")
        for t in np.r_[np.arange(-0.02, 0.36, 0.02), np.arange(0.38, 0.85, 0.06)]:
            r = s[min(round((opening + t) / simulator.DT), len(s) - 1)]
            print(f"  {t:+.2f} | {1000 * (r[2] - 0.025):7.2f} | {1000 * r[5]:6.1f} | {1000 * np.hypot(*(r[:2] - r[3:5])):6.2f} |"
                  f" {int(r[8] > 0)} {int(r[9] > 0)} {int(r[10] > 0)} | {np.degrees(np.arccos(np.clip(r[15], -1, 1))):.2f}")
        # score() in d1_drop stores one trajectory, so count with the unpatched scorer.
        simulator.score = d.original
        rng = np.random.default_rng(2)
        trials = [(v + rng.integers(-4, 5, 6) * np.spacing(v)).tolist() for _ in range(count)]
        run = lambda w: simulator.execute(exp.TARGET, scene, Command((w[0], w[1]), (w[2], w[3]), w[4], w[5]))[0].reason  # noqa: E731
        with ThreadPoolExecutor(4) as pool:
            reasons = list(pool.map(run, trials))
        simulator.score = d.score
        print(f"  last-digit perturbations: {({r: reasons.count(r) for r in set(reasons)})} of {count}")


if __name__ == "__main__":
    main()
