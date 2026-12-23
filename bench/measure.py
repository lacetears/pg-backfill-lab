"""Benchmark complete order spaces, equal-budget controls and cold replays."""

from __future__ import annotations

import json
import statistics
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from backfill_lab.evidence import export, reduce_failure, size
from backfill_lab.model import Case, load, parse
from backfill_lab.postgres import cluster
from backfill_lab.runner import Trial, execute
from backfill_lab.search import explore

FAMILIES = ("stale", "cursor", "late", "retry", "holdout")


def read(name: str) -> Case:
    return parse(load(Path(f"cases/{name}.json")))


def main() -> None:
    start = monotonic()
    matrix: dict[str, tuple[int, int, int]] = {}
    for mode in ("database", "schema"):
        with cluster(mode) as pg:
            print("PostgreSQL", pg.version, mode, flush=True)
            for name in [
                f"{k}_{suffix}" for k in FAMILIES for suffix in ("broken", "fixed")
            ] + ["safe"]:
                r = explore(pg, read(name))
                counts = (r.tried, r.passed, r.failures)
                if not r.exhausted or r.blocked or (r.failures > 0) != name.endswith("broken"):
                    raise RuntimeError((name, counts))
                if mode == "database":
                    matrix[name] = counts
                elif counts != matrix[name]:
                    raise RuntimeError("isolation changed outcomes")
                print(
                    name, *counts, "first_ms", r.first_ms, "total_ms", r.elapsed_ms, flush=True
                )
            fixture = read("holdout_fixed")
            values = []
            for _ in range(5):
                sample = explore(pg, fixture)
                if sample.verdict != "pass" or sample.passed != 20:
                    raise RuntimeError("incomplete timing sample")
                values.append(sample.elapsed_ms)
            print("20 orders, ms", values, "median", statistics.median(values), flush=True)
    with TemporaryDirectory() as folder:
        with cluster("schema") as pg:
            for name in FAMILIES:
                c = read(name + "_broken")
                for policy in ("serial", "random", "exhaustive"):
                    results = [
                        explore(pg, c, policy=policy, seed=i, limit=2)
                        for i in range(10 if policy == "random" else 1)
                    ]
                    if any(
                        r.blocked
                        or r.tried
                        != (1 if policy == "serial" else min(2, matrix[name + "_broken"][0]))
                        for r in results
                    ):
                        raise RuntimeError("incomplete control")
                    print(
                        "control",
                        name,
                        policy,
                        "detected",
                        sum(r.failures > 0 for r in results),
                        "of",
                        len(results),
                        "orders",
                        sum(r.tried for r in results),
                        flush=True,
                    )
                first = explore(pg, c).first
                if first is None:
                    raise RuntimeError("missing defect")
                reduced = reduce_failure(pg, c, first)
                export(Path(folder, name), c, first, reduced)
                print(
                    "reduced", name, size(c), size(reduced.case), reduced.attempts, flush=True
                )
        for run in range(3):
            with cluster() as pg:
                for name in FAMILIES:
                    bundle = Path(folder, name)
                    expected = json.loads((bundle / "trace.json").read_text())
                    payload = load(bundle / "replay.json", replay=True)
                    trial = execute(pg, parse(payload["case"]), tuple(payload["order"]))
                    if not trial.reproduces(Trial(**expected)):
                        raise RuntimeError("replay changed failure")
                print(f"fresh cluster {run + 1}: {len(FAMILIES)} confirmed", flush=True)
    print("elapsed_s", round(monotonic() - start, 3))


if __name__ == "__main__":
    main()
