"""Fetch NSE archives, run the fixed strategy study, or exercise live-risk fixtures."""

import argparse
from dataclasses import fields
from datetime import date
import json
from pathlib import Path
import subprocess

from alphacouncil.live.calendar import NseCalendar
from alphacouncil.live.config import CalendarConfig
from alphacouncil.validation.audit import audit_live_risk
from alphacouncil.validation.data import fetch_archives, load_panel, study_sessions
from alphacouncil.validation.report import StudyConfig, collect, write_report


def _revision() -> str | None:
    root = Path(__file__).resolve().parents[2]
    try:
        result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return result.stdout.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch")
    run = commands.add_parser("run")
    commands.add_parser("audit-live")
    for command in (fetch, run):
        command.add_argument("--data-dir", type=Path, required=True)
        command.add_argument("--start", type=date.fromisoformat, required=True, help="Inclusive NSE date")
        command.add_argument("--end", type=date.fromisoformat, required=True, help="Inclusive NSE date")
        command.add_argument("--calendar", type=Path, help="Optional local NSE calendar JSON")
    run.add_argument("--symbols", nargs="+", required=True)
    run.add_argument("--output", type=Path, required=True)
    defaults = StudyConfig()
    run.add_argument("--capital", type=float, default=defaults.capital)
    for name in ("warmup", "step", "holdout", "seed", "paths", "horizon", "block_size"):
        run.add_argument(f"--{name.replace('_', '-')}", type=int, default=getattr(defaults, name))
    run.add_argument("--ruin-fraction", type=float, default=defaults.ruin_fraction)
    args = parser.parse_args()

    try:
        if args.command == "audit-live":
            print(json.dumps(audit_live_risk(), indent=2, allow_nan=False))
            return 0
        calendar = (CalendarConfig.model_validate_json(args.calendar.read_bytes()).build()
                    if args.calendar else NseCalendar())
        sessions = study_sessions(calendar, args.start, args.end)
        if args.command == "fetch":
            count = fetch_archives(args.data_dir, sessions)
            print(f"Verified {len(sessions)} scheduled NSE archives, of which {count} were downloaded.")
            return 0
        if args.output.exists():
            raise ValueError("Choose a new report output directory")
        config = StudyConfig(**{field.name: getattr(args, field.name) for field in fields(defaults)})
        panel = load_panel(args.data_dir, sessions, tuple(args.symbols))
        report = collect(panel, calendar, config, _revision())
        write_report(report, args.output)
        print(f"Wrote {report['data_mode']} reports to {args.output}.")
        return 0
    except (ValueError, OSError) as exc:
        parser.exit(2, f"Validation could not complete: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
