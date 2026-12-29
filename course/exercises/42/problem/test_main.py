"""Tests for step 4.2. The index in PGlite (store.py, conftest.py), invented deliveries and the stand-in model; no
network, no key."""

import threading
import time
from contextlib import contextmanager
from datetime import UTC, date, datetime

import psycopg
import pytest
from connector import Access, Change, SourceDocument
from database import fresh_schema
from pgvector.psycopg import register_vector
from store import Embedder, Passage, create_store, search

from main import (
    FIRST,
    NEXT,
    DocumentIdTaken,
    Fetched,
    Report,
    Stored,
    apply_changes,
    coalesce,
    common_access,
    create_sync_tables,
    document,
    load_words,
    lock_source,
    narrows,
    saved_cursor,
    steps_for,
    store_content,
    stored_state,
    upsert,
)

DAY_1, DAY_2 = datetime(2026, 12, 1, 9, tzinfo=UTC), datetime(2026, 12, 2, 9, tzinfo=UTC)
CABINET = ["committee:cabinet", "members"]
PROPERTY = ["officers", "service:property"]
DEPOT = "is the mill lane depot being sold"
SALE = "cabinet is asked to agree the sale"
PUBLIC = Access(audience="public")
OFFICERS = Access(audience="officers")


def restricted(*groups):
    return Access(audience="restricted", allowed=tuple(sorted(groups)))


@pytest.fixture
def db(conn):
    create_store(conn)
    create_sync_tables(conn)
    apply_changes(conn, "folder", FIRST, load_words, Embedder(), DAY_1, cursor="c1")
    return conn


def stored(revision="1", access=PUBLIC, withdrawn=False):
    return Stored(document_id="POL-WST-002", access=access, revision=revision, withdrawn=withdrawn)


def failing(*ids):
    def load(doc):
        if doc.document_id in ids:
            raise TimeoutError("the store did not answer")
        return load_words(doc)

    return load


# coalesce: the last change of each item counts.


def test_the_last_change_of_an_item_counts():
    a1, a2 = upsert(document("A-1", "1")), upsert(document("A-1", "2"))
    b = Change(kind="delete", source_id="B-1")
    assert coalesce([a1, b, a2]) == [b, a2]
    assert coalesce([a1, Change(kind="delete", source_id="A-1")]) == [Change(kind="delete", source_id="A-1")]


# narrows: does the change only take people away?


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        (PUBLIC, OFFICERS, True),
        (PUBLIC, restricted("team:policy"), True),
        (OFFICERS, restricted("officers"), True),
        (OFFICERS, restricted("committee:cabinet"), False),
        (restricted("committee:cabinet", "service:property"), restricted("committee:cabinet"), True),
        (restricted("committee:cabinet"), restricted("committee:cabinet", "service:property"), False),
        (restricted("officers", "team:policy"), OFFICERS, True),
        (restricted("team:policy"), OFFICERS, False),
        (restricted("team:policy"), PUBLIC, False),
        (OFFICERS, PUBLIC, False),
        (restricted("team:policy"), restricted(), True),
        (PUBLIC, PUBLIC, True),
    ],
)
def test_narrows(old, new, expected):
    assert narrows(old, new) is expected


# steps_for: what each change takes.


def test_a_new_document_is_content_only():
    assert steps_for(upsert(document("POL-WST-002", "1")), None) == ["content"]


def test_new_words_are_content():
    assert steps_for(upsert(document("POL-WST-002", "2")), stored()) == ["content"]


def test_a_narrowed_audience_comes_before_its_content():
    change = upsert(document("POL-WST-002", "2", "restricted", ("team:policy",)))
    assert steps_for(change, stored()) == ["permissions", "content"]


def test_a_widened_audience_goes_in_only_with_its_content():
    change = upsert(document("POL-WST-002", "2", "public"))
    assert steps_for(change, stored(access=restricted("team:policy"))) == ["content"]


def test_a_narrowing_of_the_allowed_groups_alone_goes_first():
    change = upsert(document("POL-WST-002", "2", "restricted", ("committee:cabinet",)))
    before = restricted("committee:cabinet", "service:property")
    assert steps_for(change, stored(access=before)) == ["permissions", "content"]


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


# apply_changes: urgent first, nothing lost.


def test_the_first_load_stores_every_document(db):
    assert stored_state(db, "folder", "CAB-2026-11-07-06").access.allowed == ("committee:cabinet", "service:property")
    assert search(db, [], DEPOT, 3) == ["NOT-DEPOT-001#p1", "POL-WST-002#p1"]


def test_deletes_then_narrowings_then_content(db):
    report = apply_changes(db, "folder", NEXT, load_words, Embedder(), DAY_2)
    assert report == Report(
        done=(
            "delete CAB-2026-11-07-06",
            "permissions NOT-DEPOT-001",
            "content NOT-DEPOT-001",
            "content POL-WST-002",
        ),
        failed=(),
    )


def test_a_delete_leaves_search_and_keeps_a_tombstone(db):
    assert search(db, CABINET, SALE, 1) == ["CAB-2026-11-07-06#p1"]
    apply_changes(db, "folder", NEXT[2:], load_words, Embedder(), DAY_2)
    assert "CAB-2026-11-07-06#p1" not in search(db, CABINET, SALE, 3)
    row = db.execute("SELECT current_version, withdrawn_at FROM documents WHERE id = 'CAB-2026-11-07-06'").fetchone()
    assert row is not None, "a withdrawn document keeps its row"
    assert row[0] is None and row[1] == DAY_2


def test_a_narrowing_holds_even_when_its_own_content_fails(db):
    report = apply_changes(db, "folder", NEXT[1:2], failing("NOT-DEPOT-001"), Embedder(), DAY_2)
    assert report == Report(done=("permissions NOT-DEPOT-001",), failed=("NOT-DEPOT-001: TimeoutError",))
    assert "NOT-DEPOT-001#p1" not in search(db, [], DEPOT, 3)
    assert "NOT-DEPOT-001#p1" in search(db, PROPERTY, DEPOT, 3)


def test_a_widened_audience_stays_narrow_when_its_content_fails(db):
    redacted = upsert(document("CAB-2026-11-07-06", "2", "public"))
    report = apply_changes(db, "folder", [redacted], failing("CAB-2026-11-07-06"), Embedder(), DAY_2)
    assert report == Report(done=(), failed=("CAB-2026-11-07-06: TimeoutError",))
    assert "CAB-2026-11-07-06#p1" not in search(db, [], SALE, 5)
    assert stored_state(db, "folder", "CAB-2026-11-07-06").access.audience == "restricted"


def test_a_widened_audience_arrives_with_its_words(db):
    redacted = upsert(document("CAB-2026-11-07-06", "2", "public"))
    apply_changes(db, "folder", [redacted], load_words, Embedder(), DAY_2)
    assert stored_state(db, "folder", "CAB-2026-11-07-06").access.audience == "public"
    assert db.execute("SELECT current_version FROM documents WHERE id = 'CAB-2026-11-07-06'").fetchone() == (2,)


def test_a_failed_content_change_is_tried_again_with_no_new_delivery(db):
    first = apply_changes(db, "folder", NEXT[:1], failing("POL-WST-002"), Embedder(), DAY_2, cursor="c2")
    assert first.failed == ("POL-WST-002: TimeoutError",)
    assert stored_state(db, "folder", "POL-WST-002").revision == "1"
    later = apply_changes(db, "folder", [], load_words, Embedder(), DAY_2, cursor="c2")
    assert later.done == ("content POL-WST-002",)
    assert stored_state(db, "folder", "POL-WST-002").revision == "2"


def test_the_cursor_is_saved_with_its_changes(db):
    assert saved_cursor(db, "folder") == "c1"
    apply_changes(db, "folder", NEXT, load_words, Embedder(), DAY_2, cursor="c2")
    assert saved_cursor(db, "folder") == "c2"


def test_when_recording_the_page_fails_neither_the_changes_nor_the_cursor_are_saved(db, monkeypatch):
    import main

    def broken(*args):
        raise ConnectionError("the connection dropped")

    monkeypatch.setattr(main, "apply_permissions", broken)
    with pytest.raises(ConnectionError):
        apply_changes(db, "folder", [NEXT[2], NEXT[1]], load_words, Embedder(), DAY_2, cursor="c2")
    assert saved_cursor(db, "folder") == "c1"
    assert search(db, CABINET, SALE, 1) == ["CAB-2026-11-07-06#p1"]


def test_a_full_sync_withdraws_what_it_does_not_list(db):
    full = [upsert(document("POL-WST-002", "1")), upsert(document("NOT-DEPOT-001", "1"))]
    present = {"POL-WST-002", "NOT-DEPOT-001"}
    report = apply_changes(db, "folder", full, load_words, Embedder(), DAY_2, cursor="c9", full_present=present)
    assert report.done == ("delete CAB-2026-11-07-06",)
    assert "CAB-2026-11-07-06#p1" not in search(db, CABINET, SALE, 3)
    assert search(db, [], DEPOT, 3) == ["NOT-DEPOT-001#p1", "POL-WST-002#p1"]


def test_a_full_sync_over_two_pages_withdraws_only_what_neither_page_lists(db):
    page_1 = [upsert(document("POL-WST-002", "1"))]
    page_2 = [upsert(document("NOT-DEPOT-001", "1"))]
    present = {"POL-WST-002", "NOT-DEPOT-001"}
    first = apply_changes(db, "folder", page_1, load_words, Embedder(), DAY_2)
    last = apply_changes(db, "folder", page_2, load_words, Embedder(), DAY_2, cursor="c9", full_present=present)
    assert first.done == () and last.done == ("delete CAB-2026-11-07-06",)
    assert search(db, [], DEPOT, 3) == ["NOT-DEPOT-001#p1", "POL-WST-002#p1"]


def test_a_full_sync_forgets_what_is_owed_for_an_item_it_does_not_list(db):
    new = upsert(document("POL-NEW-001", "1"))
    apply_changes(db, "folder", [new], failing("POL-NEW-001"), Embedder(), DAY_2)
    assert stored_state(db, "folder", "POL-NEW-001") is None
    present = {"POL-WST-002", "NOT-DEPOT-001", "CAB-2026-11-07-06"}
    # Nothing is left to load: a row still owed would be tried, and fail, on every later page.
    nothing = Report(done=(), failed=())
    assert apply_changes(db, "folder", [], load_words, Embedder(), DAY_2, full_present=present) == nothing
    assert apply_changes(db, "folder", [], load_words, Embedder(), DAY_2) == nothing
    assert stored_state(db, "folder", "POL-NEW-001") is None


def test_a_delete_of_an_item_never_indexed_forgets_what_is_owed(db):
    new = upsert(document("POL-NEW-001", "1"))
    apply_changes(db, "folder", [new], failing("POL-NEW-001"), Embedder(), DAY_2)
    gone = Change(kind="delete", source_id="POL-NEW-001")
    assert apply_changes(db, "folder", [gone], load_words, Embedder(), DAY_2) == Report(done=(), failed=())
    assert stored_state(db, "folder", "POL-NEW-001") is None


def test_a_retry_never_installs_a_change_the_store_has_reverted(db):
    redacted = upsert(document("CAB-2026-11-07-06", "2", "public"))
    apply_changes(db, "folder", [redacted], failing("CAB-2026-11-07-06"), Embedder(), DAY_2)
    reverted = upsert(document("CAB-2026-11-07-06", "1", "restricted", ("committee:cabinet", "service:property")))
    report = apply_changes(db, "folder", [reverted], load_words, Embedder(), DAY_2)
    assert report.done == ()
    assert stored_state(db, "folder", "CAB-2026-11-07-06").access.audience == "restricted"
    assert "CAB-2026-11-07-06#p1" not in search(db, [], SALE, 5)


def test_content_of_another_revision_than_the_change_is_never_stored(db):
    widened = upsert(document("CAB-2026-11-07-06", "2", "public"))

    def newer(doc):
        fetched = load_words(doc)
        return Fetched(
            published_on=fetched.published_on, passages=fetched.passages, revision="3", access=fetched.access
        )

    report = apply_changes(db, "folder", [widened], newer, Embedder(), DAY_2)
    assert report.failed == ("CAB-2026-11-07-06: the store has moved on to another revision",)
    assert stored_state(db, "folder", "CAB-2026-11-07-06").access.audience == "restricted"


def test_an_ordinary_page_withdraws_nothing_it_does_not_list(db):
    apply_changes(db, "folder", NEXT[:1], load_words, Embedder(), DAY_2)
    assert search(db, CABINET, SALE, 1) == ["CAB-2026-11-07-06#p1"]


def test_an_upsert_then_a_delete_of_one_item_leaves_it_withdrawn(db):
    batch = [upsert(document("POL-WST-002", "2")), Change(kind="delete", source_id="POL-WST-002")]
    apply_changes(db, "folder", batch, load_words, Embedder(), DAY_2)
    assert "POL-WST-002#p1" not in search(db, [], "garden waste", 3)
    assert stored_state(db, "folder", "POL-WST-002").withdrawn is True


def test_replaying_two_upserts_changes_nothing(db):
    two = [upsert(document("POL-WST-002", "2")), upsert(document("POL-WST-002", "3"))]
    apply_changes(db, "folder", two, load_words, Embedder(), DAY_2)
    model = Embedder()
    again = apply_changes(db, "folder", two, load_words, model, DAY_2)
    assert (again.done, model.calls) == ((), [])
    assert stored_state(db, "folder", "POL-WST-002").revision == "3"


def test_a_permission_change_touches_only_its_own_store(db):
    db.execute(
        "INSERT INTO documents (id, title, audience, allowed, source, source_id, revision) "
        "VALUES ('SP-WST-002', 'Copy from SharePoint', 'public', '{}', 'sharepoint', 'POL-WST-002', 'x')"
    )
    narrowed = upsert(document("POL-WST-002", "1", "restricted", ("team:policy",)))
    apply_changes(db, "folder", [narrowed], failing("POL-WST-002"), Embedder(), DAY_2)
    assert stored_state(db, "sharepoint", "POL-WST-002").access == PUBLIC
    assert stored_state(db, "folder", "POL-WST-002").access == restricted("team:policy")


def test_the_same_batch_twice_changes_nothing_the_second_time(db):
    apply_changes(db, "folder", NEXT, load_words, Embedder(), DAY_2)
    model = Embedder()
    again = apply_changes(db, "folder", NEXT, load_words, model, DAY_2)
    assert (again.done, again.failed, model.calls) == ((), (), [])


def test_a_permission_only_narrowing_embeds_nothing(db):
    model = Embedder()
    apply_changes(db, "folder", NEXT[1:2], load_words, model, DAY_2)
    assert model.texts == []


def test_a_withdrawn_document_can_come_back(db):
    apply_changes(db, "folder", NEXT[2:], load_words, Embedder(), DAY_2)
    back = upsert(document("CAB-2026-11-07-06", "1", "restricted", ("committee:cabinet", "service:property")))
    assert apply_changes(db, "folder", [back], load_words, Embedder(), DAY_2).done == ("content CAB-2026-11-07-06",)
    assert search(db, CABINET, SALE, 1) == ["CAB-2026-11-07-06#p1"]


def test_published_on_comes_from_the_content(db):
    rows = db.execute("SELECT DISTINCT published_on FROM document_versions").fetchall()
    assert rows == [(date(2026, 12, 1),)]


# A full sync saves its cursor only on its last page.


def test_a_restart_in_the_middle_of_a_full_sync_starts_it_over(db):
    page_1 = [upsert(document("POL-WST-002", "1"))]
    page_2 = [upsert(document("NOT-DEPOT-001", "1"))]
    present = {"POL-WST-002", "NOT-DEPOT-001"}
    apply_changes(db, "folder", page_1, load_words, Embedder(), DAY_2)
    # The sync stops here. The old, expired cursor is still the saved one, so the connector answers it with
    # ResyncRequired, and the full sync starts over from its first page.
    assert saved_cursor(db, "folder") == "c1"
    assert apply_changes(db, "folder", page_1, load_words, Embedder(), DAY_2).done == ()
    last = apply_changes(db, "folder", page_2, load_words, Embedder(), DAY_2, cursor="c9", full_present=present)
    assert last.done == ("delete CAB-2026-11-07-06",)
    assert saved_cursor(db, "folder") == "c9"


# Two calls for one source at once: whatever was accepted while the words loaded wins.


def during_load(of, then):
    """A loader that, while it loads `of`, runs `then` (another call of apply_changes), as a second worker would."""

    def load(doc):
        if doc.document_id == of:
            then()
        return load_words(doc)

    return load


def test_a_withdrawal_accepted_while_the_words_load_wins(db):
    widened = upsert(document("CAB-2026-11-07-06", "2", "public"))
    gone = Change(kind="delete", source_id="CAB-2026-11-07-06")

    def withdraw():
        apply_changes(db, "folder", [gone], load_words, Embedder(), DAY_2)

    report = apply_changes(db, "folder", [widened], during_load("CAB-2026-11-07-06", withdraw), Embedder(), DAY_2)
    assert report.failed == ("CAB-2026-11-07-06: withdrawn or replaced while its words loaded",)
    assert stored_state(db, "folder", "CAB-2026-11-07-06").withdrawn
    assert "CAB-2026-11-07-06#p1" not in search(db, [], SALE, 5)
    assert "CAB-2026-11-07-06#p1" not in search(db, CABINET, SALE, 5)


def test_an_older_load_never_answers_for_a_newer_delivery(db):
    # While revision 2 loads, the same revision is withdrawn and delivered again: the row owed now is a new one, so
    # the older load stores nothing, and the newer delivery is still owed and done by the next call.
    again = upsert(document("POL-WST-002", "2"))
    gone = Change(kind="delete", source_id="POL-WST-002")

    def redeliver():
        apply_changes(db, "folder", [gone], load_words, Embedder(), DAY_2)
        apply_changes(db, "folder", [again], failing("POL-WST-002"), Embedder(), DAY_2)

    report = apply_changes(db, "folder", [again], during_load("POL-WST-002", redeliver), Embedder(), DAY_2)
    assert report.failed == ("POL-WST-002: withdrawn or replaced while its words loaded",)
    assert stored_state(db, "folder", "POL-WST-002").withdrawn
    assert apply_changes(db, "folder", [], load_words, Embedder(), DAY_2).done == ("content POL-WST-002",)
    assert stored_state(db, "folder", "POL-WST-002").revision == "2"


def test_words_read_with_other_access_are_never_stored(db):
    # A connector that reads the item as it is now must say who may see it then; publishing refuses a mismatch.
    widened = upsert(document("CAB-2026-11-07-06", "2", "public"))

    def narrowed_meanwhile(doc):
        fetched = load_words(doc)
        return Fetched(
            published_on=fetched.published_on,
            passages=fetched.passages,
            revision=fetched.revision,
            access=restricted("committee:cabinet"),
        )

    report = apply_changes(db, "folder", [widened], narrowed_meanwhile, Embedder(), DAY_2)
    assert report.failed == ("CAB-2026-11-07-06: the store has changed who may see it",)
    assert stored_state(db, "folder", "CAB-2026-11-07-06").revision == "1"


def test_every_transaction_that_touches_what_is_owed_takes_the_source_lock_first(db, monkeypatch):
    seen = []
    real = db.execute
    real_transaction = db.transaction

    def execute(query, *args, **kwargs):
        seen.append(" ".join(str(query).split()))
        return real(query, *args, **kwargs)

    def transaction(*args, **kwargs):
        seen.append("BEGIN")
        return real_transaction(*args, **kwargs)

    monkeypatch.setattr(db, "execute", execute)
    monkeypatch.setattr(db, "transaction", transaction)
    apply_changes(db, "folder", NEXT, load_words, Embedder(), DAY_2, cursor="c2")
    starts = [i for i, statement in enumerate(seen) if statement == "BEGIN"]
    # Nothing is read before the first lock: the plan is made under it.
    assert seen[0] == "BEGIN"
    assert len(starts) >= 3
    for i in starts:
        assert seen[i + 1] == "SELECT pg_advisory_xact_lock(hashtext(%s))"


def test_a_withdrawal_planned_after_a_publication_withdraws_it(db, monkeypatch):
    # POL-NEW-001 is owed and not yet indexed. Another call publishes it just as the withdrawal takes the source's
    # lock: the withdrawal's plan, made under the lock, sees the published row and withdraws it.
    import main

    new = upsert(document("POL-NEW-001", "1"))
    apply_changes(db, "folder", [new], failing("POL-NEW-001"), Embedder(), DAY_2)
    real_lock = main.lock_source
    published = []

    def lock_after_a_publication(conn, source):
        if not published:
            published.append(True)
            monkeypatch.setattr(main, "lock_source", real_lock)
            apply_changes(db, "folder", [], lambda d: words_loader(d, WORDS_OF_NEW), Embedder(), DAY_2)
            assert stored_state(db, "folder", "POL-NEW-001") is not None
        real_lock(conn, source)

    monkeypatch.setattr(main, "lock_source", lock_after_a_publication)
    gone = Change(kind="delete", source_id="POL-NEW-001")
    report = apply_changes(db, "folder", [gone], load_words, Embedder(), DAY_2)
    assert report.done == ("delete POL-NEW-001",)
    assert stored_state(db, "folder", "POL-NEW-001").withdrawn
    assert "POL-NEW-001#p1" not in search(db, [], "bus lane enforcement", 5)


WORDS_OF_NEW = {("POL-NEW-001", "1"): "Bus lane enforcement starts on Monday."}


def words_loader(doc, words):
    return Fetched(
        published_on=date(2026, 12, 2),
        passages=[Passage(anchor="p1", text=words[(doc.document_id, doc.revision)])],
        revision=doc.revision,
        access=doc.access,
    )


def test_the_model_is_called_with_no_transaction_open(db):
    # So no lock is held while the model works: a slow model never holds up a delete of the same source.
    open_while_embedding = []
    real = Embedder()

    def embed(texts):
        open_while_embedding.append(db.info.transaction_status != psycopg.pq.TransactionStatus.IDLE)
        return real(texts)

    apply_changes(db, "folder", NEXT, load_words, embed, DAY_2, cursor="c2")
    assert open_while_embedding == [False]


# Two sessions at once, on a full PostgreSQL server; they skip on PGlite, which serves one session at a time.


@contextmanager
def two_sessions(server_url):
    with fresh_schema(server_url) as a, psycopg.connect(server_url, autocommit=True) as b:
        b.execute(f"SET search_path TO {a.execute('SELECT current_schema()').fetchone()[0]}, public")
        register_vector(b)
        create_store(a)
        create_sync_tables(a)
        apply_changes(a, "folder", FIRST, load_words, Embedder(), DAY_1, cursor="c1")
        yield a, b


def wait_until_waiting(a, b):
    for _ in range(100):
        row = a.execute("SELECT wait_event_type FROM pg_stat_activity WHERE pid = %s", (b.info.backend_pid,)).fetchone()
        if row and row[0] == "Lock":
            return
        time.sleep(0.05)
    pytest.fail("the second session never waited for the lock")


def test_a_withdrawal_waiting_for_a_publication_withdraws_what_was_published(server_url):
    with two_sessions(server_url) as (a, b):
        new = upsert(document("POL-NEW-001", "1"))
        apply_changes(a, "folder", [new], failing("POL-NEW-001"), Embedder(), DAY_2)
        text, token = a.execute("SELECT document::text, token FROM pending_content").fetchone()
        owed = SourceDocument.model_validate_json(text)
        gone = Change(kind="delete", source_id="POL-NEW-001")
        result = []
        with a.transaction():
            lock_source(a, "folder")
            words = [Passage(anchor="p1", text=WORDS_OF_NEW[("POL-NEW-001", "1")])]
            assert store_content(a, owed, date(2026, 12, 2), words, Embedder(), token)
            worker = threading.Thread(
                target=lambda: result.append(apply_changes(b, "folder", [gone], load_words, Embedder(), DAY_2))
            )
            worker.start()
            wait_until_waiting(a, b)
        worker.join(timeout=10)
        assert result[0].done == ("delete POL-NEW-001",)
        assert stored_state(a, "folder", "POL-NEW-001").withdrawn


def test_a_delete_is_not_held_up_by_a_slow_model(server_url):
    with two_sessions(server_url) as (a, b):
        embedding, release = threading.Event(), threading.Event()
        real = Embedder()

        def slow(texts):
            embedding.set()
            release.wait(timeout=10)
            return real(texts)

        newer = upsert(document("POL-WST-002", "2"))
        loaded = []
        worker = threading.Thread(
            target=lambda: loaded.append(apply_changes(a, "folder", [newer], load_words, slow, DAY_2))
        )
        worker.start()
        try:
            assert embedding.wait(timeout=10)
            b.execute("SET lock_timeout = '2s'")
            gone = Change(kind="delete", source_id="CAB-2026-11-07-06")
            # b's delete goes through at once; b then also does the content still owed, before a's model answers.
            report = apply_changes(b, "folder", [gone], load_words, Embedder(), DAY_2)
            assert report.done == ("delete CAB-2026-11-07-06", "content POL-WST-002")
        finally:
            release.set()
            worker.join(timeout=10)
        # a's load is no longer what is owed: it stores nothing, and revision 2 is stored once.
        assert loaded[0].failed == ("POL-WST-002: withdrawn or replaced while its words loaded",)
        assert a.execute("SELECT count(*) FROM document_versions WHERE document_id = 'POL-WST-002'").fetchone() == (2,)


def test_a_document_id_of_another_store_is_refused(db):
    # Two stores never share one document id: the second is refused by name, and the first stays as it was.
    other = SourceDocument(
        source="committee",
        source_id="X-9",
        document_id="POL-WST-002",
        title="Another paper",
        revision="1",
        content_type="text/plain",
        access=OFFICERS,
    )
    report = apply_changes(db, "committee", [upsert(other)], load_words, Embedder(), DAY_2)
    assert report.failed == ("POL-WST-002: DocumentIdTaken",)
    assert db.execute("SELECT source, title, audience FROM documents WHERE id = 'POL-WST-002'").fetchone() == (
        "folder",
        "Invented paper POL-WST-002",
        "public",
    )
    assert DocumentIdTaken.__mro__[1] is ValueError


def test_two_stores_publishing_one_new_id_at_once_do_not_both_succeed(server_url):
    # Session a's folder and b's committee export both deliver NOT-BUS-001, new to the index. a publishes it in an
    # open transaction; b's publish waits on the id, and when a commits, b is refused by name.
    with two_sessions(server_url) as (a, b):
        words = [Passage(anchor="p1", text="Bus lane enforcement starts on Monday.")]
        mine = document("NOT-BUS-001", "1")
        theirs = mine.model_copy(update={"source": "committee", "source_id": "BUS-7"})
        apply_changes(a, "folder", [upsert(mine)], failing("NOT-BUS-001"), Embedder(), DAY_2)
        apply_changes(a, "committee", [upsert(theirs)], failing("NOT-BUS-001"), Embedder(), DAY_2)
        tokens = dict(
            a.execute("SELECT source, token FROM pending_content WHERE source_id IN ('NOT-BUS-001', 'BUS-7')")
        )
        outcome = []

        def publish_theirs():
            try:
                outcome.append(store_content(b, theirs, date(2026, 12, 2), words, Embedder(), tokens["committee"]))
            except DocumentIdTaken as error:
                outcome.append(error)

        with a.transaction():
            assert store_content(a, mine, date(2026, 12, 2), words, Embedder(), tokens["folder"])
            worker = threading.Thread(target=publish_theirs)
            worker.start()
            wait_until_waiting(a, b)
        worker.join(timeout=10)
        assert isinstance(outcome[0], DocumentIdTaken)
        assert str(outcome[0]) == "NOT-BUS-001 belongs to folder item NOT-BUS-001"
        assert a.execute("SELECT source, source_id FROM documents WHERE id = 'NOT-BUS-001'").fetchone() == (
            "folder",
            "NOT-BUS-001",
        )


def test_an_id_taken_while_the_words_were_embedded_is_reported_as_taken(db):
    # The committee export delivers POL-NEW-001; while its words are with the model, the folder publishes its own
    # POL-NEW-001. The committee's publish is refused as DocumentIdTaken, not mistaken for a replaced change.
    mine = document("POL-NEW-001", "1")
    theirs = mine.model_copy(update={"source": "committee", "source_id": "BUS-7"})
    apply_changes(db, "folder", [upsert(mine)], failing("POL-NEW-001"), Embedder(), DAY_2)
    real = Embedder()
    published = []

    def embed_while_the_folder_publishes(texts):
        if not published:
            published.append(True)
            folder = apply_changes(db, "folder", [], lambda d: words_loader(d, WORDS_OF_NEW), Embedder(), DAY_2)
            assert folder.done == ("content POL-NEW-001",)
        return real(texts)

    load = lambda d: words_loader(d, WORDS_OF_NEW)  # noqa: E731
    report = apply_changes(db, "committee", [upsert(theirs)], load, embed_while_the_folder_publishes, DAY_2)
    assert report.failed == ("POL-NEW-001: DocumentIdTaken",)
    assert db.execute("SELECT source FROM documents WHERE id = 'POL-NEW-001'").fetchone() == ("folder",)


def test_a_sideways_change_takes_the_old_group_away_first_and_adds_the_new_one_with_its_content():
    change = upsert(document("POL-WST-002", "1", "restricted", ("team:finance",)))
    assert steps_for(change, stored(access=restricted("team:policy"))) == ["permissions", "content"]


def test_a_sideways_change_lets_in_neither_group_until_its_content_arrives(db):
    # The Cabinet paper moves from the cabinet and the property service to the legal service alone, and its content
    # fails: the cabinet's access goes at once, and the legal service gets it only with its words.
    moved = upsert(document("CAB-2026-11-07-06", "1", "restricted", ("service:legal",)))
    report = apply_changes(db, "folder", [moved], failing("CAB-2026-11-07-06"), Embedder(), DAY_2)
    assert report.done == ("permissions CAB-2026-11-07-06",)
    assert stored_state(db, "folder", "CAB-2026-11-07-06").access == restricted()
    assert "CAB-2026-11-07-06#p1" not in search(db, CABINET, SALE, 5)
    assert "CAB-2026-11-07-06#p1" not in search(db, ["service:legal"], SALE, 5)
    apply_changes(db, "folder", [], load_words, Embedder(), DAY_2)
    assert stored_state(db, "folder", "CAB-2026-11-07-06").access == restricted("service:legal")
    assert "CAB-2026-11-07-06#p1" in search(db, ["service:legal"], SALE, 5)


def test_common_access_never_lets_in_more_than_either_side():
    assert common_access(restricted("team:policy"), restricted("team:finance")) == restricted()
    assert common_access(PUBLIC, OFFICERS) == OFFICERS
    assert common_access(OFFICERS, restricted("officers", "team:policy")) == restricted("officers")
    assert common_access(restricted("a:x", "b:y"), restricted("b:y")) == restricted("b:y")
