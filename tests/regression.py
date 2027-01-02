"""Run each historical suite in its own directory/interpreter. No network."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def run(directory, args, **settings):
    print(f"== {directory}: {' '.join(args)}", flush=True)
    subprocess.run(args, cwd=ROOT / directory, check=True,
                   env=dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1",
                            PYTHONUTF8="1", **settings))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="require local real-data corpora")
    args = parser.parse_args()
    if args.full:
        for key in ("BROWN_RAW", "BROWN_NORMALIZED", "BROWN_CONTACT_RAW",
                    "BROWN_CONTACT_NORMALIZED", "BROWN_V04_RAW", "BROWN_V04_OUT", "BROWN_ACTUAL"):
            if not os.getenv(key) or not Path(os.environ[key]).is_dir():
                parser.error("missing local directory: " + key)
            os.environ[key] = str(Path(os.environ[key]).resolve())
    run("prototype", ["node", "--test", "test.js", "test_properties.js"])
    run("product_v05", ["node", "--test", "test_ui_properties.js"])
    for directory, excluded in [
        ("real_data", ["test_real_data.RealRecords"]),
        ("contact_v03", ["test_contact.ActualDataTests"]),
        ("observability_v04", ["test_observability.RealTests"]),
        ("product_v05", []),
        ("transfer_v06", []),
    ]:
        if not (ROOT / directory).is_dir():
            if directory == "transfer_v06":
                continue  # v0.5.2 maintenance branch
            raise FileNotFoundError(directory)
        env = {}
        if args.full and directory == "contact_v03":
            env = dict(BROWN_RAW=os.environ["BROWN_CONTACT_RAW"],
                       BROWN_OUT=os.environ["BROWN_CONTACT_NORMALIZED"])
        if not args.full and excluded:
            # Standalone historical corpus tests assume paths exist. Only those
            # classes are excluded on a network-free, fixture-only checkout.
            code = """
import unittest, sys
def keep(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from keep(test)
        elif not any(test.id().startswith(name + '.') for name in sys.argv[1:]):
            yield test
suite = unittest.TestSuite(keep(unittest.defaultTestLoader.discover('.')))
assert suite.countTestCases()
sys.exit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
"""
            run(directory, [sys.executable, "-c", code, *excluded])
        elif directory == "transfer_v06":
            run(".", [sys.executable, "-m", "unittest", "discover", "-s", directory, "-t", ".", "-v"])
        else:
            run(directory, [sys.executable, "-m", "unittest", "discover", "-v"], **env)


if __name__ == "__main__":
    main()
