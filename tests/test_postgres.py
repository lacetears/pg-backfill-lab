from pathlib import Path

import pytest

from backfill_lab.model import load, parse
from backfill_lab.postgres import database
from backfill_lab.runner import execute
from backfill_lab.schedule import schedules


def read(name):
    return parse(load(Path(f"cases/{name}.json")))


def test_sessions(server):
    with database(server) as db, server.connect(db) as c:
        assert c.execute(
            "SELECT current_user, inet_server_addr(),current_setting('is_superuser')"
        ).fetchone() == ("actor", None, "off")
        c.execute("CREATE TABLE ephemeral(id int)")
    with database(server) as db, server.connect(db) as c:
        assert c.execute("SELECT to_regclass('ephemeral')").fetchone() == (None,)


@pytest.mark.parametrize("name", ["stale", "cursor", "late", "retry"])
def test_paired(server, name):
    broken = read(name + "_broken")
    fixed = read(name + "_fixed")
    assert "failure" in {execute(server, broken, s).verdict for s in schedules(broken)}
    assert {execute(server, fixed, s).verdict for s in schedules(fixed)} == {"pass"}


def test_snapshot(server):
    c = read("stale_broken")
    r = execute(server, c, ("read", "audit", "edit", "copy"))
    assert r.observed == {
        "ok": False,
        "old_slot": "evening",
        "new_slot": "morning",
        "revision": 8,
    }
    assert r.trace[0]["capture"] == {"old_slot": "morning", "revision": 7}
    assert execute(server, c, next(schedules(c))).verdict == "pass"


def test_loss(server):
    case = read("cursor_broken")
    r = execute(server, case, next(schedules(case)))
    assert r.verdict == "failure" and r.observed["first_missing"] == 10
    assert next(row for row in r.trace if row["op"] == "crash")["discarded_transaction"]


def test_block(server):
    case = read("lock")
    outcomes = [execute(server, case, k) for k in schedules(case)]
    assert [r.verdict for r in outcomes] == ["pass", "inconclusive"]
    assert "LockNotAvailable" in outcomes[1].detail


def test_errors(server):
    case = read("safe")
    order = next(schedules(case))
    assert execute(server, case, order, 0).verdict == "inconclusive"
    for q in [
        "SELECT NULL::boolean",
        "SELECT 42",
        "SELECT true FROM absent",
        "SELECT true; SELECT false",
        "SELECT true FROM jobs WHERE false",
        "SELECT true, true",
        "SELECT true AS ok,repeat('x',18000) AS data WHERE false",
    ]:
        case.raw["checks"] = {"test": q}
        with pytest.raises(ValueError):
            execute(server, case, order)
    case.raw["checks"] = {"test": "SELECT pg_sleep(3)"}
    assert execute(server, case, order).verdict == "inconclusive"


def test_schema_mode_and_controls():
    from backfill_lab.postgres import cluster
    from backfill_lab.search import explore

    with cluster("schema") as pg:
        for name in ("stale", "cursor", "retry", "late", "holdout"):
            r = explore(pg, read(name + "_broken"))
            control = explore(pg, read(name + "_fixed"))
            assert r.exhausted and r.failures > 0
            assert control.verdict == "pass"
        assert explore(pg, read("safe")).verdict == "pass"
        with pg.connect("scratch", True) as admin:
            assert admin.execute(
                "SELECT count(*) FROM pg_namespace WHERE nspname LIKE 'trial_%'"
            ).fetchone() == (0,)


def test_schema_controls_replay():
    from backfill_lab.postgres import cluster
    from backfill_lab.search import explore

    with cluster("schema") as pg:
        for _ in range(5):
            assert explore(pg, read("retry_fixed")).verdict == "pass"
            assert explore(pg, read("cursor_broken")).verdict == "failure"


def test_guard_alone_misses_the_row(server):
    # A legacy writer changes only the old field. Recheck after its cutoff.
    from backfill_lab.search import explore

    broken = read("skipped_broken")
    result = explore(server, broken)
    assert result.exhausted and result.failures == result.tried == 2
    trial = result.first
    assert trial.order == ("read", "edit", "copy")
    assert trial.verdict == "failure"
    assert trial.trace[-1]["rows"] == 0
    assert trial.observed == {"ok": False, "old_slot": "late", "new_slot": None, "revision": 8}
    fixed = explore(server, read("skipped_fixed"))
    assert fixed.tried == fixed.passed == 2 and fixed.verdict == "pass"
