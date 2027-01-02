"""Build a Windows x64 archive from a clean standalone CPython 3.12 tree."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
NAME = "Brown-Workbench-v0.7-win-x64"


def copy_runtime(source, dest):
    for name in ("python.exe", "python3.dll", "python312.dll", "vcruntime140.dll",
                 "vcruntime140_1.dll", "LICENSE.txt"):
        shutil.copy2(source/name, dest/name)
    for name in ("DLLs", "Lib"):
        shutil.copytree(source/name, dest/name, ignore=shutil.ignore_patterns(
            "site-packages", "__pycache__", "*.pyc", "idlelib", "tkinter", "turtledemo"))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--runtime", required=True, type=Path, help="standalone CPython root")
    p.add_argument("--packages", required=True, type=Path, help="fresh pip --target folder")
    p.add_argument("--out", type=Path, default=ROOT.parent/(NAME+".zip"))
    args = p.parse_args()
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT):
        p.error("commit all source changes before packaging")
    with tempfile.TemporaryDirectory(prefix="brown-") as temp:
        work = Path(temp)/NAME
        runtime = work/"Runtime"
        runtime.mkdir(parents=True)
        copy_runtime(args.runtime, runtime)
        shutil.copytree(args.packages, runtime/"Lib/site-packages",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".lock", "*.whl", "bin"))
        paths = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
        for rel in paths:
            if not rel or rel.startswith(".github/"):
                continue
            target = work/rel
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copy2(ROOT/rel, target)
        python = runtime/"python.exe"
        test = ("import sys; assert sys.version_info[:2] == (3,12) and sys.maxsize>2**32;"
                "import launch; from product_v05.lab import Lab;"
                "assert len(Lab('.').report('expanded')['curves'])==300;"
                "assert Lab('.').report('adaptive')['summary']['hypothesis_1']['verdict']=='NOT_SUPPORTED'")
        subprocess.run([python, "-E", "-s", "-B", "-c", test], cwd=work, check=True)
        subprocess.run([python, "-E", "-s", "-B", "-m", "unittest",
                        "transfer_v06.test_transfer", "transfer_v06.test_experiment"], cwd=work, check=True)
        (work/"build.json").write_text(json.dumps(dict(commit=revision, target="Windows x64",
             physical_reuse="BLOCKED"), indent=2), encoding="utf-8")
        with zipfile.ZipFile(args.out, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=4) as archive:
            for path in sorted(work.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(work.parent))
    with args.out.open("rb") as f:
        print(args.out, args.out.stat().st_size, hashlib.file_digest(f, "sha256").hexdigest())


if __name__ == "__main__":
    main()
