"""Tests for step 4.4. The index in PGlite (store.py, conftest.py) with two stand-in models, which record what they
are asked to embed; no network, no key."""

import psycopg
import pytest
from database import fresh_schema
from pgvector.psycopg import register_vector
from store import MODEL, Embedder

from main import (
    NEW_MODEL,
    SALTS,
    active_model,
    backfill,
    cancel_backfill,
    coverage,
    coverage_counts,
    create_council,
    create_settings,
    kept_models,
    load_paragraphs,
    retire_model,
    search_active,
    switch_model,
)

MISSED = "missed garden waste collection"


@pytest.fixture
def db(conn):
    create_council(conn)
    return conn


@pytest.fixture
def new():
    return Embedder(SALTS[NEW_MODEL])


def count(conn, model):
    return conn.execute("SELECT count(*) FROM passage_embeddings WHERE model = %s", (model,)).fetchone()[0]


# active_model and coverage.


def test_the_first_model_is_active_until_a_switch(db):
    assert active_model(db) == MODEL


def test_coverage_of_the_first_model_is_whole_and_of_a_new_one_is_nothing(db):
    assert coverage(db, MODEL) == 1.0
    assert coverage(db, NEW_MODEL) == 0.0


def test_coverage_counts_only_current_versions(db, new):
    backfill(db, NEW_MODEL, new)
    db.execute("UPDATE documents SET current_version = NULL WHERE id = 'NOT-PARK-001'")
    db.execute("DELETE FROM passage_embeddings WHERE document_id = 'NOT-PARK-001' AND model = %s", (NEW_MODEL,))
    assert coverage(db, NEW_MODEL) == 1.0


def test_an_empty_index_is_fully_covered(conn):
    from store import create_store

    from main import create_settings

    create_store(conn)
    create_settings(conn)
    assert coverage(conn, NEW_MODEL) == 1.0


# backfill: a batch at a time, and it carries on where it stopped.


def test_a_backfill_embeds_every_current_paragraph_once(db, new):
    assert backfill(db, NEW_MODEL, new) == 5
    assert count(db, NEW_MODEL) == 5 and coverage(db, NEW_MODEL) == 1.0
    assert backfill(db, NEW_MODEL, new) == 0


def test_a_backfill_calls_the_model_once_per_batch_in_order(db, new):
    backfill(db, NEW_MODEL, new, batch_size=2)
    assert [len(call) for call in new.calls] == [2, 2, 1]
    assert new.calls[0] == [
        "The new parking zone covers Station Road, Mill Lane and Church Street.",
        "To join the housing register you must have lived in Acme Vale for at least three years.",
    ]


def test_a_stopped_backfill_carries_on_without_embedding_twice(db, new):
    assert backfill(db, NEW_MODEL, new, batch_size=2, max_batches=1) == 2
    assert coverage(db, NEW_MODEL) == pytest.approx(0.4)
    assert backfill(db, NEW_MODEL, new, batch_size=2) == 3
    assert len(new.texts) == len(set(new.texts)) == 5


def test_a_failed_batch_keeps_the_batches_before_it(db, new):
    calls = []

    def flaky(texts):
        calls.append(texts)
        if len(calls) == 2:
            raise TimeoutError("the embedding service did not answer")
        return new(texts)

    with pytest.raises(TimeoutError):
        backfill(db, NEW_MODEL, flaky, batch_size=2)
    assert count(db, NEW_MODEL) == 2


def test_the_old_vectors_are_untouched_by_a_backfill(db, new):
    before = count(db, MODEL)
    backfill(db, NEW_MODEL, new)
    assert count(db, MODEL) == before


def test_search_keeps_working_with_the_old_model_during_the_backfill(db, new):
    before = search_active(db, [], MISSED, 2)
    backfill(db, NEW_MODEL, new, batch_size=2, max_batches=1)
    assert search_active(db, [], MISSED, 2) == before
    assert before[0] == "POL-WST-002#p2"


# switch_model: only when complete; back at once.


def test_a_switch_is_refused_until_every_paragraph_has_its_vector(db, new):
    backfill(db, NEW_MODEL, new, batch_size=2, max_batches=1)
    with pytest.raises(ValueError, match="acme-hash-384-v2 covers 40% of current paragraphs"):
        switch_model(db, NEW_MODEL)
    assert active_model(db) == MODEL


def test_the_percentage_is_rounded_down(db, new):
    backfill(db, NEW_MODEL, new, batch_size=4, max_batches=1)
    with pytest.raises(ValueError, match="covers 80%"):
        switch_model(db, NEW_MODEL)
    db.execute(
        "DELETE FROM passage_embeddings WHERE model = %s AND anchor = 'p2' AND document_id = 'POL-HSG-014'",
        (NEW_MODEL,),
    )
    with pytest.raises(ValueError, match="covers 60%"):
        switch_model(db, NEW_MODEL)


def test_the_percentage_comes_from_whole_counts(conn):
    from store import create_store

    from main import create_settings

    create_store(conn)
    create_settings(conn)
    load_paragraphs(
        conn, "POL-BIG-001", "Many paragraphs", [f"Paragraph about bins number {chr(97 + n % 26)}" for n in range(50)]
    )
    conn.execute("DELETE FROM passage_embeddings WHERE anchor = ANY(%s)", ([f"p{n}" for n in range(1, 22)],))
    assert coverage_counts(conn, MODEL) == (29, 50)
    conn.execute("INSERT INTO index_settings VALUES ('active_model', 'acme-hash-384-v2')")
    with pytest.raises(ValueError, match="acme-hash-384 covers 58% of current paragraphs"):
        switch_model(conn, MODEL)


def test_a_switch_at_99_percent_is_refused(conn):
    from store import create_store

    from main import create_settings

    create_store(conn)
    create_settings(conn)
    load_paragraphs(conn, "POL-BIG-001", "Many paragraphs", [f"Paragraph {n} about bins" for n in range(101)])
    backfill(conn, NEW_MODEL, Embedder(SALTS[NEW_MODEL]))
    conn.execute("DELETE FROM passage_embeddings WHERE model = %s AND anchor = 'p7'", (NEW_MODEL,))
    with pytest.raises(ValueError, match="covers 99%"):
        switch_model(conn, NEW_MODEL)


def test_a_document_loaded_after_the_switch_is_found_by_both_models(db, new):
    backfill(db, NEW_MODEL, new)
    switch_model(db, NEW_MODEL)
    load_paragraphs(db, "NOT-BUS-001", "Bus lane notice", ["Bus lane enforcement starts on Monday."])
    assert search_active(db, [], "bus lane enforcement", 1) == ["NOT-BUS-001#p1"]
    switch_model(db, MODEL)
    assert search_active(db, [], "bus lane enforcement", 1) == ["NOT-BUS-001#p1"]


def test_a_switch_on_an_empty_index_can_still_be_switched_back(conn):
    from store import create_store

    create_store(conn)
    create_settings(conn)
    switch_model(conn, NEW_MODEL)
    assert kept_models(conn) == sorted([MODEL, NEW_MODEL])
    load_paragraphs(conn, "NOT-BUS-001", "Bus lane notice", ["Bus lane enforcement starts on Monday."])
    switch_model(conn, MODEL)
    assert search_active(conn, [], "bus lane enforcement", 1) == ["NOT-BUS-001#p1"]


def test_switching_to_the_active_model_keeps_the_previous_one(db, new):
    backfill(db, NEW_MODEL, new)
    switch_model(db, NEW_MODEL)
    switch_model(db, NEW_MODEL)
    assert db.execute("SELECT value FROM index_settings WHERE key = 'previous_model'").fetchone() == (MODEL,)


def test_after_the_backfill_search_uses_the_new_model(db, new):
    backfill(db, NEW_MODEL, new)
    switch_model(db, NEW_MODEL)
    assert active_model(db) == NEW_MODEL
    assert search_active(db, [], MISSED, 1) == ["POL-WST-002#p2"]


def test_switching_back_is_instant(db, new):
    backfill(db, NEW_MODEL, new)
    switch_model(db, NEW_MODEL)
    new.calls.clear()
    switch_model(db, MODEL)
    assert active_model(db) == MODEL and new.calls == []
    assert search_active(db, [], MISSED, 1) == ["POL-WST-002#p2"]


def test_a_paragraph_a_loader_missed_shows_in_coverage(db, new):
    backfill(db, NEW_MODEL, new)
    load_paragraphs(db, "POL-LIB-003", "Library opening hours", ["Libraries open at nine on weekdays."])
    assert coverage(db, NEW_MODEL) == 1.0
    db.execute("DELETE FROM passage_embeddings WHERE document_id = 'POL-LIB-003' AND model = %s", (NEW_MODEL,))
    assert coverage(db, NEW_MODEL) == pytest.approx(5 / 6)
    with pytest.raises(ValueError):
        switch_model(db, NEW_MODEL)
    assert backfill(db, NEW_MODEL, new) == 1
    switch_model(db, NEW_MODEL)


# retire_model: only what nobody uses.


def test_the_active_model_cannot_be_retired(db):
    with pytest.raises(ValueError, match="acme-hash-384 is the active model"):
        retire_model(db, MODEL)
    assert count(db, MODEL) == 5


def test_the_old_model_is_retired_after_the_switch(db, new):
    backfill(db, NEW_MODEL, new)
    switch_model(db, NEW_MODEL)
    assert retire_model(db, MODEL) == 5
    assert count(db, MODEL) == 0 and count(db, NEW_MODEL) == 5
    with pytest.raises(ValueError):
        switch_model(db, MODEL)


def test_a_retired_model_gets_no_vectors_of_new_paragraphs(db, new):
    backfill(db, NEW_MODEL, new)
    switch_model(db, NEW_MODEL)
    retire_model(db, MODEL)
    assert kept_models(db) == [NEW_MODEL]
    load_paragraphs(db, "NOT-BUS-001", "Bus lane notice", ["Bus lane enforcement starts on Monday."])
    assert count(db, MODEL) == 0


# The locks that keep loaders and a switch apart on a server with many sessions: checked here by the order of the
# statements, because PGlite serves one session at a time.


def statements(conn, monkeypatch):
    seen = []
    real = conn.execute

    def execute(query, *args, **kwargs):
        seen.append(" ".join(str(query).split()))
        return real(query, *args, **kwargs)

    monkeypatch.setattr(conn, "execute", execute)
    return seen


def test_a_switch_locks_out_loaders_before_it_counts(db, new, monkeypatch):
    backfill(db, NEW_MODEL, new)
    seen = statements(db, monkeypatch)
    switch_model(db, NEW_MODEL)
    assert seen[0] == "LOCK TABLE passages IN SHARE ROW EXCLUSIVE MODE"


def test_a_loader_takes_its_lock_before_it_reads_the_kept_models(db, monkeypatch):
    seen = statements(db, monkeypatch)
    load_paragraphs(db, "NOT-BUS-001", "Bus lane notice", ["Bus lane enforcement starts on Monday."])
    assert seen[0] == "LOCK TABLE passages IN ROW EXCLUSIVE MODE"
    assert any("passage_embeddings" in statement for statement in seen[1:])


def test_a_retirement_locks_out_loaders_first(db, new, monkeypatch):
    backfill(db, NEW_MODEL, new)
    switch_model(db, NEW_MODEL)
    seen = statements(db, monkeypatch)
    retire_model(db, MODEL)
    assert seen[0] == "LOCK TABLE passages IN SHARE ROW EXCLUSIVE MODE"
    assert count(db, MODEL) == 0


def test_a_model_with_an_unfinished_backfill_is_not_retired(db, new):
    backfill(db, NEW_MODEL, new, batch_size=2, max_batches=1)
    with pytest.raises(ValueError, match="acme-hash-384-v2 has a backfill that has not finished: cancel it first"):
        retire_model(db, NEW_MODEL)
    assert count(db, NEW_MODEL) == 2
    cancel_backfill(db, NEW_MODEL)
    assert retire_model(db, NEW_MODEL) == 2
    assert count(db, NEW_MODEL) == 0


def test_a_finished_backfill_lets_the_model_be_retired_later(db, new):
    backfill(db, NEW_MODEL, new)
    assert db.execute("SELECT count(*) FROM backfills").fetchone() == (0,)
    switch_model(db, NEW_MODEL)
    assert retire_model(db, MODEL) == 5


def test_a_switch_waits_while_its_model_is_retired(server_url):
    # Two sessions on a full server; it skips on PGlite. Session a retires the new model in an open transaction;
    # b's switch to that model must wait for a, not count the vectors a is deleting and switch to a model with none.
    with fresh_schema(server_url) as a, psycopg.connect(server_url, autocommit=True) as b:
        b.execute(f"SET search_path TO {a.execute('SELECT current_schema()').fetchone()[0]}, public")
        register_vector(b)
        create_council(a)
        backfill(a, NEW_MODEL, Embedder(SALTS[NEW_MODEL]))
        with a.transaction():
            assert retire_model(a, NEW_MODEL) == 5
            b.execute("SET lock_timeout = '500ms'")
            with pytest.raises(psycopg.errors.LockNotAvailable):
                switch_model(b, NEW_MODEL)
        b.execute("SET lock_timeout = 0")
        with pytest.raises(ValueError, match="covers 0%"):
            switch_model(b, NEW_MODEL)
        assert active_model(b) == MODEL
        assert search_active(b, [], MISSED, 1) == ["POL-WST-002#p2"]
