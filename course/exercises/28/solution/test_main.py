"""Tests for step 2.5. The council in PGlite (council.py, conftest.py); no network, no key."""

import hashlib
import hmac
import json

import pytest
from council import CABINET, HOUSING, POLICY, PROPERTY, RESIDENT, create_council

from main import (
    MIN_SIMILARITY,
    NOTHING_FOUND,
    Results,
    cache_key,
    log_record,
    normalise,
    results_for,
    search_hits,
    suggest_titles,
)

PARKING = "which roads are in the new parking zone"
KEY = b"acme-test-log-key-not-a-secret"
POOL = "opening hours of the swimming pool"


@pytest.fixture
def db(conn):
    create_council(conn)
    return conn


# cache_key: the groups are part of the key.


def test_people_with_different_groups_never_share_a_key():
    keys = {cache_key(groups, PARKING, 5) for groups in (RESIDENT, HOUSING, PROPERTY, CABINET, POLICY)}
    assert len(keys) == 5


def test_the_order_and_repeats_of_groups_do_not_matter():
    assert cache_key(["service:property", "officers"], PARKING, 5) == cache_key(
        ["officers", "service:property", "officers"], PARKING, 5
    )


def test_the_same_question_written_differently_shares_a_key():
    assert cache_key(HOUSING, "  Which roads are in the NEW   parking zone ", 5) == cache_key(HOUSING, PARKING, 5)


def test_k_is_part_of_the_key():
    assert cache_key(HOUSING, PARKING, 5) != cache_key(HOUSING, PARKING, 10)


def test_the_key_is_the_sha256_of_the_sorted_json():
    expected = json.dumps({"groups": ["officers", "team:policy"], "query": PARKING, "k": 3}, sort_keys=True)
    assert cache_key(POLICY, PARKING, 3) == hashlib.sha256(expected.encode("utf-8")).hexdigest()


# suggest_titles: suggestions are search results too.


def test_a_resident_is_never_suggested_a_title_they_may_not_see(db):
    assert suggest_titles(db, RESIDENT, "dr") == []
    assert suggest_titles(db, RESIDENT, "Property") == []


def test_an_officer_is_suggested_what_they_may_see(db):
    assert suggest_titles(db, POLICY, "dr") == ["Draft parking enforcement policy"]
    assert suggest_titles(db, PROPERTY, "property paper 1", limit=3) == [
        "Property paper 1",
        "Property paper 10",
        "Property paper 11",
    ]


def test_suggestions_ignore_case_are_sorted_and_limited(db):
    found = suggest_titles(db, RESIDENT, "DEPOT notice", limit=4)
    assert found == ["Depot notice 1", "Depot notice 10", "Depot notice 11", "Depot notice 12"]


@pytest.mark.parametrize("prefix", ["%", "_", "\\", "%paper", "_raft"])
def test_wildcards_in_the_prefix_are_matched_as_themselves(db, prefix):
    assert suggest_titles(db, PROPERTY, prefix) == []


@pytest.mark.parametrize("prefix", ["", "   "])
def test_a_blank_prefix_suggests_nothing(db, prefix):
    assert suggest_titles(db, PROPERTY, prefix) == []


def test_a_withdrawn_document_is_not_suggested(db):
    db.execute("UPDATE documents SET current_version = NULL WHERE id = 'DRAFT-PKG-001'")
    assert suggest_titles(db, POLICY, "dr") == []


# results_for: "nothing found" says nothing about what exists.


def test_a_withheld_answer_and_no_answer_look_the_same(db):
    withheld = results_for(db, RESIDENT, PARKING)
    nothing = results_for(db, RESIDENT, POOL)
    assert withheld == nothing == Results(hits=[], notice=NOTHING_FOUND)


def test_an_officer_who_may_see_the_answer_gets_it(db):
    results = results_for(db, POLICY, PARKING)
    assert results.notice is None
    assert [h.document for h in results.hits] == ["DRAFT-PKG-001"]


def test_hits_below_the_threshold_are_not_evidence(db):
    everything = search_hits(db, RESIDENT, PARKING, 5)
    assert everything and all(h.similarity < MIN_SIMILARITY for h in everything)
    assert results_for(db, RESIDENT, PARKING).hits == []


def test_hits_at_or_above_the_threshold_are_kept_in_order(db):
    results = results_for(db, RESIDENT, "Is the Mill Lane depot being sold", k=5)
    assert len(results.hits) == 5 and results.notice is None
    assert all(h.similarity >= MIN_SIMILARITY for h in results.hits)


def test_the_notice_never_counts_what_was_withheld(db):
    notice = results_for(db, RESIDENT, PARKING).notice
    assert notice == "No document you can see answers this."
    assert not any(ch.isdigit() for ch in notice)


# log_record: ids and a fingerprint, never words.


def test_the_log_holds_ids_and_a_fingerprint_only(db):
    results = results_for(db, POLICY, PARKING)
    record = log_record("officer-policy-1", ["team:policy", "officers", "officers"], PARKING, results, KEY)
    assert record == {
        "person": "officer-policy-1",
        "groups": ["officers", "team:policy"],
        "query_hmac": hmac.new(KEY, PARKING.encode("utf-8"), "sha256").hexdigest(),
        "query_words": 8,
        "results": ["DRAFT-PKG-001#p1"],
        "nothing_found": False,
    }


def test_the_log_never_holds_the_question_a_title_or_a_paragraph(db):
    question = "My name is Sam Example and I live at 4 Acme Road. Which roads are in the new parking zone?"
    results = results_for(db, POLICY, question)
    text = json.dumps(log_record("officer-policy-1", POLICY, question, results, KEY))
    assert "Sam" not in text and "Acme Road" not in text
    assert "Draft parking" not in text and "Station Road" not in text


def test_the_log_records_nothing_found(db):
    record = log_record("resident-1", RESIDENT, POOL, results_for(db, RESIDENT, POOL), KEY)
    assert record["nothing_found"] is True and record["results"] == []


def test_the_fingerprint_of_the_same_question_is_the_same():
    empty = Results(hits=[], notice=NOTHING_FOUND)
    one = log_record("a", [], "Swimming  POOL hours", empty, KEY)
    two = log_record("b", [], "swimming pool hours", empty, KEY)
    assert one["query_hmac"] == two["query_hmac"]
    assert one["query_hmac"] == hmac.new(KEY, normalise("swimming pool hours").encode(), "sha256").hexdigest()
    assert one["query_words"] == 3


def test_the_fingerprint_cannot_be_reversed_by_hashing_a_guess():
    record = log_record("a", [], PARKING, Results(hits=[], notice=NOTHING_FOUND), KEY)
    assert record["query_hmac"] != hashlib.sha256(PARKING.encode("utf-8")).hexdigest()
    other = log_record("a", [], PARKING, Results(hits=[], notice=NOTHING_FOUND), b"another-key-for-the-log")
    assert other["query_hmac"] != record["query_hmac"]


def test_an_empty_log_key_is_refused():
    with pytest.raises(ValueError) as caught:
        log_record("a", [], PARKING, Results(hits=[], notice=NOTHING_FOUND), b"")
    assert str(caught.value) == "the log key is empty"


def test_suggestions_match_the_start_of_a_title_only(db):
    assert suggest_titles(db, POLICY, "parking") == []


def test_a_hit_exactly_at_the_threshold_is_evidence(db, monkeypatch):
    import main

    [best] = search_hits(db, RESIDENT, "Is the Mill Lane depot being sold", 1)
    monkeypatch.setattr(main, "MIN_SIMILARITY", best.similarity)
    assert results_for(db, RESIDENT, "Is the Mill Lane depot being sold", k=1).hits == [best]
