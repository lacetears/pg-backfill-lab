# Writing a fixture

Start with a single postcondition that would expose stale data. Use a small synthetic table and one actor per independently connected client. Model each scheduling point as a statement, or a structural operation. This example is executable as [cases/stale_broken.json](../cases/stale_broken.json) with three additional rows and an optional audit step.

```json
{
  "name": "delivery_window",
  "setup": ["CREATE TABLE delivery(id int PRIMARY KEY, old_slot text, new_slot text, revision int)"],
  "seeds": ["INSERT INTO delivery VALUES (1,'morning',NULL,7)"],
  "actors": {
    "batch": [
      {"id":"read","sql":"SELECT old_slot,revision FROM delivery WHERE id=1","capture":true},
      {"id":"copy","sql":"UPDATE delivery SET new_slot=%s WHERE id=1","bind":["read.old_slot"]}
    ],
    "writer": [
      {"id":"edit","sql":"UPDATE delivery SET old_slot='evening',new_slot='evening',revision=revision+1 WHERE id=1"}
    ]
  },
  "checks": {
    "same_slot":"SELECT old_slot IS NOT DISTINCT FROM new_slot AS ok, old_slot, new_slot, revision FROM delivery WHERE id=1"
  }
}
```

The three orders place edit before read, between read and copy or after copy. The middle order makes the check return false. A fixed copy can compare revision against a second bound parameter. A reconciliation step must revisit skipped rows unless the writer already maintains both fields. The example in the repository does both.

## Format

All five top-level fields are required. Use unique JSON keys. IDs start with an ASCII letter and continue with at most 62 letters, digits, underscores or hyphens. Step IDs are global. File limit 512 KiB, or 1 MiB for a replay bundle.

| Field | Contract |
|---|---|
| name | An identifier for the report. |
| setup | Up to 64 single statements. Schema, prerequisite rows and any state essential to the meaning of the test go here. |
| seeds | Up to 128 removable statements. Put one row per statement for row-level reduction. |
| actors | One to eight named, nonempty step arrays. At most 64 total steps. JSON insertion order breaks ties. |
| checks | One to sixteen named read-only queries in order. Each returns exactly one row. First column is a non-null boolean. Remaining uniquely named columns identify the failure. |

A SQL step has id, sql and optionally after, bind, capture and optional. The after array names steps that must complete first. Each positional %s consumes one producer.column entry from bind, up to 32 per step. Use psycopg parameter syntax, including %% for literal percent when binding. Use an alias matching the identifier grammar for each referenced column. Capturing requires exactly one row with unique column names. The typed values stay with the coordinator. JSON diagnostics convert non-native types such as dates to strings. Use explicit casts for ambiguous SQL parameter types. An optional step may be deleted if the resulting history still validates and preserves the retained trace. Do not mark the action under investigation optional.

A structural step has id, op and optionally after. Use begin, commit, rollback or crash. Structural steps cannot be optional. Transactions must be balanced per actor. The cursor fixture shows client loss with a transaction still open. The retry fixture commits first and simulates a lost acknowledgment by closing and replaying. Neither injects a server power failure.

Use one statement per SQL field, at most 16,384 characters of SQL. Limit captures and failing diagnostic rows to 16 KiB of serialized data. Prefer small scalar outputs. The driver can buffer large query results before these checks. The limits do not bound an arbitrary query's memory use.

## Command and result contract

Run from the checkout with the virtual environment, or use pg-backfill-lab after installing the package.

| Option | Meaning |
|---|---|
| explore FILE | Try valid orders. Default is exhaustive with up to 100 trials. |
| --limit N | Allow 1 through 10,000 orders. A pending order beyond the budget prevents a pass. |
| --policy serial, random or exhaustive | Choose the first valid order, shuffled traversal without replacement, or stable depth-first traversal. A serial success on a multi-order case is inconclusive. |
| --seed N | Seed for random traversal. Preserve the exact order for cross-version replay. |
| --isolation database or schema | New database per schedule by default. Use schema only for reviewed schema-local fixtures. |
| --out DIR and --reduce | Export only on failure. Reduction is optional and requires an output directory that does not yet exist. |
| replay FILE | Read a case and its exact order. A passing replay speaks only for that order. |
| --seconds S | Soft limit above zero and at most 600 seconds, default 60. Search and optional reduction each get this much time, plus setup, confirmation and teardown. |
| --json | Print a machine-readable report. Invalid CLI syntax follows argparse conventions. |

The JSON report includes verdict, name, policy, isolation, seed, limit, PostgreSQL numeric version, tried, passed, failures, blocked, exhausted, first failure, first unresolved trial, time to first failure and elapsed search milliseconds. The blocked count includes timeouts as well as lock conflicts. Exhausted means the requested order space ran out. It can be true with unresolved trials. Search time excludes cluster startup, reduction and final confirmation.

| Exit | Meaning |
|---:|---|
| 0 | Complete pass in the stated scope. |
| 1 | At least one check failed. This takes precedence over incomplete coverage. |
| 2 | Invalid case, SQL error, unavailable dependency or operational error. |
| 3 | No failure observed and coverage remains incomplete, blocked or timed out. |

For CI, require zero on fixed cases. When testing the detector itself, require exactly one on a deliberately broken case and check the assertion name. A nonzero return alone could mean that the database never started.

## Triage

Run the following from the checkout after setup.

```sh
.venv/bin/python -m backfill_lab doctor --json
```

A passing setup check only confirms local prerequisites. Run `make demo` to exercise server startup and a known repair. If setup fails, record the issue key and the affected OS. Check the active environment and PATH before reinstalling anything. For a permissions problem, escalate to the machine owner with the failing check and account type. Do not grant broad write access or switch to root.

For an application failure, record the exit code, affected check and whether the same synthetic replay fails. Send a minimal reviewed reproduction to the migration owner. Keep customer values, connection details and full environment dumps out of tickets. Confirm the fix using both the original failing case and a repaired control.

## Gate a change

Build a small paired case with synthetic data. Set a realistic migration boundary. In the [legacy writer case](../cases/skipped_broken.json), the writer can change only the old column after the batch reads. If it runs before the guarded copy, the copy affects zero rows. If it runs afterward, the copy becomes stale. Both orders fail. In the [repair](../cases/skipped_fixed.json), the last sweep depends on the last old-only writer. That dependency represents a deployment cutoff. Without a real cutoff the example cannot establish that later edits stay consistent.

```sh
.venv/bin/python -m backfill_lab explore cases/skipped_fixed.json --json
.venv/bin/python -m backfill_lab explore cases/lock.json
.venv/bin/python -m backfill_lab explore cases/safe.json --limit 1
```

Expect exit 0, then 3 and 3. Run the examples individually. The lock case exhausts two orders but one cannot finish. The safe case uses up its one-order budget with another order unseen. Inspect both blocked and exhausted in a JSON report. Keep incomplete results visible. Raise the order limit only after estimating the graph size.

Use [the workflow](../.github/workflows/ci.yml) as a reference. Require zero on the repair. Deliberately broken cases must produce exit 1 with the expected check. Verify replay from a fresh cluster before relying on reduced evidence. Retain only reviewed synthetic artifacts.

## Common failures

| Symptom | Response |
|---|---|
| initdb or pg_ctl cannot start | Confirm PATH, non-root execution, temporary space and shared memory permissions. Check for inherited service or host address settings. |
| Check has zero rows | Use an aggregate or EXISTS to report missing rows explicitly. Keep the leading column boolean and give diagnostics unique aliases. |
| An order times out | Inspect the unresolved step and held locks. Each SQL statement has a two-second default timeout and lock waits have 150 ms. A single order has a soft 15-second ceiling. Waiting for a later dispatch may require a different model. |
| Evidence already exists or writing failed | Choose a new owner-only destination. Ignore incomplete bundles. Keep any earlier successful export intact. |
| Replay differs | Check clock, random values, sequences, implicit search paths and hidden state. Remove nondeterminism and run with database isolation. |
| Harness was killed | An abrupt kill can bypass cleanup. Check for a surviving postgres process and match its data directory to the interrupted job before stopping that specific cluster. Discard the isolated runner after the job. Never target a shared server. |

For larger suites, distribute independent fixtures across workers with separate clusters and resource budgets. Partitioning a single graph by disjoint prefixes would also require merging completeness and unresolved counts. Avoid pruning schedules until a sound dependency model is available.
