# How a failure becomes a replay

A migration can commit successfully and leave two readers seeing different values. The [fixture](fixtures.md) names the invariant and the steps a client can take. The CLI checks committed state after each complete order.

## Architecture

```mermaid
flowchart LR
  F[JSON fixture] --> V[Validate data and dependencies]
  V --> G[Actor chains and cross-actor DAG]
  G --> S[Bounded schedule generator]
  S --> R[SQL session coordinator]
  R --> P[(Disposable PostgreSQL)]
  P --> O[Assertions and trace]
  O --> J[CLI and JSON result]
  O --> D[Failure reducer]
  D --> R
  D --> B[Case file and SQL transcript]
```

The model validates identifiers, captures, parameter references and transaction state. The scheduler knows only dependencies. The database layer owns initialization, isolation, reconnection and teardown. The coordinator owns captured client state, step dispatch, transaction observations and assertions. The reduction layer proposes smaller cases and validates each by running it. The CLI owns output, limits, artifact creation and exit status.

```mermaid
sequenceDiagram
  participant E as Explorer
  participant B as Backfill session
  participant W as Writer session
  participant DB as PostgreSQL
  E->>B: Read batch
  B->>DB: SELECT old value and revision
  DB-->>B: morning, 7
  B-->>E: Capture row
  E->>W: Live edit
  W->>DB: Commit both values and revision 8
  E->>B: Bind captured value
  B->>DB: Commit cached morning
  E->>DB: Compare old and new fields
  DB-->>E: False, evening, morning
  E->>E: Replay smaller case in isolation
```

## From actor steps to a schedule

Every step is a node. It depends on the preceding step by the same actor, its explicit after list and each producer named by a bound parameter. Validation repeatedly removes nodes with no remaining prerequisites. If nodes remain but none are ready, the case is cyclic and cannot execute.

The scheduler keeps a path and a set of completed IDs. At each prefix it visits every step whose prerequisites are satisfied, appends it, recurses and undoes the append. This is exhaustive because any valid next node is in that list. Each leaf corresponds to a unique order because step IDs are unique. The serial control picks the first ready step. The random control shuffles ready lists with a local seed and backtracks without replacement. It does not sample orders uniformly.

For n steps and e dependencies, each visited prefix scans at most O(n + e) state. Traversing P prefixes costs O(P(n + e)) before database work. The stack retains the current path and up to n lists of ready choices, O(n² + e) space. Interleaving independent chains of sizes a and b gives (a+b)!/(a!b!) orders. A budget limits leaves. One extra lookahead can distinguish an exact fit from truncation. There is no assumption that two SQL statements commute.

## Running a history

The server is initialized in a random private directory under /tmp. It accepts no TCP connections. A harness administrator creates a fresh database from template0 for each order. Setup and actor SQL run as a separate nonsuperuser role with schema creation privileges. Each actor keeps one connection. Parameter values come from rows retained in the Python coordinator. A crash closes the actor connection and starts a new one. Open work rolls back. The harness still knows past observations, so model a real restart by rereading the durable cursor.

Each SQL step completes before the next dispatch. An explicit transaction can still hold locks between dispatches. The lock example has two valid orders after the holder writes. Committing first allows both writes. Trying the second update first hits the 150 ms lock timeout. The latter order is inconclusive. It would be incorrect to call this a failed data invariant.

Checks execute in a new read-only observer transaction. The first column must be boolean, never null. A false value records the named failure and all diagnostic columns. The coordinator closes all sessions and drops the trial database even on ordinary exceptions. A whole-cluster stop follows the search. A hard kill of the harness can leave a PostgreSQL process and files. Isolate the job and supervise it in CI. Closing an actor connection is a client interruption, not a test of storage durability after a power loss.

## Evidence and reduction

A failure report preserves the first failing order even when the explorer continues. Use a new directory for each export. The CLI refuses to overwrite an existing directory. The directory is owner-only by default. Its contents are executable test data.

| File | Purpose |
|---|---|
| original.json | Whole input and first failing order |
| replay.json | Confirmed smaller case and projected order, or the original case without reduction |
| trace.json | Steps, rendered SQL, captures, affected row counts and first failed check |
| sessions.sql | Ordered SQL with session labels and reconnect instructions |

The last file is a manual multi-session transcript. Open a separate session per named actor using the same empty scratch database. Run setup once. Follow the numbered blocks in order and send each block to the named session. On a crash, close the session without a commit and reconnect. Run the final checks in a separate observer. For a case with only ordinary autocommit SQL and no session-specific behavior, the transcript can also run as a single psql script. The fixture and exact order in replay.json are the automated reproduction. Captures are reread on each replay.

The reducer starts from the original failure. It cuts chunks of seed statements and explicitly optional SQL steps, dropping their positions from the order. It rejects empty actors, missing prerequisites, invalid transaction state and SQL errors. Candidates run in fresh databases or schemas. The CLI confirms the result in a fresh database. Accept only the same first failed assertion with equal diagnostic values. The trace for every surviving step must also match, including row counts, bound SQL and captured values. Retain at least one required step in each actor. Narrow the chunks to singleton removals before stopping, unless the time or 64-attempt budget intervenes. A final confirmation is mandatory before export. A changed diagnostic means the reproduction has changed even if the assertion still fails.

This is a bounded deletion search, not a proof of global minimality. It never rewrites SQL, changes the order of remaining steps or removes setup, checks or structural operations. Keep key operations mandatory. A weak invariant can admit an unrelated failure with identical diagnostics. Compare the JSON search report with the reduced trace. A failed confirmation is an error and never produces a passing verdict.

### A misleading reduction caught in validation

In the early cursor case, deleting the initial progress row left the same job missing at the end. Without that row the checkpoint update affected zero rows, and a later scalar subquery yielded NULL. The original failure came from committing the checkpoint before the work. Matching only the final assertion would have exported a different bug. Two regression tests now check the necessary seed state in cursor and late-insert histories. Keeping the original row counts on retained steps prevents both incorrect reductions.

## Architecture decisions

### 0001 · Typed Python and psycopg

A test author needs readable SQL and fast failure diagnosis. A C++ extension would add ABI and deployment work. Shell scripts make retaining typed capture values awkward. Use typed Python, psycopg for protocol handling, and pytest for checks. Implement scheduling, retries, replay and minimization in the project. Database startup and round trips may dominate. Profile before changing language. Revisit if scheduler CPU dominates real cases.

### 0002 · Real disposable clusters

Transaction isolation and connection failure cannot be checked with mocked rows. Reusing a user DSN risks touching real data. Docker alone would exclude hosts without a daemon. Use local initdb and postgres on a fresh Unix socket with TCP disabled. Use a dedicated test role and independent per-schedule state. This requires PostgreSQL binaries, POSIX and an unprivileged OS user. Provide a container option for portability. Revisit when testing multi-server failover or a Windows deployment.

### 0003 · Enumerate visible boundaries

Random delays make a bad outcome hard to replay. General reductions are unsafe when SQL contains unknown reads or triggers. Enumerate topological orders with stable tie breaking, keep seeded random and serial controls and report a cap as partial. Preserve each actor's explicit transactions across steps. Lock waits that prevent further dispatch remain inconclusive. This sacrifices internal query interleavings and can cost factorial time. Revisit when independent effects can be proved or a richer lock scheduler is justified.

### 0004 · Explicit retry scripts

A generic retry loop obscures whether a checkpoint was committed. Use structural begin, commit, rollback and crash operations, with SQL for the durable cursor and recovery logic. Tests distinguish connection loss inside a transaction from losing the response after commit. The author must spell out the retry protocol. Revisit for native proxy-level fault injection when packet timing is itself under investigation.

### 0005 · Re-execute reduced cases

The smallest SQL file is useless if it fails differently. Keep setup and checks stable, reduce individual seed statements and explicitly optional SQL steps, and require repeated reproduction of the same failure identity. Use chunk reduction followed by single deletions and a hard rerun budget. Preserve dependencies even if this leaves a larger case. The result is not guaranteed globally minimal. Revisit when reruns dominate CI or semantic SQL rewrites become necessary.

### 0006 · Opt-in schema reuse

Profiling a 20-order search attributed 1.595 of 1.860 seconds to entering and leaving the per-database scope. Repeating cluster initialization on every schedule would add even more startup work. Sharing a connection or wrapping all steps in a transaction would invalidate the very commit boundaries under test.

Keep an independent database per order by default. Offer an explicit schema mode for fixtures consisting of unqualified schema-local tables, indexes and ordinary DML. It uses a separate schema and fresh actor connections for each order inside a disposable scratch database. Set search_path to the generated schema and drop it after disconnect. Never share an actor connection. Confirm exported failures in a fresh database and replay them under the default isolation.

Database-wide changes, explicit schema names, extensions, advisory state and search path manipulation can defeat this assumption. A faster result is useful only for reviewed compatible fixtures. Revisit when real workloads require both database-wide objects and shorter startup time. Consider concurrent independent databases before trying to prune SQL schedules.
