# pg-backfill-lab

Test a PostgreSQL backfill while other sessions edit the same rows. The CLI runs valid statement orders in disposable databases and saves a small replay when a check fails.

## Try it

Use a non-root account on Linux or macOS, Python 3.11 or later, Make, and PostgreSQL 16 with initdb, pg_ctl, postgres and psql on PATH. No server needs to be running. From the repository root run

```sh
make setup
.venv/bin/python -m backfill_lab doctor
make demo
```

The [broken case](cases/stale_broken.json) reads “morning” at revision 7. A customer changes both fields to “evening” at revision 8. The backfill then writes its cached “morning” into the new field. Every query succeeds.

```text
FAILURE  stale_broken  (exhaustive)
4 tried, 2 passed, 2 failed, 0 inconclusive
```

The [repair](cases/stale_fixed.json) checks the revision and revisits mismatches. All five orders pass. The demo checks both exit codes. [Terminal recording](docs/demo.cast)

## Troubleshoot a failed run

Run `.venv/bin/python -m backfill_lab doctor --json` for a setup report without starting a database. It checks the account, temporary directory access, driver, conflicting connection settings and PostgreSQL tools without printing paths or environment values. Exit 2 means setup needs attention. [Triage and escalation](docs/fixtures.md#triage)

## Preserve a failure

These first two commands each return 1 because they find a violation. Choose a fresh directory for each export. The last returns 0.

```sh
.venv/bin/python -m backfill_lab explore cases/stale_broken.json --reduce --out artifacts/stale
.venv/bin/python -m backfill_lab replay artifacts/stale/replay.json
.venv/bin/python -m backfill_lab explore cases/stale_fixed.json --json
```

The bundle includes a full case, the smaller case, a trace and a labeled SQL transcript. Removing optional work shortened the example from four actor steps and four seeds to three actor steps and one seed. Actual row counts, captured values and failure diagnostics must survive reduction.

## Architecture

```mermaid
flowchart LR
    A[Fixture and checks] --> B[Dependency graph]
    B --> C[Valid step orders]
    C --> D[Independent actor connections]
    D --> E[(Temporary PostgreSQL)]
    E --> F[Committed-state assertions]
    F --> G[JSON and terminal report]
    F --> H[Re-execute smaller cases]
    H --> D
    H --> I[Replay bundle]
```

The explorer switches sessions between statements. A lock timeout or unfinished search without a failure is inconclusive. Use trusted synthetic SQL only.

## Measured results

The serial test missed the delivery race. Across five broken fixtures, all 15 replays on fresh clusters reproduced the failure. All 33 orders of their repairs and a separate safe control passed per isolation mode.

For a 20-order fixture on an Apple M3 with PostgreSQL 16.16, five runs gave medians of 2,099 ms with fresh databases and 297 ms with fresh schemas. Schema isolation is opt-in because database-wide effects can survive between trials. See the [method, individual samples and limits](docs/benchmarks.md).

A separate [legacy writer example](cases/skipped_broken.json) shows why a revision guard can still leave an empty field. The [repair](cases/skipped_fixed.json) schedules a sweep after old-only writes stop.

## Container

The image runs as the postgres OS user. The CLI creates its own cluster. No ports or database volumes are required.

```sh
docker build -t pg-backfill-lab .
docker run --rm --network none pg-backfill-lab explore cases/stale_fixed.json
```

[Fixture format and exit codes](docs/fixtures.md) · [Design and decisions](docs/design.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Release notes](CHANGELOG.md) · [MIT license](LICENSE)
