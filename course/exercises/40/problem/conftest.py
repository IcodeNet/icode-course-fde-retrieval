"""Given: the fixtures that give each test a database. Nothing to write here; database.py explains them."""

from collections.abc import Iterator

import pytest
from database import SEPARATE_SESSIONS, Connection, Settings, fresh_schema, pglite


@pytest.fixture(scope="session")
def pglite_url() -> Iterator[str]:
    """One PGlite database for the whole test run."""
    with pglite() as url:
        yield url


@pytest.fixture
def conn(pglite_url: str) -> Iterator[Connection]:
    """A connection to PGlite, in autocommit mode, with a fresh schema of its own."""
    with fresh_schema(pglite_url) as connection:
        yield connection


@pytest.fixture
def server_url() -> str:
    """The full PostgreSQL server's address, or a skip with the reason when there is none."""
    url = Settings().database_url
    if not url:
        pytest.skip(SEPARATE_SESSIONS)
    return url
