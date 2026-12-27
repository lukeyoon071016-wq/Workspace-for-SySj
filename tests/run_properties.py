"""Run deterministic generated properties, plus optional single-defect mutations."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SUITES = [
    ("prototype", ["node", "--test", "test_properties.js"], 4),
    ("real_data", [sys.executable, "-m", "unittest", "-v", "test_properties"], 5),
    ("contact_v03", [sys.executable, "-m", "unittest", "-v", "test_properties"], 1),
    ("observability_v04", [sys.executable, "-m", "unittest", "-v", "test_properties"], 7),
    ("product_v05", [sys.executable, "-m", "unittest", "-v", "test_properties"], 16),
    ("product_v05", ["node", "--test", "test_ui_properties.js"], 4),
]
MUTATIONS = [
    ("M01", "prototype/bridge.js", "norm(delta(samples[anchor].objectPositionM,b.objectPositionM))>=EPS", "norm(step)>=EPS", "P01"),
    ("M02", "real_data/protocol.py", 'and (legacy or r["split"] == "test")', "and True", "ProtocolProperties.test_P06_fold_is_exact_set_and_no_source_overlap"),
    ("M03", "real_data/convert.py", "starts.append(start);ends.append(end)", "starts.append(len(starts)+2);ends.append(end)", "ConversionProperties.test_P08_csv_physical_spans_and_malformed_width"),
    ("M04", "contact_v03/evaluate.py", 'rows=[r for r in predictions if r["primary_included"]]', "rows=list(predictions)", "FailureReviewProperties.test_P10_unique_records_confusion_and_exclusion"),
    ("M05", "observability_v04/source_https.py", 'or os.environ.get("SSL_CERT_DIR")', "or False", "HTTPSProperties.test_P11_retry_gate_truth_table_and_failed_retry_not_cached"),
    ("M06", "observability_v04/brown_download.py", 'if digest != reference["sha256"]:', "if False:", "OfflineProperties.test_P14_native_pin_metadata_and_byte_mutations"),
    ("M07", "product_v05/qualification.py", " or not np.array_equal(w,v,equal_nan=True)", "", "ReplayProperties.test_P17_replay_corrupt_fields_rejected_across_robots_splits_masks"),
    ("M08", "product_v05/core.py", "breaks[pos]=~mask[ix[pos-1]:ix[pos]+1,:width].all(axis=0)", "breaks[pos]=False", "CatalogProperties.test_P24_chart_extrema_gaps_and_ranges"),
    ("M09", "product_v05/core.py", "return origin_split(m)", 'return "train"', "ReplayProperties.test_P17_replay_corrupt_fields_rejected_across_robots_splits_masks"),
    ("M10", "product_v05/static/app.js", "if(generation!==STATE.request)return;\n STATE.items", "/* mutant: accept stale list response */\n STATE.items", "P30"),
]

def run(cwd, command):
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", PYTHONDONTWRITEBYTECODE="1")
    started = time.monotonic()
    try:
        p = subprocess.run(command, cwd=cwd, env=env, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                           errors="replace", timeout=180)
        return p.returncode, p.stdout, round(time.monotonic()-started, 3)
    except subprocess.TimeoutExpired:
        return -1, "TIMEOUT", round(time.monotonic()-started, 3)

def suite_result(directory, command, expected):
    code, output, elapsed = run(ROOT / directory, command)
    if command[0] == "node":
        match = re.search(r"(?:ℹ|#) pass (\d+)", output)
        passed = int(match.group(1)) if match else 0
        skip = re.search(r"(?:ℹ|#) skipped (\d+)", output)
        skipped = int(skip.group(1)) if skip else 0
    else:
        match = re.search(r"Ran (\d+) tests?", output)
        count = int(match.group(1)) if match else 0
        skip = re.search(r"skipped=(\d+)", output)
        skipped = int(skip.group(1)) if skip else 0
        passed = count-skipped if code == 0 else 0
    ok = code == 0 and passed == expected and skipped == 0
    print(f"{directory}/{command[-1]}: {passed}/{expected}, {elapsed}s, {'PASS' if ok else 'FAIL'}", flush=True)
    if not ok:
        print(output, flush=True)
    return dict(directory=directory, suite=command[-1], expected=expected,
                passed=passed, skipped=skipped, exit_code=code, seconds=elapsed, ok=ok)

def mutation_results():
    result = []
    with tempfile.TemporaryDirectory(prefix="brown-property-mutations-") as tmp:
        work = Path(tmp)
        for directory in dict.fromkeys(d for d,_,_ in SUITES):
            shutil.copytree(ROOT/directory, work/directory, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "node_modules", "cache", "downloads"))
        for ident, relative, before, after, test in MUTATIONS:
            path = work/relative
            original = path.read_text(encoding="utf-8")
            anchors = original.count(before)
            if anchors != 1:
                result.append(dict(id=ident, path=relative, test=test, status="invalid_anchor", anchors=anchors))
                print(f"{ident}: invalid anchor ({anchors})", flush=True)
                continue
            path.write_text(original.replace(before, after, 1), encoding="utf-8")
            directory = work/relative.split("/")[0]
            try:
                if relative.endswith(".js"):
                    js_test = "test_ui_properties.js" if ident == "M10" else "test_properties.js"
                    command = ["node", "--test", "--test-name-pattern", test, js_test]
                    code, output, elapsed = run(directory, command)
                    # Match a named failed test and an assertion; cancellation or syntax error is not a kill.
                    killed = code != 0 and re.search(r"(?:✖ |not ok \d+ - )"+re.escape(test), output) and ("AssertionError" in output or "ERR_ASSERTION" in output)
                else:
                    command = [sys.executable, "-m", "unittest", "-v", "test_properties."+test]
                    code, output, elapsed = run(directory, command)
                    killed = code != 0 and "FAIL: "+test.split(".")[-1] in output and "AssertionError" in output
                status = "killed" if killed else ("survived" if code == 0 else "invalid_failure")
                result.append(dict(id=ident, path=relative, test=test, status=status, seconds=elapsed))
                print(f"{ident}: {status}, {elapsed}s", flush=True)
                if not killed:
                    print(output, flush=True)
            finally:
                path.write_text(original, encoding="utf-8")
                # Avoid stale bytecode when small same-length mutations share a timestamp.
                for cache in directory.rglob("__pycache__"):
                    shutil.rmtree(cache)
    return result

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mutations", action="store_true")
    parser.add_argument("--json", type=Path, help="write machine-readable results")
    args = parser.parse_args()
    results = [suite_result(*s) for s in SUITES]
    mutations = mutation_results() if args.mutations and all(r["ok"] for r in results) else []
    ok = all(r["ok"] for r in results) and (not args.mutations or len(mutations) == len(MUTATIONS) and all(r["status"] == "killed" for r in mutations))
    report = dict(property_families=sum(r["expected"] for r in results), passed=sum(r["passed"] for r in results), suites=results,
                  mutations_requested=args.mutations, mutations=mutations, killed=sum(r["status"]=="killed" for r in mutations), ok=ok)
    if args.json:
        args.json.write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    print(f"Properties: {report['passed']}/{report['property_families']}; mutations: {report['killed']}/{len(mutations)}; {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
