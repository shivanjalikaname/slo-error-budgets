"""slogen command line.

  slogen generate slos/ --rules rules/ --dashboards dashboards/
  slogen check    slos/ --rules rules/ --dashboards dashboards/   # CI: fail if out of date
  slogen report   slos/ --prometheus http://prometheus:9090 [--fail-below 0.25]

Exit codes: 0 ok, 1 check found drift or a budget is below --fail-below, 2 bad input.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, dashboard, rules
from .report import PrometheusError, collect, to_markdown
from .spec import SpecError, load_dir


def _outputs(spec_dir: Path, rules_dir: Path, dash_dir: Path | None) -> dict[Path, str]:
    files: dict[Path, str] = {}
    for service, slos in load_dir(spec_dir).items():
        files[rules_dir / f"{service}.rules.yml"] = rules.render(slos)
        if dash_dir is not None:
            files[dash_dir / f"{service}.json"] = dashboard.render(slos)
    return files


def _stale(directory: Path | None, pattern: str, expected: dict[Path, str]) -> list[Path]:
    if directory is None or not directory.is_dir():
        return []
    return [p for p in sorted(directory.glob(pattern)) if p not in expected]


def cmd_generate(args) -> int:
    files = _outputs(args.slos, args.rules, args.dashboards)
    for path, content in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
        print(f"wrote {path.as_posix()}")
    for orphan in _stale(args.rules, "*.rules.yml", files) + _stale(
        args.dashboards, "*.json", files
    ):
        orphan.unlink()
        print(f"removed {orphan.as_posix()} (no SLO file for it)")
    return 0


def cmd_check(args) -> int:
    files = _outputs(args.slos, args.rules, args.dashboards)
    problems = []
    for path, content in files.items():
        if not path.exists():
            problems.append(f"missing: {path.as_posix()}")
        elif path.read_text(encoding="utf-8") != content:
            problems.append(f"out of date: {path.as_posix()}")
    problems += [
        f"orphaned: {p.as_posix()}"
        for p in _stale(args.rules, "*.rules.yml", files) + _stale(args.dashboards, "*.json", files)
    ]
    if problems:
        print("\n".join(problems), file=sys.stderr)
        print("run `slogen generate` and commit the result", file=sys.stderr)
        return 1
    print(f"{len(files)} generated file(s) up to date")
    return 0


def cmd_report(args) -> int:
    slos = [s for group in load_dir(args.slos).values() for s in group]
    try:
        statuses = collect(slos, args.prometheus)
    except PrometheusError as exc:
        print(f"slogen: {exc}", file=sys.stderr)
        return 2
    print(to_markdown(statuses))
    if args.fail_below is not None:
        low = [
            s
            for s in statuses
            if s.budget_remaining is not None and s.budget_remaining < args.fail_below
        ]
        if low:
            names = ", ".join(f"{s.slo.service}/{s.slo.name}" for s in low)
            print(f"slogen: budget below {args.fail_below:.0%}: {names}", file=sys.stderr)
            return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="slogen", description=__doc__.splitlines()[0])
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)
    for name, fn, help_ in (
        ("generate", cmd_generate, "write rules and dashboards"),
        ("check", cmd_check, "verify generated files are current"),
    ):
        s = sub.add_parser(name, help=help_)
        s.add_argument("slos", type=Path, help="directory of SLO files")
        s.add_argument("--rules", type=Path, default=Path("rules"))
        s.add_argument("--dashboards", type=Path, default=Path("dashboards"))
        s.set_defaults(fn=fn)
    r = sub.add_parser("report", help="print current SLO status from Prometheus")
    r.add_argument("slos", type=Path)
    r.add_argument("--prometheus", required=True, help="base URL, e.g. http://localhost:9090")
    r.add_argument(
        "--fail-below",
        type=float,
        metavar="RATIO",
        help="exit 1 if any budget remaining is below this (e.g. 0.25)",
    )
    r.set_defaults(fn=cmd_report)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except SpecError as exc:
        print(f"slogen: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
