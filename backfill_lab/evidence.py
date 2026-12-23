"""Replay-checked reduction of a single failure, with no implicit SQL edits."""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict, dataclass
from math import ceil
from pathlib import Path
from time import monotonic

from .model import Case, Document, Order, parse, require
from .postgres import Cluster
from .runner import Trial, execute


@dataclass
class Evidence:
    case: Case
    trial: Trial
    attempts: int = 0
    budget_hit: bool = False


def size(case: Case) -> int:
    return len(case.steps) + len(case.raw["seeds"])


def without(case: Case, order: Order, indices: set[int], steps: set[str]) -> tuple[Case, Order]:
    raw = deepcopy(case.raw)
    raw["seeds"] = [q for i, q in enumerate(raw["seeds"]) if i not in indices]
    for actor, sequence in raw["actors"].items():
        raw["actors"][actor] = [s for s in sequence if s["id"] not in steps]
    path = tuple(k for k in order if k not in steps)
    smaller = parse(raw)
    smaller.validate_order(path)
    return smaller, path


def reduce_failure(
    server: Cluster, case: Case, trial: Trial, *, budget: int = 64, seconds: float = 60
) -> Evidence:
    require(
        trial.verdict == "failure" and budget > 0, "expected a failure and a positive budget"
    )
    due = monotonic() + seconds
    best = Evidence(case, trial)
    granularity = 2
    while True:
        tokens: list[int | str] = list(range(len(best.case.raw["seeds"])))
        tokens.extend(i for i, step in best.case.steps.items() if step.optional)
        if not tokens:
            break
        chunk = ceil(len(tokens) / granularity)
        for start in range(0, len(tokens), chunk):
            if best.attempts >= budget or monotonic() >= due:
                best.budget_hit = True
                return best
            group = tokens[start : start + chunk]
            try:
                smaller, path = without(
                    best.case,
                    best.trial.order,
                    {i for i in group if isinstance(i, int)},
                    {k for k in group if isinstance(k, str)},
                )
                best.attempts += 1
                candidate = execute(server, smaller, path, due)
            except ValueError:
                # Removing a necessary seed can invalidate a statement or a capture.
                continue
            if candidate.reproduces(trial):
                best.case, best.trial = smaller, candidate
                granularity = max(2, granularity - 1)
                break
        else:
            if chunk == 1:
                break
            granularity = min(len(tokens), granularity * 2)
            continue
    return best


def transcript(case: Case, trial: Trial) -> str:
    lines = [
        "-- Use a fresh scratch database. One psql session per actor, autocommit on.",
        "-- Run blocks in numbered order. Wait for each before switching sessions.",
        "-- Setup session. Use UTC and the default READ COMMITTED isolation level.",
    ]

    def statement(text: str) -> str:
        return text.rstrip().removesuffix(";") + "\n;"

    lines.extend(statement(s) for s in case.raw["setup"] + case.raw["seeds"])
    for number, event in enumerate(trial.trace, 1):
        lines.append(f"\n-- {number}. Session {event['actor']} / {event['step']}")
        if event["op"] == "crash":
            lines.append(
                "-- Close this connection without COMMIT and reopen it before its next step."
            )
        elif event["op"] == "sql":
            lines.append(statement(event["sql"]))
            if "capture" in event:
                lines.append("-- Captured " + json.dumps(event["capture"]))
        else:
            lines.append(event["op"].upper() + ";")
    lines.append("\n-- Observer session after all actor steps")
    lines.append("BEGIN READ ONLY;")
    for label, sql in case.raw["checks"].items():
        lines.extend(["-- " + label, statement(sql)])
        if label == trial.check:
            break
    lines.extend(["ROLLBACK;", "-- Expected " + json.dumps(trial.observed)])
    return "\n".join(lines) + "\n"


def export(path: Path, original: Case, first: Trial, evidence: Evidence) -> None:
    path.mkdir(mode=0o700, parents=True, exist_ok=False)

    def write(filename: str, content: Document) -> None:
        (path / filename).write_text(
            json.dumps(content, indent=2, ensure_ascii=False) + "\n", encoding="utf8"
        )

    write("original.json", {"case": original.raw, "order": first.order})
    write("trace.json", asdict(evidence.trial))
    (path / "sessions.sql").write_text(
        transcript(evidence.case, evidence.trial), encoding="utf8"
    )
    # A complete bundle has this file. Never silently overwrite previous evidence.
    write("replay.json", {"case": evidence.case.raw, "order": evidence.trial.order})
