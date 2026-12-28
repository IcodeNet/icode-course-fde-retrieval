"""Tests for step 4.2. The index in PGlite (store.py, conftest.py), invented deliveries and the stand-in model; no
network, no key."""

from datetime import UTC, date, datetime

import pytest
from connector import Access, Change
from store import Embedder, create_store, search

from main import (
    FIRST,
    NEXT,
    Report,
    Stored,
    apply_changes,
    apply_delete,
    apply_permissions,
    document,
    load_words,
    steps_for,
    stored_state,
    upsert,
)

DAY_1, DAY_2 = datetime(2026, 12, 1, 9, tzinfo=UTC), datetime(2026, 12, 2, 9, tzinfo=UTC)
CABINET = ["committee:cabinet", "members"]
PROPERTY = ["officers", "service:property"]
DEPOT = "is the mill lane depot being sold"
SALE = "cabinet is asked to agree the sale"


@pytest.fixture
def db(conn):
    create_store(conn)
    apply_changes(conn, "folder", FIRST, load_words, Embedder(), DAY_1)
    return conn


PUBLIC = Access(audience="public")


def stored(revision="1", access=PUBLIC, withdrawn=False):
    return Stored(document_id="POL-WST-002", access=access, revision=revision, withdrawn=withdrawn)


# steps_for: what each change takes.


def test_a_new_document_is_content_only():
    assert steps_for(upsert(document("POL-WST-002", "1")), None) == ["content"]


def test_new_words_are_content():
    assert steps_for(upsert(document("POL-WST-002", "2")), stored()) == ["content"]


def test_a_narrowed_audience_comes_before_its_content():
    change = upsert(document("POL-WST-002", "2", "restricted", ("team:policy",)))
    assert steps_for(change, stored()) == ["permissions", "content"]


def test_a_repeated_delivery_changes_nothing():
    assert steps_for(upsert(document("POL-WST-002", "1")), stored()) == []


def test_a_delete_of_what_is_indexed_is_a_delete():
    assert steps_for(Change(kind="delete", source_id="POL-WST-002"), stored()) == ["delete"]


def test_a_repeated_or_unknown_delete_changes_nothing():
    delete = Change(kind="delete", source_id="POL-WST-002")
    assert steps_for(delete, stored(withdrawn=True)) == []
    assert steps_for(delete, None) == []


def test_a_withdrawn_document_that_comes_back_is_loaded_again():
    assert steps_for(upsert(document("POL-WST-002", "1")), stored(withdrawn=True)) == ["content"]


# apply_delete and apply_permissions: one statement each, effective at once.


def test_a_delete_leaves_search_at_once_and_keeps_a_tombstone(db):
    assert search(db, CABINET, SALE, 1) == ["CAB-2026-11-07-06#p1"]
    apply_delete(db, "folder", "CAB-2026-11-07-06", DAY_2)
    assert "CAB-2026-11-07-06#p1" not in search(db, CABINET, SALE, 3)
    row = db.execute("SELECT current_version, withdrawn_at FROM documents WHERE id = 'CAB-2026-11-07-06'").fetchone()
    assert row is not None, "a withdrawn document keeps its row"
    assert row[0] is None and row[1] == DAY_2
    assert db.execute("SELECT count(*) FROM passages WHERE document_id = 'CAB-2026-11-07-06'").fetchone() == (1,)


def test_a_permission_change_takes_effect_without_new_content(db):
    apply_permissions(db, "folder", "NOT-DEPOT-001", Access(audience="restricted", allowed=("service:property",)))
    assert "NOT-DEPOT-001#p1" not in search(db, [], DEPOT, 3)
    assert "NOT-DEPOT-001#p1" in search(db, PROPERTY, DEPOT, 3)
    assert db.execute("SELECT current_version FROM documents WHERE id = 'NOT-DEPOT-001'").fetchone() == (1,)


# apply_changes: urgent first, and a failure never holds them back.


def test_the_first_load_stores_every_document(db):
    assert stored_state(db, "folder", "CAB-2026-11-07-06").access.allowed == ("committee:cabinet", "service:property")
    assert search(db, [], DEPOT, 3) == ["NOT-DEPOT-001#p1", "POL-WST-002#p1"]


def test_deletes_then_permissions_then_content(db):
    report = apply_changes(db, "folder", NEXT, load_words, Embedder(), DAY_2)
    assert report.done == (
        "delete CAB-2026-11-07-06",
        "permissions NOT-DEPOT-001",
        "content POL-WST-002",
        "content NOT-DEPOT-001",
    )
    assert report.failed == ()


def test_a_failed_content_load_never_holds_back_a_permission_change(db):
    def broken(doc):
        if doc.document_id == "POL-WST-002":
            raise TimeoutError("the policy library did not answer")
        return load_words(doc)

    report = apply_changes(db, "folder", NEXT, broken, Embedder(), DAY_2)
    assert report.failed == ("POL-WST-002: TimeoutError",)
    assert report.done[-1] == "content NOT-DEPOT-001"
    assert "NOT-DEPOT-001#p1" not in search(db, [], DEPOT, 3)
    assert "CAB-2026-11-07-06#p1" not in search(db, CABINET, SALE, 3)
    assert stored_state(db, "folder", "POL-WST-002").revision == "1"


def test_a_narrowed_audience_holds_even_when_its_own_content_fails(db):
    def broken(doc):
        raise TimeoutError("the policy library did not answer")

    report = apply_changes(db, "folder", NEXT[1:2], broken, Embedder(), DAY_2)
    assert report == Report(done=("permissions NOT-DEPOT-001",), failed=("NOT-DEPOT-001: TimeoutError",))
    assert "NOT-DEPOT-001#p1" not in search(db, [], DEPOT, 3)
    assert stored_state(db, "folder", "NOT-DEPOT-001").access == Access(
        audience="restricted", allowed=("service:property",)
    )


def test_a_failed_new_document_is_never_searchable(db):
    def broken(doc):
        raise ValueError("the PDF has no text layer: it needs OCR")

    report = apply_changes(db, "folder", [upsert(document("POL-HSG-014", "1"))], broken, Embedder(), DAY_2)
    assert report.failed == ("POL-HSG-014: ValueError",)
    assert stored_state(db, "folder", "POL-HSG-014") is None


def test_the_same_batch_twice_changes_nothing_the_second_time(db):
    apply_changes(db, "folder", NEXT, load_words, Embedder(), DAY_2)
    model = Embedder()
    again = apply_changes(db, "folder", NEXT, load_words, model, DAY_2)
    assert (again.done, again.failed, model.calls) == ((), (), [])


def test_a_permission_only_change_embeds_nothing(db):
    model = Embedder()
    apply_changes(db, "folder", NEXT[1:2], load_words, model, DAY_2)
    assert model.texts == []
    assert stored_state(db, "folder", "NOT-DEPOT-001").revision == "2"


def test_a_withdrawn_document_can_come_back(db):
    apply_changes(db, "folder", NEXT[2:], load_words, Embedder(), DAY_2)
    back = upsert(document("CAB-2026-11-07-06", "1", "restricted", ("committee:cabinet", "service:property")))
    assert apply_changes(db, "folder", [back], load_words, Embedder(), DAY_2).done == ("content CAB-2026-11-07-06",)
    assert search(db, CABINET, SALE, 1) == ["CAB-2026-11-07-06#p1"]
    assert stored_state(db, "folder", "CAB-2026-11-07-06").withdrawn is False


def test_published_on_comes_from_the_content(db):
    rows = db.execute("SELECT DISTINCT published_on FROM document_versions").fetchall()
    assert rows == [(date(2026, 12, 1),)]
