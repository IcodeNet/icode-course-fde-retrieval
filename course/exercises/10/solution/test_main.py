"""Tests for step 1.1. They run on PGlite, started by conftest.py; one test needs a full server and skips without it."""

import psycopg
import pytest
from database import SEPARATE_SESSIONS

from main import Report, describe, readiness, safe_dsn, server_report, skip_reason

READY = Report(
    server_version="17.6",
    server_version_num=170006,
    pglite=False,
    vector_available="0.8.1",
    vector_installed="0.8.1",
)

# safe_dsn: a connection string for logs, never with its password.


def test_a_url_without_its_password():
    assert safe_dsn("postgresql://search:not-a-real-password@db.acme.example:5432/council") == (
        "search@db.acme.example:5432/council"
    )


def test_key_value_pairs_without_the_password():
    text = "host=db.acme.example port=6543 dbname=council user=search password=not-a-real-password"
    assert safe_dsn(text) == "search@db.acme.example:6543/council"


def test_a_missing_part_is_a_dash():
    assert safe_dsn("postgresql://postgres@127.0.0.1/council") == "postgres@127.0.0.1:-/council"
    assert safe_dsn("") == "-@-:-/-"


def test_the_password_never_appears():
    for text in (
        "postgresql://search:not-a-real-password@db.acme.example/council",
        "host=db.acme.example password=not-a-real-password user=search",
    ):
        assert "not-a-real-password" not in safe_dsn(text)


def test_a_string_that_cannot_be_read_is_not_repeated():
    with pytest.raises(ValueError) as caught:
        safe_dsn("host=db.acme.example password='not-a-real-password")
    assert str(caught.value) == "the connection string cannot be read"
    assert "not-a-real-password" not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__ is True


# server_report: what the server says about itself.


def test_pglite_reports_itself(conn):
    report = server_report(conn)
    assert isinstance(report, Report)
    assert report.pglite is True
    assert report.server_version_num >= 160000
    assert report.server_version == str(conn.execute("SHOW server_version").fetchone()[0])
    assert report.vector_available is not None
    assert report.vector_installed == report.vector_available


def test_pglite_is_ready_for_the_course(conn):
    assert readiness(server_report(conn)) == []


def test_server_report_only_reads(conn):
    before = conn.execute("SELECT count(*) FROM pg_extension").fetchone()
    server_report(conn)
    assert conn.execute("SELECT count(*) FROM pg_extension").fetchone() == before
    assert conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE


def test_a_database_without_pgvector_installed(conn):
    conn.execute("DROP EXTENSION vector CASCADE")
    try:
        report = server_report(conn)
        assert report.vector_installed is None and report.vector_available is not None
        assert readiness(report) == [
            "pgvector is available and not installed in this database. Run CREATE EXTENSION vector."
        ]
    finally:
        conn.execute("CREATE EXTENSION vector")


# readiness: one line per problem.


def test_an_old_server():
    report = READY.model_copy(update={"server_version": "15.8", "server_version_num": 150008})
    assert readiness(report) == ["PostgreSQL 15.8 is older than 16. The course needs 16 or later."]


def test_version_16_is_enough():
    assert readiness(READY.model_copy(update={"server_version": "16.0", "server_version_num": 160000})) == []


def test_a_server_without_pgvector_says_only_that():
    report = READY.model_copy(update={"vector_available": None, "vector_installed": None})
    assert readiness(report) == [
        "pgvector is not available on this server. Use PGlite from `npm run setup`, or the pgvector/pgvector image."
    ]


def test_an_old_pgvector_compared_as_numbers():
    # As text, "0.10.0" sorts before "0.8.0"; as a version it is newer.
    assert readiness(READY.model_copy(update={"vector_installed": "0.10.0"})) == []
    assert readiness(READY.model_copy(update={"vector_installed": "0.7.4"})) == [
        "pgvector 0.7.4 is older than 0.8.0, which filtered searches need."
    ]


def test_a_pgvector_version_that_cannot_be_read():
    assert readiness(READY.model_copy(update={"vector_installed": "dev"})) == [
        "pgvector dev is older than 0.8.0, which filtered searches need."
    ]


def test_every_problem_in_order():
    report = Report(
        server_version="14.2",
        server_version_num=140002,
        pglite=False,
        vector_available="0.5.0",
        vector_installed="0.5.0",
    )
    assert readiness(report) == [
        "PostgreSQL 14.2 is older than 16. The course needs 16 or later.",
        "pgvector 0.5.0 is older than 0.8.0, which filtered searches need.",
    ]


# skip_reason: which tests cannot run on PGlite.


def test_pglite_cannot_show_separate_sessions(conn):
    assert skip_reason(server_report(conn)) == SEPARATE_SESSIONS


def test_a_full_server_can():
    assert skip_reason(READY) is None


def test_pglite_shares_one_session_between_connections(conn, pglite_url):
    # A setting made on one connection is seen on another: they are the same session.
    conn.execute("SET application_name = 'acme-step-1-1'")
    with psycopg.connect(pglite_url, autocommit=True) as other:
        assert other.execute("SHOW application_name").fetchone() == ("acme-step-1-1",)
    conn.execute("RESET application_name")


def test_a_full_server_keeps_sessions_apart(server_url):
    # Runs only with COURSE_DATABASE_URL; skips with SEPARATE_SESSIONS otherwise.
    with psycopg.connect(server_url, autocommit=True) as one, psycopg.connect(server_url, autocommit=True) as two:
        one.execute("SET application_name = 'acme-step-1-1'")
        assert two.execute("SHOW application_name").fetchone() != ("acme-step-1-1",)
        assert skip_reason(server_report(one)) is None


def test_describe_runs(conn):
    lines = describe(conn)
    assert lines[1] == "Ready for the course."
    assert lines[-1].startswith("Tests of separate sessions: skip.")
