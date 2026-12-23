"""Account for search coverage separately from the existence of a witness."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import asdict, dataclass
from time import monotonic

from .model import Case, Document, Order, require
from .postgres import Cluster
from .runner import Trial, execute
from .schedule import schedules


@dataclass
class Summary:
    policy: str
    version: int
    tried: int = 0
    passed: int = 0
    failures: int = 0
    blocked: int = 0
    exhausted: bool = False
    first: Trial | None = None
    unknown: Trial | None = None
    first_ms: float | None = None
    elapsed_ms: float = 0

    @property
    def verdict(self) -> str:
        if self.failures:
            return "failure"
        if self.exhausted and not self.blocked:
            return "pass"
        return "inconclusive"

    def report(self) -> Document:
        return dict(verdict=self.verdict, **asdict(self))


def explore(
    server: Cluster,
    case: Case,
    *,
    limit: int = 100,
    policy: str = "exhaustive",
    seed: int = 0,
    seconds: float = 60,
    order: Order | None = None,
) -> Summary:
    require(
        1 <= limit <= 10000 and 0 < seconds <= 600,
        "limit 1..10000 and seconds (0,600] required",
    )
    start = monotonic()
    result = Summary("replay" if order is not None else policy, server.version)
    source = iter([order]) if order is not None else schedules(case, policy, seed)
    for path in source:
        if result.tried >= limit or monotonic() >= start + seconds:
            break
        trial = execute(server, case, path, start + seconds)
        result.tried += 1
        if trial.verdict == "pass":
            result.passed += 1
        elif trial.verdict == "failure":
            result.failures += 1
            if result.first is None:
                result.first = trial
                result.first_ms = round((monotonic() - start) * 1000, 3)
        else:
            result.blocked += 1
            if result.unknown is None:
                result.unknown = trial
    else:
        # Serial is a control. Only certify the full space if no second order exists.
        result.exhausted = (
            result.policy != "serial" or next(iter_after_first(case), None) is None
        )
    result.elapsed_ms = round((monotonic() - start) * 1000, 3)
    return result


def iter_after_first(case: Case) -> Iterator[Order]:
    source = schedules(case)
    next(source, None)
    return source
