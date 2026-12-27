"""Tests for step 2.2. The council's documents in PGlite with pgvector and an HNSW index (council.py, conftest.py).

A search about the Mill Lane depot finds 180 paragraphs of exempt Cabinet papers, which a resident may not see, before
the 31 public ones; the tests use that to show what a filter outside the query does.
"""

import pytest
from council import CABINET, HOUSING, POLICY, PROPERTY, RESIDENT, create_council, vector_of

from main import Hit, count_results, leaks, search, search_then_filter, search_unfiltered

DEPOT = "Is the Mill Lane depot being sold"
PEOPLE = {"resident": RESIDENT, "housing officer": HOUSING, "property officer": PROPERTY, "councillor": CABINET}


@pytest.fixture
def db(conn):
    create_council(conn)
    return conn


def visible(db, groups):
    rows = db.execute("SELECT id FROM documents WHERE may_see(audience, allowed, %s)", (groups,)).fetchall()
    return {d for (d,) in rows}


# search: the filter inside the query.


def test_a_resident_gets_only_what_they_may_see_and_a_full_page(db):
    hits = search(db, RESIDENT, DEPOT, k=5)
    assert len(hits) == 5
    assert {h.document for h in hits} <= visible(db, RESIDENT)


def test_a_property_officer_gets_the_exempt_papers(db):
    hits = search(db, PROPERTY, DEPOT, k=5)
    assert len(hits) == 5 and all(h.document.startswith("CAB-2026-PROP-") for h in hits)


def test_hits_are_nearest_first_with_rounded_similarity(db):
    hits = search(db, RESIDENT, DEPOT, k=8)
    assert [h.similarity for h in hits] == sorted((h.similarity for h in hits), reverse=True)
    assert all(isinstance(h, Hit) and h.similarity == round(h.similarity, 6) for h in hits)
    keys = [(-h.similarity, h.document, h.anchor) for h in hits]
    assert keys == sorted(keys)


def test_the_filter_stays_full_with_iterative_scans_even_with_a_small_ef_search(db):
    assert len(search(db, RESIDENT, DEPOT, k=10, ef_search=10, iterative="relaxed_order")) == 10
    assert len(search(db, RESIDENT, DEPOT, k=10, ef_search=10, iterative="strict_order")) == 10


def test_without_iterative_scans_the_index_runs_out_of_candidates(db):
    # ef_search 10 gives the index 10 candidates, and all of them are exempt Cabinet papers.
    assert len(search(db, RESIDENT, DEPOT, k=10, ef_search=10, iterative="off")) < 10


def test_settings_last_for_one_transaction(db):
    search(db, RESIDENT, DEPOT, ef_search=11, iterative="strict_order")
    assert db.execute("SHOW hnsw.ef_search").fetchone() != ("11",)
    assert db.execute("SHOW enable_sort").fetchone() == ("on",)


@pytest.mark.parametrize("ef_search", [1, 1000])
def test_the_ends_of_the_ef_search_range_are_accepted(db, ef_search):
    try:
        hits = search(db, RESIDENT, DEPOT, k=3, ef_search=ef_search)
    except ValueError:
        pytest.fail(f"ef_search {ef_search} is in the range 1 to 1000")
    assert len(hits) == 3


def test_vectors_of_another_model_are_never_returned(db):
    db.execute("INSERT INTO documents VALUES ('PUB-OTHER-01', 'Other model notice', 'public', '{}', 1)")
    db.execute("INSERT INTO document_versions VALUES ('PUB-OTHER-01', 1, '2026-11-01')")
    db.execute("INSERT INTO passages VALUES ('PUB-OTHER-01', 1, 'p1', 'A notice embedded by another model.')")
    db.execute(
        "INSERT INTO passage_embeddings VALUES ('PUB-OTHER-01', 1, 'p1', 'acme-other-384', %s)", (vector_of(DEPOT),)
    )
    assert "PUB-OTHER-01" not in {h.document for h in search(db, RESIDENT, DEPOT, k=10)}
    assert count_results(db, RESIDENT, DEPOT, 0.99) == 0


@pytest.mark.parametrize(
    ("ef_search", "iterative", "message"),
    [
        (0, "off", "ef_search must be from 1 to 1000"),
        (1001, "off", "ef_search must be from 1 to 1000"),
        (40, "on", "iterative must be off, relaxed_order or strict_order"),
    ],
)
def test_bad_settings_are_refused(db, ef_search, iterative, message):
    with pytest.raises(ValueError) as caught:
        search(db, RESIDENT, DEPOT, ef_search=ef_search, iterative=iterative)
    assert str(caught.value) == message


def test_groups_are_a_parameter_not_sql(db):
    hits = search(db, ["officers') OR true --"], DEPOT, k=10)
    assert {h.document for h in hits} <= visible(db, RESIDENT)


def test_a_withdrawn_document_is_never_found(db):
    db.execute("UPDATE documents SET current_version = NULL WHERE id LIKE 'PUB-DEPOT-%'")
    assert not any(h.document.startswith("PUB-DEPOT-") for h in search(db, RESIDENT, DEPOT, k=10))


# What the other two searches do.


def test_the_unfiltered_search_gives_a_resident_exempt_papers(db):
    assert any(h.document.startswith("CAB-2026-PROP-") for h in search_unfiltered(db, RESIDENT, DEPOT))


def test_filtering_after_ranking_leaves_a_resident_with_nothing(db):
    assert search_then_filter(db, RESIDENT, DEPOT, k=5) == []
    assert len(search(db, RESIDENT, DEPOT, k=5)) == 5


# count_results: counts obey the filter too.


def test_a_resident_counts_only_what_they_may_see(db):
    resident = count_results(db, RESIDENT, DEPOT, 0.3)
    officer = count_results(db, PROPERTY, DEPOT, 0.3)
    assert resident == 31
    assert officer > resident


def test_a_count_is_never_more_than_the_paragraphs_a_person_may_see(db):
    for groups in (RESIDENT, HOUSING, CABINET, POLICY):
        everything = count_results(db, groups, DEPOT, -1.0)
        total = db.execute(
            "SELECT count(*) FROM passages p JOIN documents d ON d.id = p.document_id "
            "WHERE may_see(d.audience, d.allowed, %s)",
            (groups,),
        ).fetchone()[0]
        assert everything == total


def test_a_paragraph_exactly_at_the_threshold_counts(db):
    # The highest similarity a resident may see, computed by the database the way the count computes it.
    highest = db.execute(
        "SELECT max(1 - (e.embedding <=> %s)) FROM passage_embeddings e JOIN documents d ON d.id = e.document_id "
        "WHERE may_see(d.audience, d.allowed, %s)",
        (vector_of(DEPOT), RESIDENT),
    ).fetchone()[0]
    assert count_results(db, RESIDENT, DEPOT, highest) >= 1


def test_a_withdrawn_document_is_not_counted(db):
    before = count_results(db, RESIDENT, DEPOT, 0.3)
    db.execute("UPDATE documents SET current_version = NULL WHERE id LIKE 'PUB-DEPOT-%'")
    assert count_results(db, RESIDENT, DEPOT, 0.3) == before - 30


def test_a_higher_threshold_counts_fewer(db):
    assert count_results(db, PROPERTY, DEPOT, 0.6) < count_results(db, PROPERTY, DEPOT, 0.3)


# leaks: the test that proves the search to the customer.


def test_the_filtered_search_leaks_nothing(db):
    queries = [DEPOT, "garden waste collection", "lone visit diary", "new parking zone roads"]
    assert leaks(db, PEOPLE, queries, search) == []


def test_the_unfiltered_search_is_caught(db):
    found = leaks(db, {"resident": RESIDENT}, [DEPOT], search_unfiltered)
    assert len(found) == 10
    assert all(line.startswith("resident got CAB-2026-PROP-") and line.endswith(" for query 1") for line in found)


def test_a_leak_line_names_ids_and_numbers_only(db):
    found = leaks(db, {"housing officer": HOUSING}, ["garden waste", "new parking zone roads"], search_unfiltered)
    assert "housing officer got DRAFT-PKG-001 for query 2" in found
    assert not any("parking" in line or "Draft" in line for line in found)


def test_an_unknown_answer_from_may_see_is_a_leak(db):
    # A rule that answers NULL proves nothing: leaks reports every result that may_see does not say true to.
    db.execute(
        "CREATE OR REPLACE FUNCTION may_see(audience text, allowed text[], groups text[]) RETURNS boolean "
        "LANGUAGE sql IMMUTABLE AS $$ SELECT NULL::boolean $$"
    )
    assert len(leaks(db, {"resident": RESIDENT}, [DEPOT], search_unfiltered)) == 10


def test_leaks_checks_every_person_and_query_in_order(db):
    found = leaks(db, {"a": RESIDENT, "b": HOUSING}, ["new parking zone roads", DEPOT], search_unfiltered)
    people_and_queries = [(line.split(" got ")[0], line.rsplit(" ", 1)[1]) for line in found]
    assert people_and_queries == sorted(people_and_queries)
    assert {p for p, _ in people_and_queries} == {"a", "b"}
