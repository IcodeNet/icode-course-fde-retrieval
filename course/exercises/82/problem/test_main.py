"""Tests for step 8.2. The council's library on PGlite (library.py, conftest.py), signed tokens made in the tests, and
FastAPI's test client, which calls the app in this process: no network, no port.

PGlite gives every connection the same session, so the pool here has one connection. The test of two requests at the
same time, each on its own connection, needs a full server: it runs with COURSE_DATABASE_URL and skips without it.
"""

import threading
import time
from datetime import UTC, datetime

import pytest
from database import fresh_schema
from fastapi.testclient import TestClient
from library import load_library, search

from main import INVALID, MAX_K, bearer_token, create_app, make_pool, make_token, search_as

KEY = "acme-test-signing-key-not-a-secret-0001"
OTHER_KEY = "acme-another-signing-key-not-a-secret-02"
SYNCED = datetime(2027, 1, 11, 9, 0, tzinfo=UTC)
DEPOT = "is the Mill Lane depot being sold"
LONE = "how do I log a lone visit"
EVERY_GROUP = ["committee:cabinet", "councillors", "officers", "service:property", "team:policy"]
RESTRICTED = {"CAB-2026-11-07-06", "DRAFT-WST-005"}


def schema_of(conn):
    return conn.execute("SELECT current_schema()").fetchone()[0]


@pytest.fixture
def db(conn):
    load_library(conn, SYNCED)
    return conn


@pytest.fixture
def pool(db, pglite_url):
    with make_pool(pglite_url, schema_of(db)) as pool:
        yield pool


@pytest.fixture
def client(pool):
    return TestClient(create_app(pool, KEY))


def ask(client, q, groups=None, k=5, key=KEY):
    headers = {} if groups is None else {"Authorization": f"Bearer {make_token(key, 'someone', groups)}"}
    return client.get("/search", params={"q": q, "k": k}, headers=headers)


def documents(response):
    assert response.status_code == 200, response.text
    return {r["document"] for r in response.json()["results"]}


def forgets_the_filter(conn, groups, query, k):
    # A search with a bug: it ignores the person's groups and filters for everyone's. Only row-level security is left.
    return search(conn, EVERY_GROUP, query, k)


def read(header):
    try:
        return bearer_token(header)
    except PermissionError:
        pytest.fail(f"{header!r} was refused")


def test_bearer_token_reads_the_header():
    assert read(None) is None
    assert read("Bearer abc.def.ghi") == "abc.def.ghi"
    assert read("bearer abc.def.ghi") == "abc.def.ghi"
    assert read("BEARER abc") == "abc"


@pytest.mark.parametrize("header", ["", "Basic dXNlcjpwYXNz", "Bearer", "Bearer ", "Bearer  abc", "Bearer a b", "abc"])
def test_a_header_that_is_there_but_wrong_is_refused(header):
    with pytest.raises(PermissionError, match=INVALID):
        bearer_token(header)


def test_a_resident_who_has_not_signed_in_sees_public_papers_only(client):
    found = documents(ask(client, DEPOT, k=MAX_K))
    assert found
    assert found.isdisjoint(RESTRICTED | {"HR-POL-021"})


def test_an_officer_sees_the_officers_procedure_and_a_resident_does_not(client):
    assert "HR-POL-021" in documents(ask(client, LONE, ["officers"]))
    assert "HR-POL-021" not in documents(ask(client, LONE, k=MAX_K))


def test_a_cabinet_member_sees_the_depot_paper_and_an_officer_does_not(client):
    assert "CAB-2026-11-07-06" in documents(ask(client, DEPOT, ["committee:cabinet", "councillors"]))
    assert "CAB-2026-11-07-06" not in documents(ask(client, DEPOT, ["officers"], k=MAX_K))


def test_a_result_says_which_paragraph_and_version_it_is(client):
    first = ask(client, "how often is garden waste collected").json()["results"][0]
    assert first == {
        "document": "POL-WST-002",
        "anchor": "p1",
        "title": "Garden waste collection policy",
        "version": 2,
        "published_on": "2026-12-01",
        "text": "Garden waste is collected every two weeks from March to November.",
    }


@pytest.mark.parametrize(
    "headers",
    [
        {"Authorization": f"Bearer {make_token(OTHER_KEY, 'someone', ['committee:cabinet'])}"},
        {"Authorization": "Basic dXNlcjpwYXNz"},
        {"Authorization": "Bearer not-a-token"},
        {"Authorization": ""},
    ],
)
def test_a_bad_sign_in_is_refused_and_never_searched_as_a_resident(client, headers):
    response = client.get("/search", params={"q": DEPOT}, headers=headers)
    assert response.status_code == 401
    assert response.json() == {"detail": INVALID}
    assert response.headers.get("WWW-Authenticate") == "Bearer"
    token = headers["Authorization"].split(" ")[-1]
    assert not token or token not in response.text


def test_an_expired_token_is_refused(client):
    token = make_token(KEY, "someone", ["officers"], minutes=-1)
    response = client.get("/search", params={"q": LONE}, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401


@pytest.mark.parametrize("params", [{"q": ""}, {"q": "x" * 201}, {"q": "bins", "k": 0}, {"q": "bins", "k": 11}])
def test_a_request_out_of_range_is_refused_by_validation(client, params):
    assert client.get("/search", params=params).status_code == 422


def test_k_defaults_to_5_and_is_kept(client):
    assert len(client.get("/search", params={"q": "garden waste"}).json()["results"]) == 5
    assert len(ask(client, "garden waste", k=2).json()["results"]) == 2


def test_row_level_security_stands_behind_a_search_that_forgets_the_filter(pool):
    client = TestClient(create_app(pool, KEY, run=forgets_the_filter))
    found = documents(ask(client, DEPOT, k=MAX_K))
    assert found.isdisjoint(RESTRICTED | {"HR-POL-021"})
    assert "HR-POL-021" in documents(ask(client, LONE, ["officers"], k=MAX_K))
    assert documents(ask(client, DEPOT, ["officers"], k=MAX_K)).isdisjoint(RESTRICTED)


def test_the_next_request_on_the_same_connection_does_not_inherit_the_last_ones_groups(pool):
    client = TestClient(create_app(pool, KEY, run=forgets_the_filter))
    assert "CAB-2026-11-07-06" in documents(ask(client, DEPOT, ["committee:cabinet"]))
    assert documents(ask(client, DEPOT, k=MAX_K)).isdisjoint(RESTRICTED)


def test_search_as_runs_the_search_as_the_person(pool):
    seen = []

    def run(conn, groups, query, k):
        seen.append(conn.execute("SELECT current_user, current_setting('app.groups', true)").fetchone())
        return search(conn, groups, query, k)

    search_as(pool, ["committee:cabinet", "councillors"], DEPOT, 3, run)
    search_as(pool, [], DEPOT, 3, run)
    assert seen == [("council_search", "committee:cabinet,councillors"), ("council_search", "")]


def test_search_as_gives_the_connection_back(pool):
    search_as(pool, ["officers"], LONE, 3)
    with pool.connection(timeout=5) as conn:
        assert conn.execute("SELECT current_user, current_setting('app.groups', true)").fetchone()[1] == ""


def test_two_requests_at_the_same_time_each_see_their_own(server_url):
    # Two people's transactions are open at once, on two connections: each sees only what its own groups allow.
    with fresh_schema(server_url) as conn:
        load_library(conn, SYNCED)
        with make_pool(server_url, schema_of(conn), size=2) as pool:
            both = threading.Barrier(2, timeout=10)

            def run(conn, groups, query, k):
                both.wait()
                return forgets_the_filter(conn, groups, query, k)

            client = TestClient(create_app(pool, KEY, run=run))
            results = {}

            def request(who, groups):
                results[who] = ask(client, DEPOT, groups, k=MAX_K)

            threads = [
                threading.Thread(target=request, args=("resident", None)),
                threading.Thread(target=request, args=("cabinet", ["committee:cabinet"])),
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
    assert documents(results["resident"]).isdisjoint(RESTRICTED)
    assert "CAB-2026-11-07-06" in documents(results["cabinet"])


def test_a_token_whose_dates_are_text_is_refused(pool):
    # A server error would be a 500 here, not an exception in the test.
    client = TestClient(create_app(pool, KEY), raise_server_exceptions=False)
    now = int(time.time())
    token = make_token(KEY, "someone", ["officers"], iat=str(now), exp=str(now + 300))
    response = client.get("/search", params={"q": LONE}, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401
    assert response.headers.get("WWW-Authenticate") == "Bearer"


# Questions that each branch of the hybrid query would answer with a paper a resident may not see, were its filter
# missing: words and reference numbers for the word (full-text) branch, and a question by meaning for the vector one.
UNFILTERED_LEAKS = ["depot sale", "CAB-2026-11-07-06", "DRAFT-WST-005", "HR-POL-021", DEPOT]


@pytest.mark.parametrize("question", UNFILTERED_LEAKS)
def test_the_filter_alone_keeps_a_resident_to_public_papers_in_both_branches(db, question):
    # Outside as_person the test's own user bypasses row-level security: only the filter in library.search is left.
    found = {p.document for p in search(db, [], question, MAX_K)}
    assert found.isdisjoint(RESTRICTED | {"HR-POL-021"}), question


def test_the_filter_alone_keeps_a_cabinet_paper_to_the_cabinet_in_the_word_branch(db):
    # A cabinet paper's reference number, found by its words: an officer is not in the cabinet's group, a councillor
    # is. A word branch that filtered with fixed groups, not the person's, would get one of the two wrong.
    def documents(groups):
        return {p.document for p in search(db, groups, "CAB-2026-11-07-06", MAX_K)}

    assert "CAB-2026-11-07-06" not in documents(["officers"])
    assert "CAB-2026-11-07-06" in documents(["committee:cabinet", "councillors"])
