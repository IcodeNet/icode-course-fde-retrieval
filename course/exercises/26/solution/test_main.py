"""Tests for step 2.4. Signed tokens made in the tests, and a pool of connections to PGlite (council.py, conftest.py).

PGlite gives every connection the same session, so the pool here has one connection, and the tests check what one
request leaves for the next. The test of requests at the same time on separate connections needs a full server: it runs
with COURSE_DATABASE_URL and skips without it, with the reason.
"""

import threading

import jwt
import pytest
from council import CABINET, HOUSING, PROPERTY, RESIDENT
from database import fresh_schema

from main import (
    INVALID,
    ROLE,
    create_locked_council,
    groups_from_token,
    make_pool,
    make_token,
    reset_connection,
    search_request,
)

KEY = "acme-test-signing-key-not-a-secret-0001"
OTHER_KEY = "acme-another-signing-key-not-a-secret-02"
DEPOT = "Is the Mill Lane depot being sold"


def schema_of(conn):
    return conn.execute("SELECT current_schema()").fetchone()[0]


@pytest.fixture
def db(conn):
    create_locked_council(conn)
    return conn


@pytest.fixture
def pool(db, pglite_url):
    with make_pool(pglite_url, schema_of(db)) as pool:
        yield pool


def visible(db, groups):
    rows = db.execute(
        "SELECT id FROM documents WHERE current_version IS NOT NULL AND may_see(audience, allowed, %s)", (groups,)
    ).fetchall()
    return {d for (d,) in rows}


# groups_from_token: the groups come from a token the server checks.


def test_a_valid_token_gives_its_groups_sorted_without_repeats():
    token = make_token(KEY, "officer-property-1", ["service:property", "officers", "officers"])
    assert groups_from_token(token, KEY) == ["officers", "service:property"]


def test_a_token_with_no_groups_claim_is_a_person_with_no_groups():
    assert groups_from_token(make_token(KEY, "resident-7", None), KEY) == []
    assert groups_from_token(make_token(KEY, "resident-7", []), KEY) == []


@pytest.mark.parametrize(
    "token",
    [
        make_token(OTHER_KEY, "officer-property-1", PROPERTY),
        make_token(KEY, "officer-property-1", PROPERTY, minutes=-1),
        make_token(KEY, "officer-property-1", PROPERTY, aud="another-service"),
        make_token(KEY, "officer-property-1", PROPERTY, iss="https://login.example"),
        make_token(KEY, "officer-property-1", PROPERTY, exp=None),
        make_token(KEY, "officer-property-1", PROPERTY, sub=None),
        make_token(KEY, "officer-property-1", PROPERTY, iat=None),
        jwt.encode({"sub": "x", "groups": PROPERTY}, None, algorithm="none"),
        "not.a.token",
        "",
    ],
    ids=["forged", "expired", "audience", "issuer", "no-exp", "no-sub", "no-iat", "alg-none", "garbage", "empty"],
)
def test_a_token_that_fails_a_check_is_refused_without_repeating_it(token):
    with pytest.raises(PermissionError) as caught:
        groups_from_token(token, KEY)
    assert str(caught.value) == INVALID
    assert caught.value.__suppress_context__ is True or caught.value.__context__ is None
    if token:
        assert token not in str(caught.value)


@pytest.mark.parametrize(
    "groups",
    ["officers", ["officers", 7], ["officers,committee:cabinet"], ["Officers"], {"officers": True}, ["officers\n"]],
    ids=["a-string", "a-number", "a-comma", "capitals", "an-object", "a-line-break"],
)
def test_a_groups_claim_of_the_wrong_shape_is_refused(groups):
    with pytest.raises(PermissionError) as caught:
        groups_from_token(make_token(KEY, "officer-1", groups), KEY)
    assert str(caught.value) == INVALID


def test_a_refused_token_hides_pyjwt_s_message():
    with pytest.raises(PermissionError) as caught:
        groups_from_token(make_token(OTHER_KEY, "officer-1", PROPERTY), KEY)
    assert caught.value.__suppress_context__ is True


# reset_connection: a connection goes back to the pool clean.


def test_reset_undoes_a_role_and_groups_set_for_the_whole_session(db):
    db.execute(f"SET ROLE {ROLE}")
    db.execute("SELECT set_config('app.groups', 'officers,service:property', false)")
    reset_connection(db)
    assert db.execute("SELECT current_user").fetchone() == ("postgres",)
    assert db.execute("SELECT current_setting('app.groups', true)").fetchone() == ("",)


def test_reset_rolls_back_an_open_transaction(db):
    db.autocommit = False
    db.execute("SELECT 1")
    reset_connection(db)
    assert db.info.transaction_status == db.info.transaction_status.IDLE
    db.autocommit = True


# search_request: each request sets its own identity, on a connection it borrows.


def test_an_officer_gets_the_exempt_papers_and_a_resident_does_not(db, pool):
    officer = search_request(pool, make_token(KEY, "officer-property-1", PROPERTY), KEY, DEPOT, 10)
    resident = search_request(pool, None, KEY, DEPOT, 10)
    assert any(d.startswith("CAB-2026-PROP-") for d in officer)
    assert resident and set(resident) <= visible(db, RESIDENT)


def test_a_resident_never_inherits_the_last_person_on_the_connection(db, pool):
    # The last request on this connection set its groups for the whole session, the mistake step 2.3 warns about.
    with pool.connection() as dirty:
        dirty.execute("SELECT set_config('app.groups', 'committee:cabinet,service:property', false)")
        dirty.execute(f"SET ROLE {ROLE}")
    assert set(search_request(pool, None, KEY, DEPOT, 20)) <= visible(db, RESIDENT)
    assert set(search_request(pool, make_token(KEY, "officer-2", HOUSING), KEY, DEPOT, 20)) <= visible(db, HOUSING)


def test_a_request_without_as_person_would_see_everything(db, pool):
    # The pool's connection is the superuser: only as_person makes row-level security apply.
    with pool.connection() as conn:
        assert conn.execute("SELECT count(*) FROM documents WHERE audience = 'restricted'").fetchone()[0] > 0


def test_the_connection_is_clean_after_every_request(db, pool):
    search_request(pool, make_token(KEY, "councillor-1", CABINET), KEY, DEPOT, 5)
    with pool.connection() as conn:
        assert conn.execute("SELECT current_user").fetchone() == ("postgres",)
        assert conn.execute("SELECT current_setting('app.groups', true)").fetchone()[0] in ("", None)


def test_a_bad_token_is_refused_before_any_connection_is_used(db, pool):
    with pytest.raises(PermissionError):
        search_request(pool, make_token(OTHER_KEY, "officer-1", PROPERTY), KEY, DEPOT)
    assert pool.get_stats().get("requests_num", 0) == 0


def test_requests_at_the_same_time_keep_their_own_groups(server_url):
    # Runs only with COURSE_DATABASE_URL: separate sessions at once need a full server.
    with fresh_schema(server_url) as conn:
        create_locked_council(conn)
        expected = {
            "resident": visible(conn, RESIDENT),
            "housing": visible(conn, HOUSING),
            "property": visible(conn, PROPERTY),
            "cabinet": visible(conn, CABINET),
        }
        tokens = {
            "resident": None,
            "housing": make_token(KEY, "officer-2", HOUSING),
            "property": make_token(KEY, "officer-3", PROPERTY),
            "cabinet": make_token(KEY, "councillor-1", CABINET),
        }
        problems: list[str] = []
        errors: list[BaseException] = []
        with make_pool(server_url, schema_of(conn), size=4) as pool:

            def worker(name):
                # An exception in a thread does not fail the test by itself: keep it, and raise it below.
                try:
                    for _ in range(10):
                        if not set(search_request(pool, tokens[name], KEY, DEPOT, 20)) <= expected[name]:
                            problems.append(name)
                except BaseException as error:
                    errors.append(error)

            threads = [threading.Thread(target=worker, args=(name,)) for name in tokens]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        if errors:
            raise errors[0]
        assert problems == []
