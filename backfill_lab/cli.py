"""Command-line contract for the explorer and single-order replayer."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from .model import Document, load, parse, require


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pg-backfill-lab",
        description="Test trusted SQL fixtures on a disposable PostgreSQL server.",
    )
    commands = p.add_subparsers(dest="command", required=True)
    doctor = commands.add_parser("doctor", help="check local setup without starting a server")
    doctor.add_argument("--json", action="store_true")
    for action in ("explore", "replay"):
        q = commands.add_parser(action)
        q.add_argument("file", type=Path)
        q.add_argument("--json", action="store_true", help="print a machine-readable report")
        q.add_argument("--seconds", type=float, default=60)
        if action == "explore":
            q.add_argument(
                "--policy", choices=("serial", "random", "exhaustive"), default="exhaustive"
            )
            q.add_argument("--isolation", choices=("database", "schema"), default="database")
            q.add_argument("--seed", type=int, default=0)
            q.add_argument("--limit", type=int, default=100)
            q.add_argument(
                "--out", type=Path, help="new evidence directory, written only on failure"
            )
            q.add_argument(
                "--reduce", action="store_true", help="shrink the failure, requires --out"
            )
    return p


def run(args: argparse.Namespace) -> Document:
    from .evidence import Evidence, export, reduce_failure, size
    from .postgres import cluster
    from .runner import execute
    from .search import explore

    doc = load(args.file, replay=args.command == "replay")
    order = None
    replay = args.command == "replay"
    if replay:
        require(
            set(doc) == {"case", "order"}
            and isinstance(doc["case"], dict)
            and isinstance(doc["order"], list),
            "expected a replay bundle",
        )
        order = tuple(doc["order"])
        case = parse(doc["case"])
        case.validate_order(order)
    else:
        case = parse(doc)
        require(not args.reduce or args.out is not None, "--reduce requires --out")
        require(not args.out or not args.out.exists(), "output directory already exists")
    with cluster(getattr(args, "isolation", "database")) as pg:
        summary = explore(
            pg,
            case,
            policy=getattr(args, "policy", "exhaustive"),
            seed=getattr(args, "seed", 0),
            limit=getattr(args, "limit", 1),
            seconds=args.seconds,
            order=order,
        )
        report = summary.report()
        report["name"] = case.raw["name"]
        report["isolation"] = pg.isolation
        report["seed"] = getattr(args, "seed", None)
        report["limit"] = getattr(args, "limit", 1)
        if not replay and summary.first and args.out:
            current = Evidence(case, summary.first)
            if args.reduce:
                current = reduce_failure(pg, case, summary.first, seconds=args.seconds)
            again = execute(
                replace(pg, isolation="database"), current.case, current.trial.order
            )
            require(
                again.reproduces(summary.first),
                "failure could not be confirmed, evidence not exported",
            )
            export(args.out, case, summary.first, current)
            report["evidence"] = {
                "path": str(args.out),
                "before": size(case),
                "after": size(current.case),
                "attempts": current.attempts,
                "budget_hit": current.budget_hit,
            }
        return report


def human(r: Document) -> str:
    lines = [
        f"{r['verdict'].upper()}  {r['name']}  ({r['policy']})",
        f"{r['tried']} tried, {r['passed']} passed, {r['failures']} failed, {r['blocked']} inconclusive",
        f"Order space exhausted: {r['exhausted']}",
    ]
    if r["first"]:
        first = r["first"]
        lines.append(" -> ".join(first["order"]))
        for step in first["trace"]:
            if "capture" in step:
                lines.append(f"Read at {step['step']}: {json.dumps(step['capture'])}")
        lines.append(f"Check {first['check']}: {json.dumps(first['observed'])}")
    if r["unknown"]:
        lines.append("Unresolved: " + r["unknown"]["detail"])
    if "evidence" in r:
        e = r["evidence"]
        lines.append(
            f"Seeds and steps: {e['before']} -> {e['after']}. Replay: {e['path']}/replay.json"
        )
    return "\n".join(lines)


def main() -> int:
    args = parser().parse_args()
    if args.command == "doctor":
        from .doctor import report as doctor_report

        return doctor_report(args.json)
    try:
        import psycopg
    except (ImportError, OSError):
        message = "Cannot load psycopg. Run doctor to check setup."
        if args.json:
            print(json.dumps({"verdict": "error", "detail": message}))
        else:
            print(message, file=sys.stderr)
        return 2
    try:
        report = run(args)
    except (OSError, RuntimeError, ValueError, psycopg.Error, subprocess.TimeoutExpired) as exc:
        message = str(exc) if not isinstance(exc, psycopg.Error) else type(exc).__name__
        if args.json:
            print(json.dumps({"verdict": "error", "detail": message}))
        else:
            print("Error:", message, file=sys.stderr)
        return 2
    print(json.dumps(report, allow_nan=False) if args.json else human(report))
    return {"pass": 0, "failure": 1, "inconclusive": 3}[report["verdict"]]
