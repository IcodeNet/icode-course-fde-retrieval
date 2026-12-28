"""Tests for step 7.1. The council's index in PGlite (search_store.py, conftest.py) and golden.json; no network, no
key."""

import pytest
from golden import Case, load_golden
from search import create_index

from main import counts, golden_problems, split


@pytest.fixture
def db(conn):
    create_index(conn)
    return conn


def case(id, audience="resident", question=None, relevant=("POL-WST-002#p1",)):
    return Case(
        id=id, audience=audience, question=question or f"question {id} {len(relevant)}", relevant=tuple(relevant)
    )


# golden_problems: a golden set is checked before it measures anything.


def test_the_councils_golden_set_has_no_problems(db):
    assert golden_problems(db, load_golden()) == []


def test_a_residents_expected_answer_must_be_public(db):
    # Rewarding the search for returning an officers' paragraph to a resident would reward a leak.
    cases = [case("R1", relevant=["HR-POL-021#p1"]), case("R2", relevant=["DRAFT-WST-005#p1"])]
    assert golden_problems(db, cases) == [
        "R1: the resident audience may not see HR-POL-021#p1",
        "R2: the resident audience may not see DRAFT-WST-005#p1",
    ]


def test_an_officer_may_not_expect_the_policy_teams_draft(db):
    assert golden_problems(db, [case("O1", "officer", relevant=["DRAFT-WST-005#p1"])]) == [
        "O1: the officer audience may not see DRAFT-WST-005#p1"
    ]


def test_the_policy_team_may_expect_its_draft(db):
    assert golden_problems(db, [case("P1", "policy", relevant=["DRAFT-WST-005#p1"])]) == []


def test_a_paragraph_the_index_does_not_hold_is_a_problem(db):
    assert golden_problems(db, [case("R1", relevant=["POL-WST-002#p9"])]) == ["R1: POL-WST-002#p9 is not in the index"]


def test_a_case_with_no_relevant_paragraph_is_a_problem(db):
    assert golden_problems(db, [case("R1", relevant=[])]) == ["R1 has no relevant paragraph"]


def test_an_id_used_twice_is_a_problem(db):
    assert golden_problems(db, [case("R1", question="a"), case("R1", question="b")]) == ["R1 is used twice"]


def test_the_same_question_twice_for_one_audience_is_a_problem(db):
    cases = [case("R1", question="Garden  waste"), case("R2", question="garden waste")]
    assert golden_problems(db, cases) == ["R2 asks the same question as R1"]


def test_the_same_question_for_two_audiences_is_not(db):
    cases = [case("R1", question="garden waste"), case("O1", "officer", question="garden waste")]
    assert golden_problems(db, cases) == []


def test_problems_come_case_by_case_in_order(db):
    cases = [case("R1", relevant=["HR-POL-021#p1", "X#p1"]), case("R1", relevant=[])]
    assert golden_problems(db, cases) == [
        "R1: the resident audience may not see HR-POL-021#p1",
        "R1: X#p1 is not in the index",
        "R1 is used twice",
        "R1 has no relevant paragraph",
    ]


# counts: every audience, none left out.


def test_the_councils_set_has_cases_for_every_audience():
    assert counts(load_golden()) == {"resident": 18, "officer": 11, "policy": 11}


def test_an_audience_with_no_cases_counts_zero():
    assert counts([case("R1")]) == {"resident": 1, "officer": 0, "policy": 0}


# split: fixed once, by the ids.


def test_each_audience_is_split_in_half_rounded_up_to_tuning():
    tuning, held_out = split(load_golden())
    assert counts(tuning) == {"resident": 9, "officer": 6, "policy": 6}
    assert counts(held_out) == {"resident": 9, "officer": 5, "policy": 5}


def test_the_split_does_not_depend_on_the_order_of_the_cases():
    cases = load_golden()
    assert split(cases) == split(list(reversed(cases)))


def test_no_case_is_in_both_sets_or_lost():
    cases = load_golden()
    tuning, held_out = split(cases)
    assert sorted(c.id for c in tuning + held_out) == sorted(c.id for c in cases)
    assert not {c.id for c in tuning} & {c.id for c in held_out}


def test_the_split_is_by_the_hash_of_the_id():
    tuning, held_out = split(load_golden())
    assert [c.id for c in tuning][:3] == ["R09", "R05", "R16"]
    assert [c.id for c in held_out][:3] == ["R13", "R04", "R17"]
