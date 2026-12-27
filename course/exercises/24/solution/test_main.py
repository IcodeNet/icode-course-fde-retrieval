"""Tests for step 2.3. The council in PGlite (council.py), with row-level security added by the step's migration.

PGlite runs every query as the superuser "postgres", which row-level security never limits; as_person switches to the
search role for one transaction, which it does limit. Roles belong to the whole server, so the migration can run once
per test schema on the same PGlite.
"""

import psycopg
import pytest
from council import CABINET, HOUSING, POLICY, PROPERTY, RESIDENT, create_council
from database import fresh_schema, pglite

from main import (
    IN_TRANSACTION,
    ROLE,
    ROLE_REFUSED,
    SEARCH_TABLES,
    VIEW_PROBLEM,
    as_person,
    forgetful_search,
    rls_migration,
    rls_problems,
)

DEPOT = "Is the Mill Lane depot being sold"


@pytest.fixture
def db(conn):
    create_council(conn)
    conn.execute(rls_migration())
    yield conn
    # Whatever a test left behind, the next test starts as the connection's own user, so one mistake fails one test.
    conn.execute("RESET ROLE")


def visible(db, groups):
    rows = db.execute(
        "SELECT id FROM documents WHERE current_version IS NOT NULL AND may_see(audience, allowed, %s)", (groups,)
    ).fetchall()
    return {d for (d,) in rows}


def current_user(db):
    return db.execute("SELECT current_user").fetchone()[0]


# The second lock: a query that forgets its filter still gets only what the person may see.


def test_a_forgotten_filter_gives_a_resident_only_public_documents(db):
    with as_person(db, RESIDENT):
        found = forgetful_search(db, DEPOT, 10)
    assert len(found) == 10 and set(found) <= visible(db, RESIDENT)


def test_each_person_gets_what_they_may_see(db):
    for groups in (HOUSING, PROPERTY, CABINET, POLICY):
        with as_person(db, groups):
            found = set(forgetful_search(db, DEPOT, 20))
            documents = {d for (d,) in db.execute("SELECT id FROM documents").fetchall()}
        assert found <= visible(db, groups)
        assert documents == visible(db, groups)


def test_every_table_is_limited_not_only_documents(db):
    with as_person(db, RESIDENT):
        for table in ("document_versions", "passages", "passage_embeddings"):
            ids = {d for (d,) in db.execute(f"SELECT DISTINCT document_id FROM {table}").fetchall()}
            assert ids == visible(db, RESIDENT), table


def test_without_the_role_the_owner_sees_everything(db):
    # The connection's own user is the superuser, which row-level security does not limit: the reason for as_person.
    assert len(forgetful_search(db, DEPOT, 10)) == 10
    assert any(d.startswith("CAB-2026-PROP-") for d in forgetful_search(db, DEPOT, 10))


def test_a_withdrawn_document_is_hidden_from_everyone(db):
    db.execute("UPDATE documents SET current_version = NULL WHERE id = 'POL-WST-002'")
    with as_person(db, PROPERTY):
        assert db.execute("SELECT count(*) FROM documents WHERE id = 'POL-WST-002'").fetchone() == (0,)


def test_no_setting_at_all_means_a_resident(db):
    with db.transaction():
        db.execute(f"SET LOCAL ROLE {ROLE}")
        ids = {d for (d,) in db.execute("SELECT id FROM documents").fetchall()}
    assert ids == visible(db, RESIDENT)


def test_no_setting_ever_made_in_the_session_means_a_resident():
    # A new database, so app.groups has never been set in this session: the policy must read it with missing_ok.
    with pglite() as url, fresh_schema(url) as fresh:
        create_council(fresh)
        fresh.execute(rls_migration())
        try:
            with fresh.transaction():
                fresh.execute(f"SET LOCAL ROLE {ROLE}")
                ids = {d for (d,) in fresh.execute("SELECT id FROM documents").fetchall()}
        except psycopg.Error:
            pytest.fail("the policy must read app.groups with current_setting('app.groups', true)")
        assert ids == visible(fresh, RESIDENT)


def test_as_person_refuses_to_run_inside_an_open_transaction(db):
    with db.transaction():
        with pytest.raises(RuntimeError) as caught:
            with as_person(db, PROPERTY):
                pass
        assert str(caught.value) == IN_TRANSACTION
        assert current_user(db) == "postgres"


def test_the_search_role_cannot_change_anything(db):
    for statement in (
        "UPDATE documents SET audience = 'public'",
        "DELETE FROM passages",
        "INSERT INTO documents (id, title, audience) VALUES ('PUB-NEW-01', 'New', 'public')",
    ):
        with pytest.raises(psycopg.Error):
            with as_person(db, PROPERTY):
                db.execute(statement)
    assert db.execute("SELECT count(*) FROM documents WHERE audience = 'restricted'").fetchone()[0] > 0


# as_person: one transaction, then the connection is itself again.


def test_the_role_and_the_groups_end_with_the_block(db):
    with as_person(db, PROPERTY):
        assert current_user(db) == ROLE
        assert db.execute("SELECT current_setting('app.groups')").fetchone() == ("officers,service:property",)
    assert current_user(db) == "postgres"
    assert db.execute("SELECT current_setting('app.groups', true)").fetchone()[0] in (None, "")


def test_the_role_ends_even_when_the_block_fails(db):
    with pytest.raises(ZeroDivisionError):
        with as_person(db, PROPERTY):
            raise ZeroDivisionError
    assert current_user(db) == "postgres"
    assert db.info.transaction_status == psycopg.pq.TransactionStatus.IDLE


@pytest.mark.parametrize(
    "bad", ["officers,service:property", "Officers", "service:", "committee:cabinet ", "", "officers\n", " officers"]
)
def test_a_group_name_that_could_add_a_group_is_refused(db, bad):
    with pytest.raises(ValueError) as caught:
        with as_person(db, [bad]):
            pass
    assert str(caught.value) == (
        "a group name is lower-case letters, then optionally ':' and letters, digits or hyphens"
    )
    assert current_user(db) == "postgres"


# rls_migration and rls_problems: the lock is on every table, and checked.


def test_the_migration_can_run_again_in_another_schema(db, pglite_url):
    with fresh_schema(pglite_url) as other:
        create_council(other)
        other.execute(rls_migration())
        assert rls_problems(other) == []


def test_the_role_cannot_log_in(db):
    assert db.execute("SELECT rolcanlogin FROM pg_roles WHERE rolname = %s", (ROLE,)).fetchone() == (False,)


def test_a_safe_schema_has_no_problems(db):
    assert rls_problems(db) == []


def test_a_table_without_row_level_security_is_reported(db):
    db.execute("ALTER TABLE passages NO FORCE ROW LEVEL SECURITY")
    db.execute("ALTER TABLE passage_embeddings DISABLE ROW LEVEL SECURITY")
    assert rls_problems(db) == [
        "passage_embeddings: row-level security is not enabled",
        "passages: row-level security is not forced",
    ]


def test_a_new_table_the_role_can_read_is_reported(db):
    db.execute("CREATE TABLE drafts (id integer)")
    db.execute(f"GRANT SELECT, INSERT ON drafts TO {ROLE}")
    assert rls_problems(db) == [
        "drafts: council_search can change it",
        "drafts: row-level security is not enabled",
        "drafts: row-level security is not forced",
    ]


def test_a_partitioned_table_the_role_can_read_is_reported(db):
    db.execute("CREATE TABLE drafts_by_year (year integer) PARTITION BY RANGE (year)")
    db.execute(f"GRANT SELECT ON drafts_by_year TO {ROLE}")
    assert rls_problems(db) == [
        "drafts_by_year: row-level security is not enabled",
        "drafts_by_year: row-level security is not forced",
    ]


@pytest.mark.parametrize("power", ["BYPASSRLS", "SUPERUSER", "LOGIN", "INHERIT", "CREATEDB", "CREATEROLE"])
def test_an_existing_role_with_a_power_it_must_not_have_is_refused(db, power):
    # Roles belong to the whole server, so a role of that name may already exist, made by someone else.
    undo = {"SUPERUSER": "NOSUPERUSER", "LOGIN": "NOLOGIN", "INHERIT": "NOINHERIT"}.get(power, "NO" + power)
    db.execute(f"ALTER ROLE {ROLE} {power}")
    try:
        with pytest.raises(psycopg.Error) as caught:
            db.execute(rls_migration())
        assert ROLE_REFUSED in str(caught.value)
    finally:
        db.execute(f"ALTER ROLE {ROLE} {undo}")
    assert rls_problems(db) == []


def test_an_existing_role_that_is_a_member_of_another_role_is_refused(db):
    db.execute("CREATE ROLE acme_powerful NOLOGIN")
    db.execute(f"GRANT acme_powerful TO {ROLE}")
    try:
        with pytest.raises(psycopg.Error) as caught:
            db.execute(rls_migration())
        assert ROLE_REFUSED in str(caught.value)
    finally:
        db.execute(f"REVOKE acme_powerful FROM {ROLE}")
        db.execute("DROP ROLE acme_powerful")


def test_the_role_is_made_without_powers(db):
    row = db.execute(
        "SELECT rolsuper, rolbypassrls, rolcanlogin, rolinherit, rolcreatedb, rolcreaterole FROM pg_roles "
        "WHERE rolname = %s",
        (ROLE,),
    ).fetchone()
    assert row == (False, False, False, False, False, False)


def test_a_view_over_the_documents_is_reported(db):
    db.execute("CREATE VIEW all_documents AS SELECT * FROM documents")
    db.execute(f"GRANT SELECT ON all_documents TO {ROLE}")
    assert rls_problems(db) == [f"all_documents: {VIEW_PROBLEM}"]
    with as_person(db, RESIDENT):
        # The view reads as its owner, the superuser, so the policy does not apply: this is the hole it reports.
        assert db.execute("SELECT count(*) FROM all_documents WHERE audience = 'restricted'").fetchone()[0] > 0


def test_a_view_that_reads_as_the_person_is_not_reported(db):
    db.execute("CREATE VIEW public_documents WITH (security_invoker = true) AS SELECT * FROM documents")
    db.execute(f"GRANT SELECT ON public_documents TO {ROLE}")
    assert rls_problems(db) == []
    with as_person(db, RESIDENT):
        assert db.execute("SELECT count(*) FROM public_documents WHERE audience = 'restricted'").fetchone() == (0,)


def test_a_materialised_view_is_reported(db):
    db.execute("CREATE MATERIALIZED VIEW document_titles AS SELECT id, title FROM documents")
    db.execute(f"GRANT SELECT ON document_titles TO {ROLE}")
    assert rls_problems(db) == [f"document_titles: {VIEW_PROBLEM}"]


@pytest.mark.parametrize("privilege", ["UPDATE", "TRUNCATE", "REFERENCES", "TRIGGER", "MAINTAIN"])
def test_each_privilege_that_changes_a_table_is_reported(db, privilege):
    if privilege == "MAINTAIN" and int(db.execute("SHOW server_version_num").fetchone()[0]) < 170000:
        pytest.skip("MAINTAIN exists from PostgreSQL 17")
    db.execute(f"GRANT {privilege} ON passages TO {ROLE}")
    try:
        assert rls_problems(db) == ["passages: council_search can change it"]
    finally:
        db.execute(f"REVOKE {privilege} ON passages FROM {ROLE}")


@pytest.mark.parametrize(("power", "name"), [("BYPASSRLS", "BYPASSRLS"), ("LOGIN", "LOGIN"), ("INHERIT", "INHERIT")])
def test_a_power_given_to_the_role_later_is_reported(db, power, name):
    db.execute(f"ALTER ROLE {ROLE} {power}")
    try:
        assert rls_problems(db) == [f"council_search: the role has {name}"]
    finally:
        db.execute(f"ALTER ROLE {ROLE} NO{power}")


def test_a_role_that_can_act_as_the_search_role_is_reported_and_refused(db):
    db.execute("CREATE ROLE acme_reporting LOGIN")
    db.execute(f"GRANT {ROLE} TO acme_reporting")
    try:
        assert rls_problems(db) == ["council_search: acme_reporting can act as it"]
        with pytest.raises(psycopg.Error) as caught:
            db.execute(rls_migration())
        assert ROLE_REFUSED in str(caught.value)
    finally:
        db.execute(f"REVOKE {ROLE} FROM acme_reporting")
        db.execute("DROP ROLE acme_reporting")


def test_a_table_the_role_cannot_read_is_not_listed(db):
    db.execute("CREATE TABLE audit_log (id integer)")
    assert rls_problems(db) == []
    assert set(SEARCH_TABLES) <= {
        name for (name,) in db.execute("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()")
    }
