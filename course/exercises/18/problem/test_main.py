"""Tests for step 1.5. 2,000 synthetic vectors in PGlite with pgvector (conftest.py); the same rows on every computer.

The index is built afresh for each test that needs it. The recall thresholds leave room for the index's own
randomness: an HNSW graph is built with random levels, so recall can differ a little from one build to the next.
"""

import psycopg
import pytest

from main import INDEX, Setting, create_hnsw_index, fill_bench, queries, recall, search, uses_index

PROBES = queries(12)


@pytest.fixture
def bench(conn):
    fill_bench(conn)
    return conn


@pytest.fixture
def indexed(bench):
    create_hnsw_index(bench)
    return bench


# create_hnsw_index


def test_the_index_is_built_for_cosine_distance_with_its_settings(bench):
    assert create_hnsw_index(bench, m=8, ef_construction=40) == INDEX
    [(definition,)] = bench.execute("SELECT indexdef FROM pg_indexes WHERE indexname = %s", (INDEX,)).fetchall()
    assert "hnsw" in definition and "vector_cosine_ops" in definition
    assert "m='8'" in definition.replace(" ", "") and "ef_construction='40'" in definition.replace(" ", "")


@pytest.mark.parametrize(
    ("m", "ef_construction", "message"),
    [
        (1, 64, "m must be from 2 to 100"),
        (101, 300, "m must be from 2 to 100"),
        (16, 31, "ef_construction must be at least 2 * m"),
    ],
)
def test_bad_index_settings_are_refused_before_building(bench, m, ef_construction, message):
    with pytest.raises(ValueError) as caught:
        create_hnsw_index(bench, m=m, ef_construction=ef_construction)
    assert str(caught.value) == message
    assert bench.execute("SELECT count(*) FROM pg_indexes WHERE indexname = %s", (INDEX,)).fetchone() == (0,)


# search and its settings


def test_an_exact_search_is_the_true_nearest_rows(bench):
    probe = PROBES[0]
    rows = bench.execute(
        "SELECT id FROM bench ORDER BY embedding <=> %s::vector, id LIMIT 10", (str(probe),)
    ).fetchall()
    assert search(bench, probe, 10, Setting(exact=True)) == [row[0] for row in rows]


def test_an_exact_search_does_not_use_the_index_and_an_approximate_one_does(indexed):
    assert uses_index(indexed, Setting()) is True
    assert uses_index(indexed, Setting(exact=True)) is False


def test_settings_last_for_one_transaction_only(indexed):
    search(indexed, PROBES[0], 10, Setting(ef_search=77, iterative="relaxed_order"))
    assert indexed.execute("SHOW hnsw.ef_search").fetchone() != ("77",)
    assert indexed.execute("SHOW enable_seqscan").fetchone() == ("on",)
    assert indexed.info.transaction_status == psycopg.pq.TransactionStatus.IDLE


@pytest.mark.parametrize(
    ("setting", "message"),
    [
        (Setting(ef_search=0), "ef_search must be from 1 to 1000"),
        (Setting(ef_search=1001), "ef_search must be from 1 to 1000"),
        (Setting(iterative="on"), "iterative must be off, relaxed_order or strict_order"),
        (Setting(iterative="off'; DROP TABLE bench; --"), "iterative must be off, relaxed_order or strict_order"),
    ],
)
def test_bad_search_settings_are_refused(indexed, setting, message):
    with pytest.raises(ValueError) as caught:
        search(indexed, PROBES[0], 10, setting)
    assert str(caught.value) == message
    assert indexed.execute("SELECT count(*) FROM bench").fetchone() == (2000,)


def test_results_come_nearest_first(indexed):
    ids = search(indexed, PROBES[1], 10, Setting(ef_search=10, iterative="relaxed_order"), "public")
    distances = [
        indexed.execute("SELECT embedding <=> %s::vector FROM bench WHERE id = %s", (str(PROBES[1]), i)).fetchone()[0]
        for i in ids
    ]
    assert distances == sorted(distances)


def test_an_audience_filter_keeps_only_that_audience(indexed):
    ids = search(indexed, PROBES[2], 10, Setting(exact=True), "public")
    assert len(ids) == 10 and all(i % 10 == 0 for i in ids)


# recall: what the index gives up


def test_an_exact_search_has_recall_one(bench):
    assert recall(bench, PROBES[:4], 10, Setting(exact=True)) == 1.0


def test_a_bigger_ef_search_finds_more(indexed):
    low = recall(indexed, PROBES, 10, Setting(ef_search=10))
    high = recall(indexed, PROBES, 10, Setting(ef_search=100))
    assert high >= 0.95
    assert low < high


def test_recall_is_a_share_rounded_to_four_places(indexed):
    value = recall(indexed, PROBES[:3], 10, Setting(ef_search=10))
    assert 0.0 <= value <= 1.0 and value == round(value, 4)


def test_recall_needs_a_probe(indexed):
    with pytest.raises(ValueError) as caught:
        recall(indexed, [], 10, Setting())
    assert str(caught.value) == "recall needs at least one probe"


def test_a_filter_with_no_rows_counts_as_found(indexed):
    assert recall(indexed, PROBES[:2], 10, Setting(), audience="members") == 1.0


# filtered searches: short results, and iterative scans


def test_a_filtered_search_comes_back_short_without_iterative_scans(indexed):
    # ef_search 10 gives the index 10 candidates; about one in ten is public, so most of the 10 places stay empty.
    counts = [len(search(indexed, probe, 10, Setting(ef_search=10), "public")) for probe in PROBES]
    assert sum(counts) / len(counts) < 5


def test_iterative_scans_fill_the_filtered_results(indexed):
    for mode in ("relaxed_order", "strict_order"):
        counts = [len(search(indexed, probe, 10, Setting(ef_search=10, iterative=mode), "public")) for probe in PROBES]
        assert counts == [10] * len(PROBES), mode
    assert recall(indexed, PROBES, 10, Setting(ef_search=10, iterative="relaxed_order"), "public") >= 0.9
