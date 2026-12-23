PY = .venv/bin/python
LAB = $(PY) -m backfill_lab
.PHONY: setup demo check test bench

setup:
	python3 -m venv .venv
	$(PY) -m pip install -r dev.txt

demo:
	@rc=0; $(LAB) explore cases/stale_broken.json || rc=$$?; test "$$rc" = 1
	@$(LAB) explore cases/stale_fixed.json

test:
	$(PY) -m pytest -q

check:
	$(PY) -m pip check
	.venv/bin/ruff check backfill_lab tests bench
	.venv/bin/ruff format --check backfill_lab tests bench
	$(PY) -m mypy backfill_lab bench
	$(MAKE) test

bench:
	$(PY) -m bench.measure
