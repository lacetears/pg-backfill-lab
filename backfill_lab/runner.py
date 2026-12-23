"""Run one chosen history. Sessions survive between dispatches within that history."""

from __future__ import annotations

import json
from contextlib import ExitStack
from dataclasses import dataclass, field
from time import monotonic
from typing import Any

import psycopg
from psycopg.pq import TransactionStatus

from .model import Case, Document, Order, require
from .postgres import Cluster, Connection, database


@dataclass
class Trial:
    order: Order
    verdict: str = "pass"
    check: str | None = None
    observed: Document = field(default_factory=dict)
    trace: list[Document] = field(default_factory=list)
    detail: str = ""

    def identity(self) -> tuple[str | None, str]:
        return self.check, json.dumps(self.observed, sort_keys=True)

    def reproduces(self, original: Trial) -> bool:
        if self.verdict != "failure" or self.identity() != original.identity():
            return False
        # The same assertion can fail because a deleted seed turned an UPDATE
        # into a no-op. Preserve observations for every retained step.
        retained = set(self.order)
        expected = [row for row in original.trace if row["step"] in retained]
        return json.dumps(self.trace, sort_keys=True) == json.dumps(expected, sort_keys=True)


def display(value: Any) -> Any:
    wire = json.dumps(value, default=str, allow_nan=False)
    require(len(wire) <= 16384, "result exceeds 16 KiB")
    return json.loads(wire)


def single(cur: psycopg.Cursor[tuple[object, ...]]) -> Document:
    if cur.description is None or cur.rowcount != 1:
        raise ValueError("a capture or check must return exactly one row")
    keys = [c.name for c in cur.description]
    require(len(set(keys)) == len(keys), "duplicate result column names")
    row = cur.fetchone()
    assert row is not None
    return dict(zip(keys, row, strict=True))


def execute(server: Cluster, case: Case, order: Order, deadline: float | None = None) -> Trial:
    case.validate_order(order)
    trial = Trial(order)
    due = min(monotonic() + 15, deadline) if deadline is not None else monotonic() + 15
    location = "setup"
    captured: dict[str, Document] = {}
    with database(server) as db, ExitStack() as stack:

        def actor() -> Connection:
            conn = server.trial_session(db)
            stack.callback(conn.close)
            return conn

        def time_left() -> None:
            if monotonic() >= due:
                raise TimeoutError("schedule deadline")

        try:
            setup = actor()
            for stmt in case.raw["setup"] + case.raw["seeds"]:
                time_left()
                setup.execute(stmt, prepare=True)
                require(
                    setup.info.transaction_status == TransactionStatus.IDLE,
                    "setup changed transaction state",
                )
            sessions = {k: actor() for k in case.raw["actors"]}
            active: set[str] = set()
            for key in order:
                time_left()
                location = key
                step = case.steps[key]
                conn = sessions[step.actor]
                event: Document = {"step": key, "actor": step.actor, "op": step.op}
                trial.trace.append(event)
                if step.op == "crash":
                    event["discarded_transaction"] = step.actor in active
                    conn.close()
                    active.discard(step.actor)
                    sessions[step.actor] = actor()
                    continue
                if step.op != "sql":
                    conn.execute(step.op.upper())
                    if step.op == "begin":
                        active.add(step.actor)
                    else:
                        active.discard(step.actor)
                    continue
                try:
                    values = tuple(captured[k][column] for k, column in step.bind)
                except KeyError as exc:
                    raise ValueError(f"missing bound field at {key}") from exc
                params = values or None
                event["sql"] = psycopg.ClientCursor(conn).mogrify(step.sql, params)
                cur = conn.execute(step.sql, params, prepare=True)
                expected = (
                    TransactionStatus.INTRANS
                    if step.actor in active
                    else TransactionStatus.IDLE
                )
                require(
                    conn.info.transaction_status == expected, "unexpected transaction boundary"
                )
                event["rows"] = cur.rowcount
                if step.capture:
                    captured[key] = single(cur)
                    event["capture"] = display(captured[key])
            # New observer sees only durable, committed effects, not actor-local state.
            observer = actor()
            observer.execute("BEGIN READ ONLY")
            for label, statement in case.raw["checks"].items():
                time_left()
                location = label
                row = single(observer.execute(statement, prepare=True))
                ok = next(iter(row.values()))
                require(type(ok) is bool, "check must return a non-null boolean first")
                if not ok:
                    trial.verdict = "failure"
                    trial.check = label
                    trial.observed = display(row)
                    break
            time_left()
        except (
            psycopg.errors.LockNotAvailable,
            psycopg.errors.QueryCanceled,
            psycopg.errors.DeadlockDetected,
            TimeoutError,
        ) as exc:
            trial.verdict = "inconclusive"
            trial.detail = f"{location}: {type(exc).__name__}"
        except psycopg.Error as exc:
            # Omit PostgreSQL's query and DETAIL, which may include row values.
            raise ValueError(
                f"{location}: {type(exc).__name__} SQLSTATE {exc.sqlstate}"
            ) from exc
    return trial
