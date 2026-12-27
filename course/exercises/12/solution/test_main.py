"""Tests for step 1.2. Each test gets a fresh schema in PGlite (conftest.py)."""

import psycopg
import pytest

from main import DOCUMENTS_SQL, LEDGER_SQL, Migration, MigrationError, apply_migrations, migrations, passages_migration


def tables(conn):
    rows = conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema() ORDER BY 1"
    ).fetchall()
    return [name for (name,) in rows]


def ledger(conn):
    return conn.execute("SELECT version, name FROM schema_migrations ORDER BY version").fetchall()


@pytest.fixture
def council(conn):
    """The schema, with one document and one version to hang passages on."""
    apply_migrations(conn, migrations())
    conn.execute("INSERT INTO documents (id, title, audience) VALUES ('POL-HSG-014', 'Housing allocations', 'public')")
    conn.execute("INSERT INTO document_versions VALUES ('POL-HSG-014', 3, '2026-04-01')")
    return conn


def add_passage(conn, anchor="p4", body="To join the housing register you must have lived in Acme Vale.", version=3):
    conn.execute("INSERT INTO passages VALUES ('POL-HSG-014', %s, %s, %s)", (version, anchor, body))


# apply_migrations: once each, in order, never edited.


def test_a_fresh_database_gets_every_migration_in_order(conn):
    assert apply_migrations(conn, migrations()) == ["documents", "passages"]
    assert tables(conn) == ["document_versions", "documents", "passages", "schema_migrations"]
    assert ledger(conn) == [(1, "documents"), (2, "passages")]


def test_a_second_run_applies_nothing(conn):
    apply_migrations(conn, migrations())
    assert apply_migrations(conn, migrations()) == []
    assert ledger(conn) == [(1, "documents"), (2, "passages")]


def test_the_order_given_does_not_matter(conn):
    assert apply_migrations(conn, list(reversed(migrations()))) == ["documents", "passages"]


def test_a_new_migration_is_applied_on_its_own(conn):
    apply_migrations(conn, migrations()[:1])
    assert tables(conn) == ["document_versions", "documents", "schema_migrations"]
    assert apply_migrations(conn, migrations()) == ["passages"]


def test_the_ledger_keeps_each_checksum(conn):
    apply_migrations(conn, migrations())
    stored = dict(conn.execute("SELECT version, checksum FROM schema_migrations").fetchall())
    assert stored == {m.version: m.checksum for m in migrations()}


@pytest.mark.parametrize("versions", [[1, 3], [2, 3], [1, 1, 2], [0, 1]])
def test_gaps_and_repeats_are_refused_before_anything_runs(conn, versions):
    wanted = [Migration(version=v, name=f"m{i}", sql=f"CREATE TABLE m{i} (id integer)") for i, v in enumerate(versions)]
    with pytest.raises(MigrationError) as caught:
        apply_migrations(conn, wanted)
    assert str(caught.value) == (f"migrations must be numbered 1 to n, with no gaps or repeats: {sorted(versions)}")
    assert tables(conn) == []


def test_an_edited_migration_is_refused_and_nothing_new_runs(conn):
    apply_migrations(conn, migrations()[:1])
    edited = [
        Migration(version=1, name="documents", sql=DOCUMENTS_SQL + "\n-- a quick fix"),
        migrations()[1],
    ]
    with pytest.raises(MigrationError) as caught:
        apply_migrations(conn, edited)
    assert str(caught.value) == "migration 1 (documents) has changed since it was applied"
    assert "passages" not in tables(conn)


def test_a_migration_applied_here_and_missing_from_the_code_is_refused(conn):
    apply_migrations(conn, migrations())
    with pytest.raises(MigrationError) as caught:
        apply_migrations(conn, migrations()[:1])
    assert str(caught.value) == "migration 2 is applied here and missing from the code"


def test_a_failing_migration_leaves_no_trace_and_keeps_the_ones_before(conn):
    broken = Migration(version=2, name="broken", sql="CREATE TABLE half_made (id int); SELECT * FROM no_such_table;")
    with pytest.raises(psycopg.Error):
        apply_migrations(conn, [migrations()[0], broken])
    assert tables(conn) == ["document_versions", "documents", "schema_migrations"]
    assert ledger(conn) == [(1, "documents")]
    assert conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE


def test_a_migration_and_its_ledger_row_commit_together(conn):
    # PostgreSQL text cannot hold the character \x00, so this ledger row cannot be written. The table the migration
    # made in the same transaction must not survive it.
    bad = Migration(version=2, name="t2\x00", sql="CREATE TABLE t2 (id integer)")
    with pytest.raises((psycopg.Error, ValueError)):
        apply_migrations(conn, [migrations()[0], bad])
    assert "t2" not in tables(conn)
    assert ledger(conn) == [(1, "documents")]


def test_the_ledger_is_created_once(conn):
    conn.execute(LEDGER_SQL)
    assert apply_migrations(conn, migrations()) == ["documents", "passages"]


# passages_migration: rows a citation can rely on.


def test_a_passage_needs_its_version(council):
    add_passage(council)
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        add_passage(council, version=2)


def test_one_row_per_document_version_and_anchor(council):
    add_passage(council)
    with pytest.raises(psycopg.errors.UniqueViolation):
        add_passage(council, body="A second paragraph with the same anchor.")


@pytest.mark.parametrize("anchor", ["p0", "p04", "P4", "4", "", "p", "p4a", " p4"])
def test_an_anchor_is_p_and_a_whole_number_from_1(council, anchor):
    with pytest.raises(psycopg.errors.CheckViolation):
        add_passage(council, anchor=anchor)


@pytest.mark.parametrize("anchor", ["p1", "p9", "p10", "p125"])
def test_good_anchors(council, anchor):
    add_passage(council, anchor=anchor)


@pytest.mark.parametrize("body", ["", "   ", "\t\n"])
def test_a_body_is_not_blank(council, body):
    with pytest.raises(psycopg.errors.CheckViolation):
        add_passage(council, body=body)


def test_every_column_is_required(council):
    for column in ("document_id", "version", "anchor", "body"):
        values = {"document_id": "'POL-HSG-014'", "version": "3", "anchor": "'p7'", "body": "'Text.'"}
        values[column] = "NULL"
        with pytest.raises((psycopg.errors.NotNullViolation, psycopg.errors.CheckViolation)):
            council.execute(f"INSERT INTO passages VALUES ({', '.join(values.values())})")


def test_the_columns_and_their_types(council):
    rows = council.execute(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name = 'passages' ORDER BY ordinal_position"
    ).fetchall()
    assert rows == [("document_id", "text"), ("version", "integer"), ("anchor", "text"), ("body", "text")]


def test_deleting_a_version_deletes_its_passages(council):
    add_passage(council)
    add_passage(council, anchor="p5", body="Another paragraph.")
    try:
        council.execute("DELETE FROM document_versions WHERE document_id = 'POL-HSG-014' AND version = 3")
    except psycopg.errors.ForeignKeyViolation:
        pytest.fail("deleting a version must delete its passages, not be refused")
    assert council.execute("SELECT count(*) FROM passages").fetchone() == (0,)


def test_the_migration_is_a_string_of_sql():
    assert "CREATE TABLE passages" in passages_migration()
