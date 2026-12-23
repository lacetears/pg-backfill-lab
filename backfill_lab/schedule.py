"""Stable exhaustive orders and two comparison policies."""

from collections.abc import Iterator
from random import Random

from .model import Case, Order


def schedules(case: Case, policy: str = "exhaustive", seed: int = 0) -> Iterator[Order]:
    if policy not in ("exhaustive", "serial", "random"):
        raise ValueError("unknown policy")
    rng = Random(seed)
    path: list[str] = []
    done: set[str] = set()

    def walk() -> Iterator[Order]:
        if len(path) == len(case.steps):
            yield tuple(path)
            return
        choices = [k for k in case.steps if k not in done and case.needs[k] <= done]
        if policy == "random":
            rng.shuffle(choices)
        if policy == "serial":
            choices = choices[:1]
        for k in choices:
            path.append(k)
            done.add(k)
            yield from walk()
            path.pop()
            done.remove(k)

    yield from walk()
