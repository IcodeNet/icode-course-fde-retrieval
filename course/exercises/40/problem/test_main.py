"""Tests for step 4.1. The index in PGlite (store.py, conftest.py) and the stand-in model, which records what it is
asked to embed; no network, no key."""

from datetime import date

import numpy as np
import psycopg
import pytest
from database import fresh_schema
from pgvector.psycopg import register_vector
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


def test_the_row_is_locked_before_the_plan_is_made(db, monkeypatch):
    # Offline: the order of the statements store_version runs. The lock comes first, before plan_version reads.
    import main

    seen = []
    real_execute, real_plan = db.execute, main.plan_version

    def execute(query, *args, **kwargs):
        seen.append(" ".join(str(query).split()))
        return real_execute(query, *args, **kwargs)

    def plan(*args, **kwargs):
        seen.append("plan_version")
        return real_plan(*args, **kwargs)

    monkeypatch.setattr(db, "execute", execute)
    monkeypatch.setattr(main, "plan_version", plan)
    store_version(db, "POL-HSG-014", V1, VERSION_1, Embedder())
    assert seen[0] == "SELECT 1 FROM documents WHERE id = %s FOR UPDATE"
    assert seen.index("plan_version") > 0


def test_a_second_writer_waits_for_the_first(server_url, monkeypatch):
    # Two sessions on a full server. A stores version 1 and holds its transaction open; B's store_version waits at
    # its first statement and never reaches plan_version. Once A commits, B plans against A's version 1, stores
    # version 2, and every stored paragraph's hash and vector are those of its own words.
    import main

    planned = []
    real_plan = main.plan_version

    def plan(conn, document_id, passages):
        result = real_plan(conn, document_id, passages)
        planned.append((conn, result))
        return result

    monkeypatch.setattr(main, "plan_version", plan)
    with fresh_schema(server_url) as a, psycopg.connect(server_url, autocommit=True) as b:
        schema = a.execute("SELECT current_schema()").fetchone()[0]
        b.execute(f"SET search_path TO {schema}, public")
        register_vector(b)
        create_store(a)
        add_document(a, "POL-HSG-014", "Housing allocations policy")
        with a.transaction():
            store_version(a, "POL-HSG-014", V1, VERSION_1, Embedder())
            b.execute("SET lock_timeout = '500ms'")
            with pytest.raises(psycopg.errors.LockNotAvailable):
                store_version(b, "POL-HSG-014", V2, VERSION_2, Embedder())
            assert [conn for conn, _ in planned] == [a]
        b.execute("SET lock_timeout = 0")
        stored = store_version(b, "POL-HSG-014", V2, VERSION_2, Embedder())
        # B planned against A's committed version 1: three paragraphs reused, two embedded.
        assert planned[-1] == (b, Plan(reuse=("p1", "p2", "p3"), embed=("p5", "p6")))
        assert (stored.version, stored.reused, stored.embedded) == (2, 3, 2)
        rows = a.execute(
            "SELECT p.version, p.body, p.body_hash, e.embedding FROM passages p JOIN passage_embeddings e "
            "ON (e.document_id, e.version, e.anchor) = (p.document_id, p.version, p.anchor) "
            "WHERE p.document_id = 'POL-HSG-014' ORDER BY p.version, p.position"
        ).fetchall()
        assert {version for version, *_ in rows} == {1, 2}
        for _, body, digest, vector in rows:
            assert digest == body_hash(body)
            stored_vector = vector.to_numpy() if hasattr(vector, "to_numpy") else np.array(vector)
            assert np.allclose(stored_vector, Embedder()([body])[0])
