"""D1: separate learned-command differences from contact-physics differences.

run     run a fixed profile unchanged and record the numeric environment
replay  execute commands recorded elsewhere, so only the simulator can differ
"""
import argparse
import gzip
import hashlib
import json
import os
import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import scipy  # noqa: E402
import scipy.linalg  # noqa: E402,F401
import sklearn  # noqa: E402
from threadpoolctl import threadpool_info  # noqa: E402

from transfer_v06 import experiment as exp  # noqa: E402
from transfer_v06 import simulator  # noqa: E402
from transfer_v06.evidence import Command, Observation  # noqa: E402


def cpu():
    if sys.platform == "win32":
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            return winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
    for line in Path("/proc/cpuinfo").read_text().splitlines():
        if line.startswith("model name"):
            return line.split(":", 1)[1].strip()


def environment():
    from numpy._core._multiarray_umath import __cpu_features__ as features
    return dict(
        cpu=cpu(), os=platform.platform(), python=platform.python_version(), numpy=np.__version__,
        scipy=scipy.__version__, sklearn=sklearn.__version__, mujoco=simulator.mujoco.__version__,
        blas=[{k: i.get(k) for k in ("prefix", "version", "architecture", "num_threads")} for i in threadpool_info()],
        simd=sorted(k for k, v in features.items() if v),
        settings={k: v for k, v in os.environ.items() if k.startswith(("OPENBLAS", "OMP_", "NPY_", "GLIBC_TUN"))},
    )


def replay(source, out):
    """Hash full-rate sensors and controls, so equal hashes mean bit-identical physics."""
    kept = {}
    original, controls = simulator.score, simulator._controls

    def score(sensors, *args):
        kept["sensors"] = hashlib.sha256(np.ascontiguousarray(sensors).tobytes()).hexdigest()
        return original(sensors, *args)

    def control(*args):
        initial, chunk = controls(*args)
        kept["controls"] = hashlib.sha256(initial.tobytes() + chunk.tobytes()).hexdigest()
        return initial, chunk

    simulator.score, simulator._controls = score, control
    with gzip.open(source, "rt", encoding="utf-8") as f, out.open("w", encoding="utf-8", newline="\n") as g:
        for line in f:
            row = json.loads(line)
            s, c = row["scene"], row["command"]
            obs = Observation(*(tuple(s["observation"][k]) for k in ("start", "goal")))
            scene = simulator.Scene(s["id"], obs, tuple(s["true_start"]), s["mass_kg"], s["friction"])
            kept.clear()
            result, _ = simulator.execute(exp.TARGET, scene, Command(tuple(c["pick"]), tuple(c["place"]), c["lift"], c["travel"]))
            g.write(json.dumps(dict(key=row["key"], reason=result.reason, final_error_m=result.final_error_m, **kept)) + "\n")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    p.add_argument("--profile", action="append", default=[])
    p.add_argument("--replay", type=Path)
    a = p.parse_args()
    a.out.mkdir(parents=True)
    env = environment()
    (a.out / "environment.json").write_text(json.dumps(env, indent=1), encoding="utf-8")
    print(json.dumps(env))
    if a.replay:
        replay(a.replay, a.out / "replay.jsonl")
    for profile in a.profile:
        # A child process, so replay hooks never touch the product path.
        subprocess.run([sys.executable, "-m", "transfer_v06", "run", str(a.out.resolve() / profile), "--profile", profile],
                       cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
