import argparse
from pathlib import Path
from zipfile import BadZipFile


def main():
    parser = argparse.ArgumentParser(
        prog="python -m transfer_v06", description="Brown v0.6 offline transfer study"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    simulation = commands.add_parser("run", help="run a fixed MuJoCo protocol")
    simulation.add_argument("out", type=Path, help="new output directory")
    simulation.add_argument(
        "--profile", choices=("legacy", "expanded"), default="legacy",
        help="legacy: A/B/E (default); expanded: A-E, five seeds, 100 test scenes per seed",
    )
    audit = commands.add_parser("audit", help="check the pinned NAD pick-place inventory")
    audit.add_argument("normalized", type=Path)
    audit.add_argument("--raw", type=Path, required=True)
    audit.add_argument("--out", type=Path, required=True, help="new JSON file")
    alignment = commands.add_parser("align", help="run the v0.7 M1 alignment study on synthetic recordings")
    alignment.add_argument("out", type=Path, help="new output directory")
    alignment.add_argument("--pilot", action="store_true", help="development seed, 20 cases per cell")
    workcell = commands.add_parser("workcell", help="run the v0.7 M2 pilot: 6- and 7-axis arms, 10 scenes per task")
    workcell.add_argument("out", type=Path, help="new output directory")
    experience = commands.add_parser("experience", help="run the v0.7 M3 study: which source logs may teach the 7-axis arm")
    experience.add_argument("out", type=Path, help="new output directory")
    transfer = commands.add_parser("transfer", help="run the v0.7 M4 main study: seven ways of using old logs")
    transfer.add_argument("out", type=Path, help="new output directory")
    transfer.add_argument("--dev", action="store_true", help="development seeds instead of 701-710")
    args = parser.parse_args()
    try:
        if args.command == "run":
            from .experiment import run

            result = run(args.out, profile=args.profile)
        elif args.command == "align":
            from .alignment_study import PILOT_SEED, run as run_alignment

            result = run_alignment(args.out, **({"seed": PILOT_SEED, "count": 20} if args.pilot else {}))
        elif args.command == "workcell":
            from .workcell import run as run_workcell

            result = run_workcell(args.out)
        elif args.command == "experience":
            from .experience_study import run as run_experience

            result = run_experience(args.out)
        elif args.command == "transfer":
            from .transfer_study import run as run_transfer

            result = run_transfer(args.out, dev=args.dev)
        else:
            from .nad import audit_nad

            result = audit_nad(args.normalized, args.raw, args.out)
    except (OSError, ValueError, KeyError, RuntimeError, BadZipFile) as error:
        parser.error(str(error))
    print(result["status"], args.out)
    if args.command == "audit":
        print(f"NAD replay: {result['verified_records']}, eligible: {result['eligible_episodes']}")
    if args.command == "experience":
        for hz, row in result["rates"].items():
            print(f"{hz} Hz: kept {row['kept']}/{row['scorer_passed']} sound logs, "
                  f"{row['wrongly_kept']}/{row['scorer_failed']} failed ones, carry F1 {row['carry']['f1']}")
        print("gates:", result["gates"])
        return 0 if result["status"] == "PASSED" else 2
    if args.command == "transfer":
        if result["status"] != "COMPLETED":
            print("pilot:", result["pilot"])
            return 2
        for method, row in result["totals_s"].items():
            needs = [n for n in result["needs"] if n["method"] == method]
            print(f"{method}: {row['seconds']} s, confirmed {row['confirmed_seeds']}/{len(needs)}, budgets "
                  + " ".join(f"{n['budget']}{'' if n['status'] == 'CONFIRMED' else '?'}" for n in needs))
        print("hypothesis 1:", result["hypothesis_1"]["verdict"], "| hypothesis 2:", result["hypothesis_2"]["verdict"],
              "| one-threshold rule passes too:", result["one_threshold_rule"]["passed"])
        return 0
    if args.command == "workcell":
        for cell in result["cells"]:
            print(f"{cell['task']}: {cell['successes']}/{cell['n']} succeeded, "
                  f"{cell['violation_scenes']} with violations, expected {cell['expected']}")
        return 0 if result["status"] == "PASSED" else 2
    for cell in result.get("cells", []):
        print(f"{cell['group']} {cell['format']}: {cell['status']}", *(
            f"{m} usable {cell[m]['normal_usable']}/{cell[m]['normal']}, "
            f"wrongly accepted {cell[m]['wrongly_accepted']}/{cell[m]['refuse']}" for m in "BC"
        ), sep=" | ")
    for row in result.get("results", []):
        print(
            f"seed {row['seed']} (new target demo minutes):",
            " ".join(f"{arm}={data['minutes']}" for arm, data in row["arms"].items()),
        )
        for arm, value in row["savings_vs"].items():
            effect = value.get("reason", f"{value['percent']}%")
            print(f"  E vs {arm}: {effect}")
    return 2 if result["status"] == "STOPPED_PREFLIGHT" else 0


if __name__ == "__main__":
    raise SystemExit(main())
