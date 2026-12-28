"""Tests for step 5.1. The council's index in PGlite (search_store.py, conftest.py); no network, no key."""

import pytest
from search_store import create_council

from main import Hit, query_terms, text_search, text_search_migration

RESIDENT: list[str] = []
POLICY = ["officers", "team:policy"]


@pytest.fixture
def db(conn):
    create_council(conn)
    conn.execute(text_search_migration())
    return conn


def found(hits):
    return [f"{h.document}#{h.anchor}" for h in hits]


# text_search_migration: a column PostgreSQL keeps up to date, with an index.


def test_the_column_is_generated_from_the_words(db):
    row = db.execute("SELECT body_tsv::text FROM passages WHERE document_id = 'POL-PKG-010'").fetchone()
    assert "'permit'" in row[0] and "'car'" in row[0]


def test_the_column_follows_an_edit(db):
    db.execute("UPDATE passages SET body = 'Allotments open at dawn.' WHERE document_id = 'POL-PKG-010'")
    assert found(text_search(db, RESIDENT, "allotment")) == ["POL-PKG-010#p1"]


def test_the_column_cannot_be_written_by_hand(db):
    with pytest.raises(Exception, match="generated"):
        db.execute("UPDATE passages SET body_tsv = to_tsvector('simple', 'x')")


def test_there_is_a_gin_index_on_the_column(db):
    row = db.execute("SELECT indexdef FROM pg_indexes WHERE indexname = 'passages_body_tsv'").fetchone()
    assert row is not None and "gin" in row[0].lower() and "body_tsv" in row[0]


# query_terms: what PostgreSQL makes of what people type.


def test_words_are_stemmed_and_common_words_dropped(db):
    assert query_terms(db, "bin not emptied") == "'bin' & 'empti'"


def test_quotes_or_and_minus(db):
    assert query_terms(db, '"garden waste" -charge') == "'garden' <-> 'wast' & !'charg'"
    assert query_terms(db, "permit or charge") == "'permit' | 'charg'"


def test_a_reference_number_becomes_a_phrase(db):
    assert query_terms(db, "POL-WST-002") == "'pol-wst' <-> 'pol' <-> 'wst' <-> '002'"


# text_search: by the words, for the people allowed.


def test_a_reference_number_is_found_by_its_number(db):
    assert found(text_search(db, RESIDENT, "POL-WST-002")) == ["POL-WST-002#p1"]


def test_every_word_must_match(db):
    assert text_search(db, RESIDENT, "how much is a parking permit") == []
    assert found(text_search(db, RESIDENT, "parking permit")) == []
    assert found(text_search(db, RESIDENT, "residents permit")) == ["POL-PKG-010#p1"]


def test_the_permission_filter_is_in_the_same_query(db):
    assert text_search(db, RESIDENT, "bin not emptied") == []
    assert found(text_search(db, POLICY, "bin not emptied")) == ["DRAFT-WST-005#p1"]


def test_officers_see_officer_papers(db):
    assert found(text_search(db, ["officers"], "lone working diary")) == ["HR-POL-021#p1"]
    assert text_search(db, RESIDENT, "lone working diary") == []


def test_results_are_ranked_then_ordered_by_document_and_anchor(db):
    # Matches at two different ranks, and ties within each: both the order and the tie-break count.
    hits = text_search(db, RESIDENT, "bin or garden waste")
    assert [h.rank for h in hits] == sorted((h.rank for h in hits), reverse=True)
    assert all(isinstance(h, Hit) and h.rank > 0 for h in hits)
    ties = [(h.document, h.anchor) for h in hits if h.rank == hits[-1].rank]
    assert ties == sorted(ties)


def test_k_limits_the_results(db):
    assert len(text_search(db, RESIDENT, "garden or bin or crews or permit", k=2)) == 2


@pytest.mark.parametrize("query", ["", "the and of", "   "])
def test_a_query_with_nothing_to_search_finds_nothing(db, query):
    assert text_search(db, RESIDENT, query) == []


def test_a_query_is_a_parameter_never_sql(db):
    assert text_search(db, RESIDENT, "'); DROP TABLE passages; --") == []
    assert db.execute("SELECT count(*) FROM passages").fetchone()[0] > 0
