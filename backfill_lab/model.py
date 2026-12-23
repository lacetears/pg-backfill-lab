"""Normalize trusted fixture data into a dependency graph."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

Document = dict[str, Any]
Order = tuple[str, ...]
MAX_BYTES = 512 * 1024
IDENTIFIER = re.compile(r"[a-zA-Z][a-zA-Z0-9_-]{0,62}")
OPS = ("begin", "commit", "rollback", "crash")


def require(ok: bool, why: str) -> None:
    if not ok:
        raise ValueError(why)


def unique(pairs: list[tuple[str, Any]]) -> Document:
    require(len(dict(pairs)) == len(pairs), "duplicate JSON key")
    return dict(pairs)


def load(path: Path, *, replay: bool = False) -> Document:
    limit = MAX_BYTES * 2 if replay else MAX_BYTES
    with path.open("rb") as f:
        raw = f.read(limit + 1)
    require(len(raw) <= limit, f"file exceeds {limit // 1024} KiB")
    data = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    return data


def name(value: Any) -> str:
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ValueError("expected an ASCII identifier of 1 to 63 characters")
    return value


def sql_text(value: Any) -> str:
    if not isinstance(value, str) or not 0 < len(value.strip()) <= 16384 or "\x00" in value:
        raise ValueError("invalid SQL text or length")
    statement = value.strip()
    require(
        statement.split()[0].rstrip(";").lower()
        not in {"begin", "commit", "rollback", "start", "end", "abort", "prepare"},
        "use structural transaction steps",
    )
    return statement


def items(value: Any, limit: int) -> list[Any]:
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError(f"expected array with at most {limit} items")
    return value


@dataclass(frozen=True)
class Step:
    actor: str
    op: str
    sql: str
    bind: tuple[tuple[str, str], ...]
    capture: bool
    optional: bool


@dataclass(frozen=True)
class Case:
    raw: Document
    steps: dict[str, Step]
    needs: dict[str, frozenset[str]]

    def validate_order(self, order: Order) -> None:
        require(len(order) == len(self.steps), "incomplete order")
        seen: set[str] = set()
        for key in order:
            require(
                isinstance(key, str) and key in self.steps and key not in seen,
                "unknown or repeated step",
            )
            require(self.needs[key] <= seen, f"dependencies violated at {key}")
            seen.add(key)


def parse(data: Document) -> Case:
    require(
        set(data) == {"name", "setup", "seeds", "actors", "checks"}, "invalid fixture fields"
    )
    name(data["name"])
    for query in items(data["setup"], 64) + items(data["seeds"], 128):
        sql_text(query)
    checks = data["checks"]
    require(isinstance(checks, dict) and 1 <= len(checks) <= 16, "expected 1..16 checks")
    for label, query in checks.items():
        name(label)
        sql_text(query)
    actors = data["actors"]
    require(isinstance(actors, dict) and 1 <= len(actors) <= 8, "expected 1..8 actors")
    steps: dict[str, Step] = {}
    needs: dict[str, frozenset[str]] = {}
    for actor, sequence in actors.items():
        name(actor)
        previous = ""
        active = False
        for spec in items(sequence, 64):
            require(
                isinstance(spec, dict)
                and set(spec) <= {"id", "sql", "op", "after", "bind", "capture", "optional"},
                "invalid step fields",
            )
            key = name(spec.get("id"))
            require(key not in steps and len(steps) < 64, "duplicate step or over 64 steps")
            deps = {name(x) for x in items(spec.get("after", []), 64)}
            if previous:
                deps.add(previous)
            previous = key
            op = spec.get("op", "sql")
            capture, optional = spec.get("capture", False), spec.get("optional", False)
            require(type(capture) is bool and type(optional) is bool, "expected booleans")
            fields: list[tuple[str, str]] = []
            text = ""
            if op == "sql":
                text = sql_text(spec.get("sql"))
                for ref in items(spec.get("bind", []), 32):
                    require(
                        isinstance(ref, str) and ref.count(".") == 1, "expected capture.field"
                    )
                    producer, column = ref.split(".")
                    fields.append((name(producer), name(column)))
                    deps.add(producer)
            else:
                require(
                    op in OPS and not set(spec) & {"sql", "bind", "capture", "optional"},
                    "invalid structural step",
                )
                if op != "crash":
                    require((op == "begin") != active, f"invalid transaction at {key}")
                active = op == "begin"
            steps[key] = Step(actor, op, text, tuple(fields), capture, optional)
            needs[key] = frozenset(deps)
        require(bool(previous) and not active, "empty actor or unclosed transaction")
    for key, step in steps.items():
        require(needs[key] <= steps.keys(), f"unknown dependency at {key}")
        for producer, _ in step.bind:
            require(steps[producer].capture, f"{producer} does not capture a row")
    # Reject cycles before allocating a database or entering the scheduler.
    done: set[str] = set()
    while len(done) < len(steps):
        ready = {key for key in steps if key not in done and needs[key] <= done}
        require(bool(ready), "cyclic dependencies")
        done.update(ready)
    return Case(data, steps, needs)
