# Release notes

## v0.1.0-rc.1 · 2026-12-15

The Python wheel version is 0.1.0rc1.

- Diagnose local setup with `doctor --json` before starting a cluster.
- Explore dependency-respecting orders across separate PostgreSQL sessions. Compare exhaustive traversal with serial and seeded controls.
- Model transaction loss and retry explicitly. Distinguish data failures, operational errors and incomplete coverage.
- Export original and reduced cases, a trace and a session-by-session SQL transcript. Reduction now preserves retained statement effects, correcting an early bug that could turn a checkpoint update into a no-op.
- Include six pairs of examples, a safe control and a lock case. The [benchmark](docs/benchmarks.md) covers five pairs. The [legacy writer regression](cases/skipped_broken.json) exercises the skipped-row case separately.
- Keep database isolation as the default. The faster schema option requires reviewed, schema-local queries.

Target Linux or macOS with PostgreSQL 16. One statement executes at a time. See [operating limits](docs/fixtures.md#triage) before using a result to gate a migration.
