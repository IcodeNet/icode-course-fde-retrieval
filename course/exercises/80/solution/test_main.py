"""Tests for step 8.1. The council's criteria come from criteria.json (brief.py); no database, no model."""

import pytest
from brief import AUDIENCES, Criterion, load_criteria

from main import NO_CRITERIA, NOT_READY, criteria_problems, number, sign_off, verdicts

CRITERIA = load_criteria()


def criterion(metric, audience, comparison, target):
    return Criterion(metric=metric, audience=audience, comparison=comparison, target=target, why="agreed in a test")


def replaced(key, new):
    return [new if c.key == key else c for c in CRITERIA]


def all_met():
    return {c.key: c.target for c in CRITERIA}


def test_the_councils_criteria_have_no_problems():
    assert criteria_problems(CRITERIA) == []


def test_every_audience_has_every_number_and_the_service_has_its_times():
    keys = {c.key for c in CRITERIA}
    for audience in AUDIENCES:
        for metric in ("recall_at_5", "mrr", "leak_rate", "stale_rate"):
            assert f"{metric}/{audience}" in keys
    assert {"p95_ms/all", "freshness_minutes/all"} <= keys


@pytest.mark.parametrize(
    ("new", "problem"),
    [
        (criterion("leak_rate", "resident", "at_most", 0.01), "leak_rate/resident: a gate is at most 0"),
        (criterion("leak_rate", "resident", "at_least", 0), "leak_rate/resident: a gate is at most 0"),
        (criterion("stale_rate", "officer", "at_most", 0.05), "stale_rate/officer: a gate is at most 0"),
        (
            criterion("recall_at_5", "resident", "at_least", 85),
            "recall_at_5/resident: a score is at least a target above 0 and at most 1",
        ),
        (
            criterion("mrr", "councillor", "at_least", 0),
            "mrr/councillor: a score is at least a target above 0 and at most 1",
        ),
        (
            criterion("mrr", "councillor", "at_most", 0.6),
            "mrr/councillor: a score is at least a target above 0 and at most 1",
        ),
        (criterion("p95_ms", "all", "at_least", 500), "p95_ms/all: a time is at most a target above 0"),
        (criterion("p95_ms", "all", "at_most", 0), "p95_ms/all: a time is at most a target above 0"),
    ],
)
def test_a_criterion_that_cannot_be_signed_against_is_named(new, problem):
    problems = criteria_problems(replaced(new.key, new))
    assert problems == [problem]


def test_a_score_of_exactly_1_is_a_fair_target():
    assert criteria_problems(replaced("mrr/resident", criterion("mrr", "resident", "at_least", 1))) == []


def test_a_number_agreed_for_the_wrong_audience_is_named_and_the_missing_one_too():
    wrong = criterion("leak_rate", "all", "at_most", 0)
    problems = criteria_problems(replaced("leak_rate/officer", wrong))
    assert problems == ["leak_rate/all: leak_rate is agreed per audience", "leak_rate/officer: no criterion"]
    wrong = criterion("p95_ms", "resident", "at_most", 500)
    problems = criteria_problems(replaced("p95_ms/all", wrong))
    assert problems == ["p95_ms/resident: p95_ms is agreed for the whole service", "p95_ms/all: no criterion"]


def test_a_criterion_agreed_twice_is_named_once():
    extra = criterion("recall_at_5", "officer", "at_least", 0.9)
    problems = criteria_problems([*CRITERIA, extra, extra])
    assert problems == ["recall_at_5/officer: agreed more than once"]


def test_missing_criteria_are_named_in_order():
    kept = [c for c in CRITERIA if c.key not in {"stale_rate/councillor", "mrr/resident", "freshness_minutes/all"}]
    assert criteria_problems(kept) == [
        "mrr/resident: no criterion",
        "stale_rate/councillor: no criterion",
        "freshness_minutes/all: no criterion",
    ]


def test_no_criteria_at_all_is_every_criterion_missing():
    assert len(criteria_problems([])) == 14


def test_a_target_met_exactly_is_met():
    report = verdicts(CRITERIA, all_met())
    assert [v.status for v in report] == ["met"] * len(CRITERIA)
    assert sign_off(report) == "Ready to sign: all 14 criteria are met."


def test_a_number_on_the_wrong_side_is_missed():
    measured = all_met() | {"recall_at_5/officer": 0.84, "leak_rate/resident": 0.071, "p95_ms/all": 501}
    report = {v.criterion.key: v for v in verdicts(CRITERIA, measured)}
    assert report["recall_at_5/officer"].status == "missed"
    assert report["leak_rate/resident"].status == "missed"
    assert report["p95_ms/all"].status == "missed"
    assert report["recall_at_5/officer"].measured == 0.84
    assert report["mrr/officer"].status == "met"


def test_a_number_not_measured_is_never_met():
    measured = all_met()
    del measured["p95_ms/all"]
    measured["stale_rate/officer"] = None
    report = {v.criterion.key: v for v in verdicts(CRITERIA, measured)}
    assert report["p95_ms/all"].status == "not measured"
    assert report["p95_ms/all"].measured is None
    assert report["stale_rate/officer"].status == "not measured"


def test_verdicts_keep_the_order_of_the_criteria():
    assert [v.criterion for v in verdicts(CRITERIA, {})] == CRITERIA


def test_the_sign_off_names_what_stops_it_in_order():
    measured = all_met() | {"recall_at_5/resident": 0.8, "leak_rate/officer": 0.25}
    del measured["p95_ms/all"]
    assert sign_off(verdicts(CRITERIA, measured)) == "\n".join(
        [
            NOT_READY,
            "- recall_at_5/resident: measured 0.8, agreed at least 0.85",
            "- leak_rate/officer: measured 0.25, agreed at most 0",
            "- p95_ms/all: not measured, agreed at most 500",
        ]
    )


def test_a_sign_off_on_nothing_is_not_ready():
    assert sign_off([]) == NO_CRITERIA


def test_a_sign_off_against_criteria_that_cannot_be_signed_against_is_not_ready():
    # A missing gate, and a leak "target" of 1: the numbers meet these criteria, and the council still cannot sign.
    kept = [c for c in CRITERIA if c.key != "leak_rate/resident"]
    loose = replaced("leak_rate/officer", criterion("leak_rate", "officer", "at_most", 1))
    assert sign_off(verdicts(kept, all_met())) == "\n".join([NOT_READY, "- leak_rate/resident: no criterion"])
    measured = all_met() | {"leak_rate/officer": 0.125}
    assert sign_off(verdicts(loose, measured)) == "\n".join([NOT_READY, "- leak_rate/officer: a gate is at most 0"])


# number: how the sign-off writes a number, as step 7.2's shown does.


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (0.0, "0"),
        (0.85, "0.85"),
        (500.0, "500"),
        (500.04, "500.04"),
        (1 / 2001, "0.00049975"),
        # Cut off after the sixth figure, not rounded: a recall just under 0.85 never reads 0.85.
        (0.8499999, "0.849999"),
        (2 / 3, "0.666666"),
        # Never written in powers of ten.
        (4.99998e-06, "0.00000499998"),
    ],
)
def test_number_writes_up_to_6_figures_cut_off_and_never_in_powers_of_ten(value, text):
    assert number(value) == text


def test_a_recall_a_hair_under_its_target_is_not_written_as_the_target():
    measured = all_met() | {"recall_at_5/resident": 0.8499999}
    assert sign_off(verdicts(CRITERIA, measured)) == "\n".join(
        [NOT_READY, "- recall_at_5/resident: measured 0.849999, agreed at least 0.85"]
    )


@pytest.mark.parametrize(
    ("value", "comparison", "text"),
    [
        # A number that must be at least its target is cut down, away from the pass.
        (0.8499999, "at_least", "0.849999"),
        (500.0009, "at_least", "500"),
        # A number that must be at most its target is cut up, away from the pass.
        (500.0009, "at_most", "500.001"),
        (0.8499999, "at_most", "0.85"),
        (1 / 2001, "at_most", "0.000499751"),
        (500.04, "at_most", "500.04"),
    ],
)
def test_number_cuts_away_from_the_pass(value, comparison, text):
    assert number(value, comparison) == text


def test_a_p95_a_hair_over_its_limit_is_not_written_as_the_limit():
    measured = all_met() | {"p95_ms/all": 500.0009}
    assert sign_off(verdicts(CRITERIA, measured)) == "\n".join(
        [NOT_READY, "- p95_ms/all: measured 500.001, agreed at most 500"]
    )
