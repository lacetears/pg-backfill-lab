# pg-backfill-lab

A customer changes a delivery from morning to evening. The edit commits. A backfill that read the order a moment earlier copies **morning** into the new column. Every query succeeds, and the two versions of the app now show different delivery times.

This CLI runs SQL statements in different orders on a temporary PostgreSQL server. With `--out`, it saves the failing order and the values captured by each session.

## Reproduce the mismatch

Run as a regular user on macOS or Linux with Python 3.11+, Make and PostgreSQL 16. Put `initdb`, `pg_ctl`, `postgres` and `psql` on your PATH. The lab starts its own server. Use trusted, synthetic fixtures only.

```sh
make setup
.venv/bin/python -m backfill_lab doctor
make demo
```

The first failure is intentional. The [broken backfill](cases/stale_broken.json) fails in two of four possible orders. Here's the row from the [recorded run](docs/demo.cast).

```text
Read at read: {"old_slot": "morning", "revision": 7}
Check same_slot: {"ok": false, "old_slot": "evening", "new_slot": "morning", "revision": 8}
```

The [repair](cases/stale_fixed.json) checks the revision before copying and then revisits mismatched rows. That extra step creates a fifth possible order. All five pass.

## Replay the race

Run these commands separately. Exit code 1 means the lab found the bug. Choose a new output directory if you've already saved this example.

```sh
.venv/bin/python -m backfill_lab explore cases/stale_broken.json --reduce --out artifacts/stale
.venv/bin/python -m backfill_lab replay artifacts/stale/replay.json
```

Open `artifacts/stale/sessions.sql`. The reducer removed three unrelated rows and an audit query. What's left is one seed row and three steps.

```mermaid
sequenceDiagram
    participant Batch
    participant DB as PostgreSQL
    participant Writer
    Batch->>DB: Read the delivery window
    DB-->>Batch: morning, revision 7
    Writer->>DB: Set both fields to evening, revision 8
    Batch->>DB: Copy cached morning into the new field
```

The [reducer](backfill_lab/evidence.py) reruns each smaller case and compares the surviving steps. That matters when a deleted seed turns an update into a no-op but leaves the same final error. The [checkpoint regression](docs/design.md#evidence-and-reduction) covers this case.

## Troubleshoot a failed run

- **Exit 1** means a data check failed. Compare `trace.json` with the expected row.
- **Exit 2** means the input or execution failed. Run `.venv/bin/python -m backfill_lab doctor --json` to check local prerequisites.
- **Exit 3** means the result is inconclusive. Check the search limit and lock waits before increasing the budget.

A passing search covers the declared statement orders. The lab can't switch sessions halfway through a statement. See the [fixture guide](docs/fixtures.md) for transaction boundaries, retries and timeouts.

## Docker

```sh
docker build -t pg-backfill-lab .
docker run --rm --network none pg-backfill-lab explore cases/stale_fixed.json
```

For local development, `make check` runs the tests and static checks. In the [benchmark](docs/benchmarks.md), 15 of 15 cold replays reproduced the expected failures. Fresh schemas reduced the median time for 20 orders from 2.10 s to 0.30 s on an Apple M3. Fresh databases remain the default because database-wide changes can survive a schema reset.

[Execution model](docs/design.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [MIT license](LICENSE)
