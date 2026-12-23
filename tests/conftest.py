import pytest

from backfill_lab.postgres import cluster


@pytest.fixture(scope="session")
def server():
    with cluster() as pg:
        yield pg
