import itertools
import random

import pytest

from backfill_lab.model import load, parse
from backfill_lab.schedule import schedules


def model():
    return {
        "name": "tiny",
        "setup": [],
        "seeds": [],
        "checks": {"ok": "SELECT true"},
        "actors": {
            "batch": [
                {"id": "a", "sql": "SELECT 1 AS v", "capture": True},
                {"id": "b", "sql": "SELECT %s", "bind": ["a.v"]},
            ],
            "edit": [{"id": "c", "sql": "SELECT 2"}],
        },
    }


def test_three():
    case = parse(model())
    assert list(schedules(case)) == [("a", "b", "c"), ("a", "c", "b"), ("c", "a", "b")]
    assert list(schedules(case, "serial")) == [("a", "b", "c")]
    for invalid in [("b", "a", "c"), ("a", "a", "c"), ("a", "b"), ("a", "b", "d")]:
        with pytest.raises(ValueError):
            case.validate_order(invalid)


def test_dags_against_permutations():
    rng = random.Random(412)
    for _ in range(40):
        ids = list("abcdef")
        rng.shuffle(ids)
        data = model()
        deps = {
            x: frozenset(y for y in ids[:i] if rng.random() < 0.42) for i, x in enumerate(ids)
        }
        data["actors"] = {
            k: [{"id": k, "sql": "SELECT 1", "after": list(d)}] for k, d in deps.items()
        }
        case = parse(data)
        expected = {
            p
            for p in itertools.permutations(ids)
            if all(p.index(y) < p.index(x) for x in ids for y in deps[x])
        }
        orders = list(schedules(case))
        randomized = list(schedules(case, "random", 82))
        assert set(orders) == set(randomized) == expected
        assert len(orders) == len(randomized) == len(expected)
        assert randomized == list(schedules(case, "random", 82))


@pytest.mark.parametrize(
    "bad",
    [
        {"after": ["b"]},
        {"after": ["missing"]},
        {"sql": ""},
        {"id": "b"},
        {"unexpected": True},
        {"bind": ["c.v"]},
        {"capture": "yes"},
        {"op": "commit"},
        {"sql": "BEGIN"},
        {"sql": None},
        {"bind": ["one"]},
    ],
)
def test_invalid(bad):
    data = model()
    data["actors"]["batch"][0].update(bad)
    with pytest.raises(ValueError):
        parse(data)


def test_json(tmp_path):
    p = tmp_path / "case.json"
    for text in ['{"a":1,"a":2}', "[]", " " * 524289]:
        p.write_text(text)
        with pytest.raises(ValueError):
            load(p)


def test_lazy_large_graph():
    data = model()
    data["actors"] = {
        x: [{"id": f"{x}{k}", "sql": "SELECT 1"} for k in range(8)] for x in "abcdefgh"
    }
    assert len(list(itertools.islice(schedules(parse(data)), 1000))) == 1000
