# Contributing

Start with the [setup and demo](README.md) and [fixture format](docs/fixtures.md). Reproduce one defect on a small synthetic table. Include the PostgreSQL version, check name, order and expected values. Never submit a dump or a raw trace from a real application.

For a scheduling change, add a counterexample to the permutation tests. For a recovery change, show the durable state immediately before the interruption, then supply a paired repair. For a reducer change, check the retained SQL effects as well as the final failure. Use a separate branch and keep the reproducer with the fix.

Run the following from the checkout after setup.

```sh
make check
make bench
```

The first command checks dependency consistency, Ruff, strict mypy and pytest. The second compares isolation strategies and fails on changed outcomes, incomplete timing samples or replay drift. Report timing samples and machine details for performance changes. The [CI job](.github/workflows/ci.yml) also installs a wheel outside the tree and runs two cases without network access inside Docker. The benchmark is a separate local check.

For changes to the demo, regenerate its terminal output using the command below and review the resulting diff. It rewrites docs/demo.cast.

```sh
.venv/bin/python -m bench.record
```

Include limitations and a test for every new verdict. Keep operational errors distinct from assertion failures.
