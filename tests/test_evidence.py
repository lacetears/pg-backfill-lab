import json
import subprocess
import sys
from pathlib import Path

import pytest

from backfill_lab.evidence import reduce_failure, size, without
from backfill_lab.model import load, parse
from backfill_lab.postgres import database
from backfill_lab.search import explore


def case(name):
    return parse(load(Path(f"cases/{name}.json")))


def cli(*args, code=0):
    result = subprocess.run(
        [sys.executable, "-m", "backfill_lab", *args, "--json"],
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert result.returncode == code, (result.stdout, result.stderr)
    return json.loads(result.stdout)


def test_limits(server):
    c = case("safe")
    partial = explore(server, c, limit=1)
    assert partial.verdict == "inconclusive" and not partial.exhausted
    assert explore(server, c, limit=2).verdict == "pass"
    assert explore(server, c, policy="serial").verdict == "inconclusive"
    assert explore(server, c, policy="random", limit=2).verdict == "pass"
    assert explore(server, c, seconds=1e-9).verdict == "inconclusive"
    locked = explore(server, case("lock"))
    assert locked.verdict == "inconclusive" and locked.exhausted
    assert locked.blocked == locked.passed == 1
    failed = explore(server, case("stale_broken"), limit=2)
    assert failed.verdict == "failure" and not failed.exhausted


def test_reducer(server):
    c = case("stale_broken")
    first = explore(server, c).first
    assert first
    assert reduce_failure(server, c, first, budget=1).budget_hit
    shrunk = reduce_failure(server, c, first)
    assert size(c) == 8 and size(shrunk.case) == 4
    assert shrunk.trial.identity() == first.identity()
    assert shrunk.trial.order == ("read", "edit", "copy")
    assert len(shrunk.case.raw["seeds"]) == 1
    with pytest.raises(ValueError):
        without(c, first.order, set(), {"read"})


def test_diagnostics_must_survive(server):
    c = case("stale_broken")
    c.raw["checks"] = {"rows": "SELECT false AS ok, count(*) AS total FROM delivery"}
    first = explore(server, c, limit=1).first
    shrunk = reduce_failure(server, c, first)
    assert len(shrunk.case.raw["seeds"]) == 4


def test_cli_export_replay(tmp_path, server):
    bundle = tmp_path / "bundle"
    first = cli("explore", "cases/stale_broken.json", "--out", bundle, "--reduce", code=1)
    assert first["evidence"]["after"] == 4
    for name in ("original", "replay"):
        again = cli("replay", bundle / f"{name}.json", code=1)
        assert again["first"]["observed"] == first["first"]["observed"]
    # This example uses only autocommit statements, so it can also run in psql.
    with database(server) as db:
        result = subprocess.run(
            [
                "psql",
                "-XAt",
                "-v",
                "ON_ERROR_STOP=1",
                "-h",
                server.socket,
                "-U",
                "actor",
                "-p",
                "5432",
                "-d",
                db,
                "-f",
                bundle / "sessions.sql",
            ],
            capture_output=True,
            check=True,
            text=True,
            timeout=10,
        )
        assert "f|evening|morning|8" in result.stdout
    assert cli("explore", "cases/stale_fixed.json")["passed"] == 5
    assert cli("explore", "cases/safe.json", "--limit", "1", code=3)["tried"] == 1
    assert cli("explore", "cases/safe.json", "--out", bundle, code=2)["verdict"] == "error"


def test_invalid_replay(tmp_path):
    p = tmp_path / "invalid.json"
    p.write_text(json.dumps({"case": case("safe").raw, "order": ["fill", "fill"]}))
    assert cli("replay", p, code=2)["verdict"] == "error"
    assert cli("explore", tmp_path / "missing", code=2)["verdict"] == "error"
    assert cli("explore", "cases/safe.json", "--reduce", code=2)["verdict"] == "error"


def test_rollback_and_binding(server):
    data = case("safe").raw
    data["actors"] = {
        "batch": [
            {"id": "start", "op": "begin"},
            {"id": "fill", "sql": "UPDATE jobs SET copied=true"},
            {"id": "abort", "op": "rollback"},
            {"id": "read", "sql": "SELECT 'O''Neill'::text AS value", "capture": True},
            {
                "id": "bound",
                "sql": "SELECT %s::text AS v",
                "bind": ["read.value"],
                "capture": True,
            },
        ]
    }
    r = explore(server, parse(data))
    assert r.verdict == "failure"
    assert "O''Neill" in r.first.trace[-1]["sql"]
    assert r.first.trace[-1]["capture"]["v"] == "O'Neill"
    data["actors"]["batch"][-1]["bind"] = ["read.missing"]
    with pytest.raises(ValueError, match="bound field"):
        explore(server, parse(data))


def test_no_remote_connection(monkeypatch):
    from backfill_lab.postgres import cluster

    monkeypatch.setenv("PGHOSTADDR", "127.0.0.1")
    with pytest.raises(RuntimeError, match="unset"), cluster():
        pytest.fail("external host override was accepted")


@pytest.mark.parametrize("family", ["cursor", "late"])
def test_keep_checkpoint_preconditions(server, family):
    fixture = case(family + "_broken")
    reduced = reduce_failure(server, fixture, explore(server, fixture).first)
    seed_state = reduced.case.raw["setup"] + reduced.case.raw["seeds"]
    assert "INSERT INTO progress VALUES (0)" in seed_state
    assert "INSERT INTO jobs(id) VALUES (10)" in seed_state


def test_connection_lost_does_not_count_as_violation(server):
    fixture = case("safe").raw
    fixture["actors"]["one"][0]["sql"] = "SELECT pg_terminate_backend(pg_backend_pid())"
    with pytest.raises(ValueError, match="fill:"):
        explore(server, parse(fixture))
    assert explore(server, case("safe")).verdict == "pass"


def test_cli_write_error(tmp_path):
    p = tmp_path / "not-a-directory"
    p.write_text("sentinel")
    r = cli("explore", "cases/retry_broken.json", "--out", p / "file", code=2)
    assert r["verdict"] == "error"
    assert p.read_text() == "sentinel"
