# Validation and performance

Measured December 15, 2026 on an Apple M3, 8 logical CPUs, 8 GiB RAM, macOS 27.3 arm64, Python 3.14.8, psycopg 3.3.10 and PostgreSQL 16.16. Synthetic fixtures only. The server was built from the checksum-verified PostgreSQL distribution with ICU, zlib and readline disabled. The harness used a private Unix socket, 16 MB shared buffers and one schedule at a time.

Run `make bench` after setup. The [benchmark](../bench/measure.py) requires the complete controls to pass and the deliberately defective cases to fail in both isolation modes. It compares counts across modes, then repeats each exported failure on three newly initialized clusters. Measurements below are from revision 2dfc2d0. Timings vary with host load.

## Exhaustive results

| Case | Failed / tried on broken fixture | First failure ms, database mode | Passed / tried on repair |
|---|---:|---:|---:|
| Stale copy | 2 / 4 | 212.245 | 5 / 5 |
| Cursor before work | 1 / 1 | 92.032 | 1 / 1 |
| Late insert | 3 / 4 | 78.914 | 4 / 4 |
| Retry after commit | 1 / 1 | 79.996 | 1 / 1 |
| Alternate writer and observer | 8 / 12 | 241.076 | 20 / 20 |

The separate safe control passed both orders. This gives 33 passing repair and safe-control orders per mode. The four primary scenarios supplied the initial regression suite. The variant changes the value, revision and actor graph. The repaired variant was also used during profiling, so treat this as regression coverage, not independent field evaluation. The interruption examples have only one order because their retry protocol is a single explicit actor script.

All 15 cold replays reproduced the expected check and diagnostics. Reduction counts seed statements plus actor steps. The stale fixture fell from 8 units to 4 and the variant from 6 to 5. The other three cases retained their original sizes after preserving checkpoint effects. The full benchmark took 26.377 seconds including controls, startup, reduction and independent replay. The 37-test local suite took 19.45 seconds in a separate run.

## Why run multiple orders?

The serial control uses one order. The random and deterministic controls have the same two-order cap. Random counts are detections across ten seeds, 0 through 9. The random generator shuffles ready choices, without a uniform distribution over leaves.

| Scenario | Serial detection | Random detections | First two deterministic orders |
|---|---|---:|---|
| Stale copy | Miss | 8 / 10 | Found |
| Early cursor | Found | 10 / 10 | Found |
| Late insert | Found | 10 / 10 | Found |
| Duplicate retry | Found | 10 / 10 | Found |
| Variant | Miss | 9 / 10 | Miss |

The bounded deterministic run missed the variant even though eight of its twelve orders fail. This is why truncation cannot produce a pass. The synthetic case selection and ten seeds cannot predict detection rates on other applications.

## Isolation experiment

A cProfile run at 2575b93 on the 20-order repaired variant spent 1.595 of 1.860 search seconds in database creation and cleanup, plus separate cluster startup and shutdown. To reproduce a profile on the current build use

```sh
.venv/bin/python -m cProfile -s cumulative -m backfill_lab explore cases/holdout_fixed.json
```

After one pass through the fixture matrix per mode, the benchmark repeated the same 20-order case five times using each strategy. A monotonic clock measures complete searches, including namespace construction and removal, inside a running cluster.

| Strategy | Five measurements in milliseconds | Median ms |
|---|---|---:|
| Database | 2299.736, 2099.194, 1536.778, 1658.170, 3944.696 | 2099.194 |
| Schema | 353.033, 273.247, 296.981, 281.691, 307.354 | 296.981 |

The median ratio was about 7.1 on this workload. The modes ran in sequence on the same machine. These five observations show substantial variance and cannot support tail-latency claims. The schema option gives up isolation of database-wide effects. The default remains a new database per schedule. No search orders were pruned.

## Candidate recheck

A subsequent run with 38 passing tests added the [skipped-row regression](fixtures.md#gate-a-change) outside the original timing matrix. The first failing order copied zero rows and left the new column null. Both broken orders failed, the exported failure replayed and both repaired orders passed. The unchanged five-pair matrix again produced 15 matching replays, now checking retained events too. The benchmark took 22.260 seconds and the respective 20-order medians were 1,705.091 and 260.677 ms.
