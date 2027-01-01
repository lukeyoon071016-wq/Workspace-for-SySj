"""Development diagnostic, not a study result: can P solve L2 with no target demonstration?

P = the v0.6 ridge on 12 conventionally normalised source demonstrations, followed by
a planner. M4's planner does not exist yet, so the scripted detour stands in for it.
Uses development seeds only. Run from the repository root:

    python docs/v0.7/workcell/zero_demo_probe.py
"""

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from transfer_v06 import workcell as w  # noqa: E402
from transfer_v06.arms import SEVEN, SIX  # noqa: E402
from transfer_v06.evidence import Command, Observation  # noqa: E402
from transfer_v06.policy import Example, fit, predict  # noqa: E402

SEEDS, TEST = range(791, 796), 40
total = Counter()
for seed in SEEDS:
    rows = []
    for scene in w.scenes(seed, 12, stream=2):
        motion = w.demonstrate(SIX, scene.observation)
        assert w.execute(SIX, scene, motion)[0].success
        rows.append(Example(scene.id, scene.observation, Command(motion.pick, motion.place, motion.lift, motion.travel)))
    model = fit(rows)
    line = {}
    for name, known in (("B, straight", None), ("P, detour", w.POST)):
        reasons = Counter()
        for scene in w.scenes(seed, TEST, stream=3):
            guess = predict(model, scene.observation)
            motion = w.demonstrate(SEVEN, Observation(guess.pick, guess.place), known)
            reasons[w.execute(SEVEN, scene, motion, w.POST)[0].reason] += 1
        line[name] = dict(reasons)
        total[name] += reasons["success"]
    print(seed, line, flush=True)
print({k: f"{v}/{TEST * len(SEEDS)}" for k, v in total.items()} or "nothing succeeded")
