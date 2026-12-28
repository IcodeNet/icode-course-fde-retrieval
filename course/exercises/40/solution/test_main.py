"""Tests for step 4.1. The index in PGlite (store.py, conftest.py) and the stand-in model, which records what it is
asked to embed; no network, no key."""

from datetime import date, datetime

import numpy as np
import psycopg
import pytest
from store import MODEL, Embedder, Passage, add_document, create_store, search

from main import VERSION_1, VERSION_2, Plan, body_hash, plan_version, store_version

V1, V2 = date(2026, 4, 1), date(2027, 4, 1)


@pytest.fixture
def db(conn):
    create_store(conn)
    add_document(conn, "POL-HSG-014", "Housing allocations policy")
    return conn


def vectors(conn, version):
    rows = conn.execute(
        "SELECT anchor, embedding FROM passage_embeddings WHERE document_id = 'POL-HSG-014' AND version = %s",
        (version,),
    ).fetchall()
    return {anchor: np.array(vector) for anchor, vector in rows}


# body_hash: the words decide, not the spacing.


def test_the_same_words_give_the_same_hash_whatever_the_spacing():
    assert body_hash("We review  every band\teach year. ") == body_hash("We review every band each year.")


def test_different_words_give_a_different_hash():
    assert body_hash("We review every band each year.") != body_hash("We review every band twice a year.")


def test_the_hash_is_the_sha256_of_the_normalised_text():
    assert body_hash(" a  b ") == "c8687a08aa5d6ed2044328fa6a697ab8e96dc34291e8c2034ae8c38e6fcc6d65"


# plan_version: reuse what is word for word the same.


def test_a_first_version_embeds_everything(db):
    assert plan_version(db, "POL-HSG-014", VERSION_1) == Plan(reuse=(), embed=("p1", "p2", "p3", "p4"))


def test_a_second_version_reuses_only_unchanged_paragraphs(db):
    store_version(db, "POL-HSG-014", V1, VERSION_1, Embedder())
    assert plan_version(db, "POL-HSG-014", VERSION_2) == Plan(reuse=("p1", "p2", "p3"), embed=("p5", "p6"))


def test_the_same_anchor_with_new_words_is_embedded_again(db):
    store_version(db, "POL-HSG-014", V1, VERSION_1, Embedder())
    edited = [
        Passage(anchor="p1", text="To join the register you must have lived here for five years."),
        *VERSION_1[1:],
    ]
    assert plan_version(db, "POL-HSG-014", edited).embed == ("p1",)


def test_a_paragraph_with_no_vector_is_embedded(db):
    store_version(db, "POL-HSG-014", V1, VERSION_1, Embedder())
    db.execute("DELETE FROM passage_embeddings WHERE anchor = 'p2'")
    assert plan_version(db, "POL-HSG-014", VERSION_1).embed == ("p2",)


def test_a_vector_of_another_model_is_not_reused(db):
    store_version(db, "POL-HSG-014", V1, VERSION_1, Embedder())
    db.execute("UPDATE passage_embeddings SET model = 'another-model'")
    assert plan_version(db, "POL-HSG-014", VERSION_1) == Plan(reuse=(), embed=("p1", "p2", "p3", "p4"))
    stored = store_version(db, "POL-HSG-014", V2, VERSION_1, Embedder())
    assert stored.embedded == 4
    assert (
        db.execute("SELECT count(*) FROM passage_embeddings WHERE version = 2 AND model = %s", (MODEL,)).fetchone()[0]
        == 4
    )


def test_a_withdrawn_document_has_nothing_to_reuse(db):
    store_version(db, "POL-HSG-014", V1, VERSION_1, Embedder())
    db.execute("UPDATE documents SET current_version = NULL")
    assert plan_version(db, "POL-HSG-014", VERSION_1).reuse == ()


# store_version: only changed paragraphs go to the model.


def test_the_model_sees_only_new_and_changed_paragraphs(db):
    model = Embedder()
    store_version(db, "POL-HSG-014", V1, VERSION_1, model)
    stored = store_version(db, "POL-HSG-014", V2, VERSION_2, model)
    assert (stored.version, stored.reused, stored.embedded) == (2, 3, 2)
    assert model.calls[1] == [VERSION_2[2].text, VERSION_2[4].text]


def test_the_model_is_called_once_per_version(db):
    model = Embedder()
    store_version(db, "POL-HSG-014", V1, VERSION_1, model)
    assert len(model.calls) == 1 and len(model.calls[0]) == 4


def test_an_unchanged_version_never_calls_the_model(db):
    model = Embedder()
    store_version(db, "POL-HSG-014", V1, VERSION_1, model)
    stored = store_version(db, "POL-HSG-014", V2, VERSION_1, model)
    assert (stored.reused, stored.embedded, len(model.calls)) == (4, 0, 1)


def test_reused_vectors_are_the_same_vectors(db):
    store_version(db, "POL-HSG-014", V1, VERSION_1, Embedder())
    store_version(db, "POL-HSG-014", V2, VERSION_2, Embedder(salt="a different model"))
    old, new = vectors(db, 1), vectors(db, 2)
    for anchor in ("p1", "p2", "p3"):
        assert np.array_equal(old[anchor], new[anchor])
    assert sorted(new) == ["p1", "p2", "p3", "p5", "p6"]


def test_passages_keep_the_reading_order_and_their_hash(db):
    store_version(db, "POL-HSG-014", V1, VERSION_1, Embedder())
    store_version(db, "POL-HSG-014", V2, VERSION_2, Embedder())
    rows = db.execute(
        "SELECT anchor, body_hash FROM passages WHERE document_id = 'POL-HSG-014' AND version = 2 ORDER BY position"
    ).fetchall()
    assert [a for a, _ in rows] == ["p1", "p2", "p5", "p3", "p6"]
    assert all(h == body_hash(p.text) for (_, h), p in zip(rows, VERSION_2, strict=True))


def test_the_text_is_stored_normalised(db):
    store_version(db, "POL-HSG-014", V1, [Passage(anchor="p1", text="  Bins   on Mondays. ")], Embedder())
    assert db.execute("SELECT body FROM passages").fetchone() == ("Bins on Mondays.",)


def test_the_new_version_becomes_current_and_searchable(db):
    store_version(db, "POL-HSG-014", V1, VERSION_1, Embedder())
    store_version(db, "POL-HSG-014", V2, VERSION_2, Embedder())
    assert db.execute("SELECT current_version FROM documents").fetchone() == (2,)
    assert search(db, [], "how often is every band reviewed", 1) == ["POL-HSG-014#p6"]


def test_a_failing_model_leaves_the_current_version_as_it_was(db):
    store_version(db, "POL-HSG-014", V1, VERSION_1, Embedder())

    def broken(texts):
        raise TimeoutError("the embedding service did not answer")

    with pytest.raises(TimeoutError):
        store_version(db, "POL-HSG-014", V2, VERSION_2, broken)
    assert db.execute("SELECT current_version FROM documents").fetchone() == (1,)
    assert db.execute("SELECT count(*) FROM document_versions").fetchone() == (1,)
    assert db.execute("SELECT count(*) FROM passage_embeddings WHERE model = %s", (MODEL,)).fetchone() == (4,)


# Two writers at once: separate sessions, on a full server.


def test_a_second_writer_waits_for_the_first(server_url):
    with psycopg.connect(server_url, autocommit=True) as a, psycopg.connect(server_url, autocommit=True) as b:
        schema = f"lock_{datetime.now().strftime('%H%M%S%f')}"
        a.execute(f"CREATE SCHEMA {schema}")
        try:
            for conn in (a, b):
                conn.execute(f"SET search_path TO {schema}, public")
            create_store(a)
            add_document(a, "POL-HSG-014", "Housing allocations policy")
            from pgvector.psycopg import register_vector

            register_vector(b)
            with a.transaction():
                a.execute("SELECT 1 FROM documents WHERE id = 'POL-HSG-014' FOR UPDATE")
                b.execute("SET lock_timeout = '500ms'")
                with pytest.raises(psycopg.errors.LockNotAvailable):
                    store_version(b, "POL-HSG-014", V1, VERSION_1, Embedder())
            assert b.execute("SELECT count(*) FROM document_versions").fetchone() == (0,)
        finally:
            a.execute(f"DROP SCHEMA {schema} CASCADE")
