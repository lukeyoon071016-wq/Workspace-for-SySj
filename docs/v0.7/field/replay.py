"""Follow-up written after `measure.py` had been run: do the OMX cuts matter?

    python docs/v0.7/field/replay.py NAD_DIR OUT.json

1. In the 30 OMX pick-and-place files, how long does the recording last before the jaw first
   closes on the part and after it last lets go?
2. Cut the simulated source logs the same way (start during the approach, stop during the
   retreat, arm still moving) and compare the verdicts of Brown and of the one-threshold rule
   with those for the whole log. Development seeds 791-795, already opened in M3.
"""

import csv
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from transfer_v06 import cargo as c  # noqa: E402
from transfer_v06 import experience as x  # noqa: E402
from transfer_v06 import experience_study as s  # noqa: E402
from transfer_v06 import items as t  # noqa: E402
from transfer_v06.arms import SIX, plan  # noqa: E402
from transfer_v06.simulator import DT  # noqa: E402

HELD_MM = 0.3  # jaw this close to its value in the middle of the carry counts as holding
MOVE_M = 0.002  # the tool still moves at least this much in the quarter second at the cut


def margins(folder):
    """Seconds recorded before the longest steady hold of the jaw and after it."""
    rows = []
    for spec in json.loads((folder / "manifest.json").read_text(encoding="utf-8")):
        if spec.get("ext") != "csv" or (spec["robot"], spec["task"]) != ("omx", "pick_place"):
            continue
        table = list(csv.reader((folder / spec["file"]).read_text(encoding="utf-8-sig").splitlines()))
        time, jaw = (np.array([float(r[table[0].index(k)]) for r in table[1:] if r]) for k in ("timestamp", "aperture"))
        # The held value is where the jaw spends most of its time.
        count, edge = np.histogram(jaw, bins=np.arange(jaw.min(), jaw.max() + HELD_MM, HELD_MM))
        held = np.abs(jaw - edge[np.argmax(count)] - HELD_MM / 2) <= HELD_MM
        edges = np.flatnonzero(np.diff(np.r_[False, held, False].astype(int))).reshape(-1, 2)
        a, b = edges[np.argmax(edges[:, 1] - edges[:, 0])]
        rows.append({"id": spec["id"], "before_s": round(float(time[a] - time[0]), 3),
                     "hold_s": round(float(time[b - 1] - time[a]), 3), "after_s": round(float(time[-1] - time[b - 1]), 3)})
    return rows


def study(seed):
    slips, out = t.frictions(seed), []
    for d in t.demonstrations(seed, SIX, t.SOURCE, t.ITEMS * t.SOURCE_PER_ITEM, rushed=t.RUSHED):
        got = []
        c.execute(SIX, d.task.scene, d.motion, slips[d.task.item], recorder=got.append)
        log = x.record(d.task.scene.id, SIX.name, d.task.item, d.task.scene.observation.goal, d.motion, got[0])
        marks = {k: v * DT for k, v in plan(SIX, d.motion).marks.items()}
        whole = x.decide(log, x.observe(log), s.OPEN_TABLE)
        for start in (0.10, 0.20, 0.30):  # of the 0.50 s approach
            for stop in (0.20, 0.30, 0.40):  # of the 0.50 s retreat
                first, last = marks["approach"] + start, marks["retreat"] + stop
                cut = s.keep(log, [i for i, v in enumerate(log.time) if first - 1e-9 <= v <= last + 1e-9])
                tool, time = np.array(cut.tool), np.array(cut.time)
                moving = min(np.ptp(tool[time <= time[0] + 0.25], axis=0).max(),
                             np.ptp(tool[time >= time[-1] - 0.25], axis=0).max()) > MOVE_M
                seen = x.decide(cut, x.observe(cut), s.OPEN_TABLE)
                out.append([bool(moving), seen.verdict == whole.verdict, s.simple_rule(cut) == s.simple_rule(log)])
    return out


def main(folder, out):
    real = margins(Path(folder))
    with ProcessPoolExecutor(5) as pool:
        cuts = [r for part in pool.map(study, range(791, 796)) for r in part]
    report = {
        "schema": "brown.field_replay.v0.7", "written_after_measure": True, "omx_pick_place": real,
        "min_before_s": min(r["before_s"] for r in real), "min_after_s": min(r["after_s"] for r in real),
        "cut_logs": len(cuts), "arm_moving_at_both_cuts": sum(r[0] for r in cuts),
        "brown_verdict_unchanged": sum(r[1] for r in cuts), "simple_rule_unchanged": sum(r[2] for r in cuts),
    }
    with open(out, "x", encoding="utf-8", newline="\n") as f:
        json.dump(report, f, indent=1, allow_nan=False)
        f.write("\n")
    print({k: v for k, v in report.items() if k != "omx_pick_place"})
    print("after_s", sorted(r["after_s"] for r in real)[:5], "hold_s min", min(r["hold_s"] for r in real))


if __name__ == "__main__":
    main(*sys.argv[1:])
