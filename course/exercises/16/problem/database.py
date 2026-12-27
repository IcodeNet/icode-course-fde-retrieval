"""Given: the PostgreSQL database each test runs on. Nothing to write here.

By default it is PGlite: PostgreSQL compiled to WebAssembly and run in Node.js, with pgvector, installed by
`npm run setup`. Each test run starts its own database in memory, through the course's `icode/pglite-server.mjs`, and
each test gets a fresh schema in it, so tests never see each other's tables. psycopg connects to it as to any
PostgreSQL server.

A full PostgreSQL server is optional. When COURSE_DATABASE_URL names one (`npm run database` starts one in Docker),
the tests that need separate sessions run on it; without it they skip, with the reason. PGlite serves every connection
from one session, one at a time, so it cannot show what separate sessions do.
"""

import json
import os
import shutil
import subprocess
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg
from pgvector.psycopg import register_vector
from psycopg import sql
from psycopg.rows import TupleRow
from pydantic_settings import BaseSettings, SettingsConfigDict

Connection = psycopg.Connection[TupleRow]

SEPARATE_SESSIONS = (
    "PGlite serves every connection from one session, one at a time, so this needs a full PostgreSQL server: "
    "run `npm run database` and set COURSE_DATABASE_URL"
)
NOT_INSTALLED = "PGlite is not installed. Run `npm run setup` in the course folder, then run the tests again."
SERVER_SCRIPT = Path("icode") / "pglite-server.mjs"
START_TIMEOUT_SECONDS = 30


class Settings(BaseSettings):
    """The course's settings from the environment: COURSE_DATABASE_URL names an optional full server."""

    model_config = SettingsConfigDict(env_prefix="COURSE_", extra="ignore")

    database_url: str | None = None


def course_root() -> Path:
    """The course folder: ICODE_COURSE_ROOT, which the workshop sets, or the nearest folder above with the script."""
    named = os.environ.get("ICODE_COURSE_ROOT")
    if named and (Path(named) / SERVER_SCRIPT).exists():
        return Path(named)
    for start in (Path.cwd(), Path(__file__).resolve().parent):
        for folder in (start, *start.parents):
            if (folder / SERVER_SCRIPT).exists() and (folder / "course.json").exists():
                return folder
    raise RuntimeError(NOT_INSTALLED)


@contextmanager
def pglite() -> Iterator[str]:
    """Start an in-memory PGlite database and yield its address; stop it when the block ends."""
    root = course_root()
    node = shutil.which("node")
    if node is None or not (root / "node_modules" / "@electric-sql" / "pglite-socket").exists():
        raise RuntimeError(NOT_INSTALLED)
    process = subprocess.Popen(
        [node, str(root / SERVER_SCRIPT)],
        cwd=root,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout is not None
        line = process.stdout.readline()
        if not line:
            raise RuntimeError("PGlite did not start. Run `npm run doctor` in the course folder.")
        ready = json.loads(line)
        yield f"postgresql://postgres@{ready['host']}:{ready['port']}/postgres"
    finally:
        if process.stdin is not None:
            process.stdin.close()
        try:
            process.wait(timeout=START_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


@contextmanager
def fresh_schema(url: str) -> Iterator[Connection]:
    """A connection whose tables go into a new, empty schema, dropped afterwards. pgvector is ready to use."""
    schema = f"test_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        conn.execute(sql.SQL("SET search_path TO {}, public").format(sql.Identifier(schema)))
        register_vector(conn)
        try:
            yield conn
        finally:
            if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                conn.rollback()
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
            conn.execute("SET search_path TO public")
