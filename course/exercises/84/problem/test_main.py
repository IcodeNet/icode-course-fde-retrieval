"""Tests for step 8.3. The council's two stores are played from feeds.json (RecordedConnector), into an index on PGlite
(library.py, conftest.py). No network, no store, no account."""

from datetime import UTC, datetime, timedelta

import pytest
from connector import ResyncRequired
from library import SOURCES, as_person, create_schema, load_documents, load_library, search

from main import RecordedConnector, freshness_alerts, full_sync_pending, stored_cursor, sync

START = datetime(2027, 1, 11, 9, 0, tzinfo=UTC)
LATER = START + timedelta(minutes=30)


@pytest.fixture
def db(conn):
    create_schema(conn)
    return conn


@pytest.fixture
def synced(db):
    for name in SOURCES:
        sync(db, RecordedConnector(name), START)
    return db


def documents(conn):
    rows = conn.execute("SELECT id, audience, allowed, version, revision FROM documents ORDER BY id").fetchall()
    return {d: (a, tuple(al), v, r) for d, a, al, v, r in rows}


def words(conn, document):
    rows = conn.execute("SELECT body FROM passages WHERE document_id = %s ORDER BY anchor", (document,)).fetchall()
    return [b for (b,) in rows]


def found_by(conn, groups, query):
    with as_person(conn, groups):
        return {p.document for p in search(conn, groups, query, 10)}


def test_a_first_sync_of_both_stores_gives_the_library_as_the_stores_hold_it(synced):
    expected = {d.id: (d.audience, d.allowed, d.version, d.revision) for d in load_documents()}
    assert documents(synced) == expected
    for document in load_documents():
        assert words(synced, document.id) == list(document.paragraphs)


def test_sync_follows_the_pages_and_saves_the_last_cursor(db):
    assert sync(db, RecordedConnector("policy-library"), START) == 2
    assert stored_cursor(db, "policy-library") == "pl-2"
    assert sync(db, RecordedConnector("committee-system"), START) == 1
    assert stored_cursor(db, "committee-system") == "cs-1"


def test_the_next_sync_starts_from_the_saved_cursor(synced):
    assert sync(synced, RecordedConnector("policy-library"), LATER) == 1
    assert stored_cursor(synced, "policy-library") == "pl-3"
    now = documents(synced)
    assert "POL-PKG-010" not in now
    assert now["POL-WST-003"][0] == "officers"
    assert now["POL-WST-002"][2] == 3
    assert words(synced, "POL-WST-002")[1] == "The garden waste charge is 55 pounds a year."
    assert sync(synced, RecordedConnector("policy-library"), LATER) == 1
    assert documents(synced) == now


def test_a_withdrawn_policy_is_gone_from_search(synced):
    assert "POL-PKG-010" in found_by(synced, [], "POL-PKG-010")
    sync(synced, RecordedConnector("policy-library"), LATER)
    assert "POL-PKG-010" not in found_by(synced, [], "POL-PKG-010")


def test_a_narrowing_and_a_delete_apply_even_when_content_fails(synced):
    with pytest.raises(ConnectionError):
        sync(synced, RecordedConnector("policy-library", failing=["01ACMEWST0002"]), LATER)
    now = documents(synced)
    assert now["POL-WST-003"][0] == "officers"
    assert "POL-WST-003" not in found_by(synced, [], "my bin was missed")
    assert "POL-PKG-010" not in now
    # The content of the page waits, and so does its cursor: the page comes again at the next sync.
    assert now["POL-WST-002"][2] == 2
    assert words(synced, "POL-WST-002")[1] == "The garden waste charge is 52 pounds a year."
    assert stored_cursor(synced, "policy-library") == "pl-2"
    sync(synced, RecordedConnector("policy-library"), LATER)
    assert documents(synced)["POL-WST-002"][2] == 3
    assert stored_cursor(synced, "policy-library") == "pl-3"


def test_a_failed_page_keeps_the_time_of_the_last_good_sync(synced):
    with pytest.raises(ConnectionError):
        sync(synced, RecordedConnector("policy-library", failing=["01ACMEWST0002"]), LATER)
    synced_at = synced.execute("SELECT synced_at FROM syncs WHERE source = 'policy-library'").fetchone()[0]
    assert synced_at == START


def test_a_widening_waits_for_its_content(synced):
    with pytest.raises(ConnectionError):
        sync(synced, RecordedConnector("committee-system", failing=["item-2026-11-07-06"]), LATER)
    assert documents(synced)["CAB-2026-11-07-06"][0] == "restricted"
    assert "CAB-2026-11-07-06" not in found_by(synced, [], "Mill Lane depot")
    sync(synced, RecordedConnector("committee-system"), LATER)
    assert documents(synced)["CAB-2026-11-07-06"][:3] == ("public", (), 2)
    assert words(synced, "CAB-2026-11-07-06")[0] == "Cabinet agreed the sale of the Mill Lane depot site."
    assert "CAB-2026-11-07-06" in found_by(synced, [], "Mill Lane depot")


def test_the_last_change_to_an_item_in_a_page_counts(synced):
    # The committee system published PLN-2026-12-02-04 by mistake and removed it, both in one page.
    sync(synced, RecordedConnector("committee-system"), LATER)
    assert "PLN-2026-12-02-04" not in documents(synced)


def test_an_expired_cursor_starts_a_full_sync_that_withdraws_what_it_does_not_list(synced):
    connector = RecordedConnector("policy-library", feed="policy-library-later")
    with pytest.raises(ResyncRequired):
        connector.changes("pl-2")
    assert sync(synced, connector, LATER) == 2
    now = documents(synced)
    assert "POL-PKG-010" not in now
    assert now["POL-WST-002"][2] == 3
    assert now["POL-WST-003"][0] == "officers"
    assert stored_cursor(synced, "policy-library") == "pl-9"
    # A full sync of one store withdraws nothing from the other.
    assert {"CAB-2026-11-07-05", "CAB-2026-11-07-06", "PLN-2026-12-02-03"} <= set(now)


def test_freshness_before_any_sync(db):
    assert freshness_alerts(db, START, 60) == ["policy-library: never synced", "committee-system: never synced"]


def test_freshness_within_the_limit_and_at_it(synced):
    assert freshness_alerts(synced, START, 60) == []
    assert freshness_alerts(synced, START + timedelta(minutes=60), 60) == []


def test_a_second_past_the_limit_alerts_as_the_sign_off_misses_it(synced):
    # Step 8.5 measures 60.0167 minutes as over 60, so the alert does too: neither rounds first.
    assert freshness_alerts(synced, START + timedelta(minutes=60, seconds=1), 60) == [
        "policy-library: last synced 60.0167 minutes ago, the agreed limit is 60",
        "committee-system: last synced 60.0167 minutes ago, the agreed limit is 60",
    ]


def test_a_microsecond_past_the_limit_never_reads_as_the_limit(synced):
    # 60 minutes and 1 microsecond is over 60: written by number(minutes, "at_most"), rounded up, never as 60.
    assert freshness_alerts(synced, START + timedelta(minutes=60, microseconds=1), 60) == [
        "policy-library: last synced 60.0001 minutes ago, the agreed limit is 60",
        "committee-system: last synced 60.0001 minutes ago, the agreed limit is 60",
    ]


def test_freshness_past_the_limit_names_the_store_and_the_minutes(synced):
    sync(synced, RecordedConnector("policy-library"), START + timedelta(minutes=50))
    assert freshness_alerts(synced, START + timedelta(minutes=95), 60) == [
        "committee-system: last synced 95 minutes ago, the agreed limit is 60"
    ]


def test_freshness_counts_from_the_last_good_sync(synced):
    with pytest.raises(ConnectionError):
        sync(synced, RecordedConnector("policy-library", failing=["01ACMEWST0002"]), START + timedelta(minutes=50))
    assert freshness_alerts(synced, START + timedelta(minutes=61), 60) == [
        "policy-library: last synced 61 minutes ago, the agreed limit is 60",
        "committee-system: last synced 61 minutes ago, the agreed limit is 60",
    ]


def test_a_change_that_adds_and_takes_away_people_shuts_out_the_old_group_before_its_content(synced):
    # DRAFT-WST-005 moves from team:policy to team:finance. Until its new words arrive, neither team may see it.
    with pytest.raises(ConnectionError):
        sync(synced, RecordedConnector("policy-library", failing=["01ACMEWST0002"]), LATER)
    assert documents(synced)["DRAFT-WST-005"][:2] == ("restricted", ())
    assert "DRAFT-WST-005" not in found_by(synced, ["team:policy"], "charge for a second bin")
    assert "DRAFT-WST-005" not in found_by(synced, ["team:finance"], "charge for a second bin")
    sync(synced, RecordedConnector("policy-library"), LATER)
    assert documents(synced)["DRAFT-WST-005"][:3] == ("restricted", ("team:finance",), 2)
    assert "DRAFT-WST-005" in found_by(synced, ["team:finance"], "charge for a second bin")


def test_a_full_sync_from_no_cursor_withdraws_what_it_does_not_list(conn):
    # An index loaded by hand (load_library) has no cursor, so its first sync is a full one.
    load_library(conn, START)
    assert stored_cursor(conn, "policy-library") is None
    assert sync(conn, RecordedConnector("policy-library", feed="policy-library-later"), LATER) == 2
    now = documents(conn)
    assert "POL-PKG-010" not in now
    assert {"CAB-2026-11-07-05", "CAB-2026-11-07-06", "PLN-2026-12-02-03"} <= set(now)
    assert not full_sync_pending(conn, "policy-library")


def test_a_full_sync_that_stops_part_way_starts_again_and_still_withdraws(synced):
    later = "policy-library-later"
    with pytest.raises(ConnectionError):
        sync(synced, RecordedConnector("policy-library", feed=later, failing=["01ACMEHRP0021"]), LATER)
    assert full_sync_pending(synced, "policy-library")
    assert stored_cursor(synced, "policy-library") == "pl-8"
    assert "POL-PKG-010" in documents(synced)
    assert sync(synced, RecordedConnector("policy-library", feed=later), LATER) == 2
    assert "POL-PKG-010" not in documents(synced)
    assert not full_sync_pending(synced, "policy-library")
    assert stored_cursor(synced, "policy-library") == "pl-9"


def test_a_first_sync_that_fails_on_its_first_page_is_still_never_synced(db):
    with pytest.raises(ConnectionError):
        sync(db, RecordedConnector("policy-library", failing=["01ACMEWST0002"]), START)
    assert freshness_alerts(db, START, 60)[0] == "policy-library: never synced"
    assert full_sync_pending(db, "policy-library")


def test_a_store_a_day_behind_alerts_with_every_minute_counted(synced):
    assert freshness_alerts(synced, START + timedelta(days=1, minutes=5), 60) == [
        "policy-library: last synced 1445 minutes ago, the agreed limit is 60",
        "committee-system: last synced 1445 minutes ago, the agreed limit is 60",
    ]
