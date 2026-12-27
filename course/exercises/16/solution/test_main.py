"""Tests for step 1.4. PGlite with pgvector (conftest.py), and the course's stand-in embedding model: no download."""

import math

import psycopg
import pytest

from main import (
    DIMENSIONS,
    LIVE,
    STAND_IN,
    EmbeddingModel,
    Hit,
    all_passages,
    create_council,
    hash_embed,
    missing_embeddings,
    nearest,
    store_embeddings,
)

OTHER = EmbeddingModel(name="acme-other-384", dimensions=DIMENSIONS)


@pytest.fixture
def db(conn):
    create_council(conn)
    return conn


@pytest.fixture
def embedded(db):
    texts = all_passages(db)
    store_embeddings(db, STAND_IN, {key: hash_embed(text) for key, text in texts.items()})
    return db


def stored(db, model=STAND_IN):
    return db.execute("SELECT count(*) FROM passage_embeddings WHERE model = %s", (model.name,)).fetchone()[0]


# The stand-in, given.


def test_the_stand_in_is_named_and_sized_like_the_live_model():
    assert STAND_IN.name == "acme-hash-384" and STAND_IN.dimensions == LIVE.dimensions == 384
    vector = hash_embed("garden waste")
    assert len(vector) == 384 and math.isclose(sum(x * x for x in vector), 1.0)
    assert hash_embed("garden waste") == vector


# store_embeddings: one vector per passage and model, checked first.


def test_every_passage_gets_a_vector(db):
    texts = all_passages(db)
    assert store_embeddings(db, STAND_IN, {key: hash_embed(text) for key, text in texts.items()}) == len(texts)
    assert stored(db) == len(texts)


def test_the_stored_vector_is_the_one_given(db):
    key = ("POL-WST-002", 1, "p2")
    vector = hash_embed(all_passages(db)[key])
    store_embeddings(db, STAND_IN, {key: vector})
    [(back,)] = db.execute("SELECT embedding FROM passage_embeddings").fetchall()
    assert [round(float(x), 5) for x in back.to_list()] == [round(x, 5) for x in vector]
    assert db.execute("SELECT model FROM passage_embeddings").fetchone() == ("acme-hash-384",)


def test_storing_again_replaces_the_vector(db):
    key = ("POL-WST-002", 1, "p2")
    store_embeddings(db, STAND_IN, {key: hash_embed("first")})
    store_embeddings(db, STAND_IN, {key: hash_embed("second")})
    assert stored(db) == 1
    [(back,)] = db.execute("SELECT embedding FROM passage_embeddings").fetchall()
    assert [round(float(x), 5) for x in back.to_list()] == [round(x, 5) for x in hash_embed("second")]


def test_two_models_keep_their_own_vectors(db):
    key = ("POL-WST-002", 1, "p2")
    store_embeddings(db, STAND_IN, {key: hash_embed("garden")})
    store_embeddings(db, OTHER, {key: hash_embed("garden")})
    assert stored(db, STAND_IN) == 1 and stored(db, OTHER) == 1


def test_a_vector_of_the_wrong_size_stores_nothing(db):
    good = {("POL-WST-002", 1, "p2"): hash_embed("garden")}
    bad = {("POL-WST-002", 1, "p5"): [0.1] * 12}
    with pytest.raises(ValueError) as caught:
        store_embeddings(db, STAND_IN, {**good, **bad})
    assert str(caught.value) == "POL-WST-002 version 1 p5: 12 numbers, and acme-hash-384 makes 384"
    assert stored(db) == 0


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_a_vector_that_is_not_finite_stores_nothing(db, value):
    vector = hash_embed("garden")
    vector[7] = value
    with pytest.raises(ValueError) as caught:
        store_embeddings(db, STAND_IN, {("POL-WST-002", 1, "p2"): vector})
    assert str(caught.value) == "POL-WST-002 version 1 p2: not every value is a finite number"
    assert stored(db) == 0


def test_a_vector_for_a_passage_that_does_not_exist_stores_nothing(db):
    good = {("POL-WST-002", 1, "p2"): hash_embed("garden")}
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        store_embeddings(db, STAND_IN, {**good, ("POL-WST-002", 1, "p9"): hash_embed("x")})
    assert stored(db) == 0


# nearest: the closest current passages, for the same model.


def test_the_nearest_passage_to_its_own_text_is_itself(embedded):
    text = all_passages(embedded)[("POL-WST-002", 1, "p2")]
    first = nearest(embedded, STAND_IN, hash_embed(text), k=1)
    assert first == [Hit(document="POL-WST-002", version=1, anchor="p2", similarity=1.0)]


def test_hits_are_ordered_by_similarity_and_limited_to_k(embedded):
    hits = nearest(embedded, STAND_IN, hash_embed("join the housing register"), k=3)
    assert len(hits) == 3
    assert [h.similarity for h in hits] == sorted((h.similarity for h in hits), reverse=True)
    assert hits[0].document == "POL-HSG-014"


def test_only_the_current_version_is_found(embedded):
    text = all_passages(embedded)[("POL-HSG-014", 2, "p4")]
    hits = nearest(embedded, STAND_IN, hash_embed(text), k=10)
    assert ("POL-HSG-014", 2) not in {(h.document, h.version) for h in hits}
    assert ("POL-HSG-014", 3, "p4") in {(h.document, h.version, h.anchor) for h in hits}


def test_a_withdrawn_document_is_never_found(embedded):
    hits = nearest(embedded, STAND_IN, hash_embed("A taxi driver licence costs £210."), k=10)
    assert "LIC-FEES-2025" not in {h.document for h in hits}


def test_vectors_of_another_model_are_never_compared(embedded):
    assert nearest(embedded, OTHER, hash_embed("garden waste")) == []
    store_embeddings(embedded, OTHER, {("POL-WST-002", 1, "p2"): hash_embed("garden waste")})
    assert [h.anchor for h in nearest(embedded, OTHER, hash_embed("garden waste"), k=10)] == ["p2"]


def test_ties_come_out_by_document_then_anchor(embedded):
    # A query that shares no word with any passage is equally far from all of them.
    vector = [0.0] * DIMENSIONS
    vector[0] = 1.0
    for key in all_passages(embedded):
        store_embeddings(embedded, OTHER, {key: vector})
    hits = nearest(embedded, OTHER, vector, k=10)
    assert [(h.document, h.anchor) for h in hits] == [
        ("HR-POL-021", "p7"),
        ("POL-HSG-014", "p1"),
        ("POL-HSG-014", "p4"),
        ("POL-WST-002", "p2"),
        ("POL-WST-002", "p5"),
    ]
    assert all(h.similarity == 1.0 for h in hits)


def test_similarity_is_one_minus_the_cosine_distance_rounded(embedded):
    query = hash_embed("report a missed garden waste collection")
    for hit in nearest(embedded, STAND_IN, query, k=5):
        text = all_passages(embedded)[(hit.document, hit.version, hit.anchor)]
        expected = sum(a * b for a, b in zip(query, hash_embed(text), strict=True))
        assert hit.similarity == pytest.approx(expected, abs=1e-5)
        assert hit.similarity == round(hit.similarity, 6)


def test_a_query_of_zeros_is_refused(embedded):
    with pytest.raises(ValueError) as caught:
        nearest(embedded, STAND_IN, hash_embed("?!"))
    assert str(caught.value) == "the query: every value is zero, so it has no direction"


def test_a_vector_of_zeros_stores_nothing(db):
    with pytest.raises(ValueError):
        store_embeddings(db, STAND_IN, {("POL-WST-002", 1, "p2"): [0.0] * DIMENSIONS})
    assert stored(db) == 0


def test_a_query_of_the_wrong_size_is_refused(embedded):
    with pytest.raises(ValueError) as caught:
        nearest(embedded, STAND_IN, [0.5] * 10)
    assert str(caught.value) == "the query: 10 numbers, and acme-hash-384 makes 384"


# missing_embeddings: what still needs a vector.


def test_every_current_passage_is_missing_at_first(db):
    assert missing_embeddings(db, STAND_IN) == [
        ("HR-POL-021", 2, "p7"),
        ("POL-HSG-014", 3, "p1"),
        ("POL-HSG-014", 3, "p4"),
        ("POL-WST-002", 1, "p2"),
        ("POL-WST-002", 1, "p5"),
    ]


def test_nothing_is_missing_once_embedded_and_each_model_counts_alone(embedded):
    assert missing_embeddings(embedded, STAND_IN) == []
    assert len(missing_embeddings(embedded, OTHER)) == 5
