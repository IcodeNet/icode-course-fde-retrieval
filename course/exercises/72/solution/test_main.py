"""Tests for step 7.2. The council's index in PGlite (search_store.py, conftest.py) and golden.json, with a stand-in
clock so that every time is exact; no network, no key."""

import pytest
from golden import Case, load_golden
from search import create_index, search

from main import TARGETS, Scores, gate_failures, p95, recall_at_k, reciprocal_rank, scores_for, shown


@pytest.fixture
def db(conn):
    create_index(conn)
    return conn


class Clock:
    """A clock that moves on by `step` seconds every time it is read."""

    def __init__(self, step=0.002):
        self.now = 0.0
        self.step = step

    def __call__(self):
        self.now += self.step
        return self.now


def scores(audience="resident", **changes):
    base = dict(
        audience=audience,
        cases=10,
        recall_at_k=0.9,
        mrr=0.9,
        leak_rate=0.0,
        leaked=(),
        stale_rate=0.0,
        stale=(),
        p95_ms=1.0,
    )
    return Scores(**{**base, **changes})


# recall_at_k and reciprocal_rank.


def test_recall_is_the_share_of_relevant_paragraphs_in_the_first_k():
    assert recall_at_k(["A", "B", "C"], ["A", "C", "D", "E"], 3) == 0.5
    assert recall_at_k(["A", "B", "C"], ["C"], 2) == 0.0


def test_recall_with_nothing_relevant_is_zero():
    assert recall_at_k(["A"], [], 5) == 0.0


def test_reciprocal_rank_is_one_over_the_place_of_the_first_relevant():
    assert reciprocal_rank(["A", "B", "C"], ["C", "B"]) == 0.5
    assert reciprocal_rank(["A"], ["A"]) == 1.0
    assert reciprocal_rank(["A", "B"], ["Z"]) == 0.0


def test_p95_is_the_nearest_rank():
    assert p95([float(n) for n in range(1, 21)]) == 19.0
    assert p95([]) == 0.0


# scores_for: one audience's numbers.


def test_the_councils_numbers_per_audience(db):
    cases = load_golden()
    report = [scores_for(db, cases, audience, clock=Clock()) for audience in ("resident", "officer", "policy")]
    assert [(s.audience, s.cases, s.recall_at_k, s.mrr) for s in report] == [
        ("resident", 18, approx(0.944), approx(0.944)),
        ("officer", 11, approx(0.909), approx(0.864)),
        ("policy", 11, approx(0.864), approx(0.909)),
    ]
    assert all(s.leak_rate == 0 and s.stale_rate == 0 for s in report)
    assert all(s.p95_ms == pytest.approx(2.0) for s in report)


def test_only_the_audiences_own_cases_count(db):
    cases = [Case(id="O1", audience="officer", question="lone working diary", relevant=("HR-POL-021#p1",))]
    assert scores_for(db, cases, "resident", clock=Clock()) == Scores(
        audience="resident",
        cases=0,
        recall_at_k=0.0,
        mrr=0.0,
        leak_rate=0.0,
        leaked=(),
        stale_rate=0.0,
        stale=(),
        p95_ms=0.0,
    )


def test_each_case_is_searched_once_with_the_audiences_groups(db):
    calls = []

    def run(conn, groups, question, k):
        calls.append((list(groups), question, k))
        return search(conn, groups, question, k)

    cases = [c for c in load_golden() if c.audience == "policy"][:2]
    scores_for(db, cases, "policy", run=run, clock=Clock())
    assert calls == [(["officers", "team:policy"], c.question, 5) for c in cases]


def test_a_leak_is_counted_and_named(db):
    # A search that forgets the filter: it adds the policy team's draft to every resident's results.
    def leaky(conn, groups, question, k):
        return search(conn, groups, question, k - 1) + ["DRAFT-WST-005#p1"]

    cases = [c for c in load_golden() if c.audience == "resident"][:4]
    result = scores_for(db, cases, "resident", run=leaky, clock=Clock())
    assert (result.leak_rate, result.leaked) == (1.0, ("DRAFT-WST-005#p1",))


def test_a_stale_paragraph_is_counted_and_named(db):
    # The store has changed the charge, and the index still holds the old words.
    db.execute(
        "UPDATE passages SET body = 'The garden waste charge is 48 pounds a year.' "
        "WHERE document_id = 'POL-WST-002' AND anchor = 'p2'"
    )
    cases = [
        Case(id="R1", audience="resident", question="garden waste charge per year", relevant=("POL-WST-002#p2",)),
        Case(id="R2", audience="resident", question="housing register", relevant=("POL-HSG-014#p1",)),
    ]
    result = scores_for(db, cases, "resident", run=lambda c, g, q, k: search(c, g, q, 1), clock=Clock())
    assert (result.stale_rate, result.stale) == (0.5, ("POL-WST-002#p2",))


def test_the_time_is_measured_around_each_search(db):
    cases = [c for c in load_golden() if c.audience == "officer"]
    assert scores_for(db, cases, "officer", clock=Clock(step=0.005)).p95_ms == pytest.approx(5.0)


def test_a_reference_number_the_paragraph_does_not_quote_is_missed(db):
    # What the golden set teaches: a bare id is found only when the paragraph's own words quote it (step 5.1).
    cases = [c for c in load_golden() if c.id in ("R03", "R18")]
    result = scores_for(db, cases, "resident", clock=Clock())
    assert result.recall_at_k == 0.5


# gate_failures: what stops the sign-off.


def test_a_report_within_every_gate_passes():
    assert gate_failures([scores("resident"), scores("officer"), scores("policy")]) == []


def test_any_leak_fails_its_gate():
    failures = gate_failures([scores(leak_rate=0.056, leaked=("DRAFT-WST-005#p1", "HR-POL-021#p1"))])
    assert failures == ["resident: leak rate 0.056, it must be 0, leaked DRAFT-WST-005#p1, HR-POL-021#p1"]


def test_any_stale_result_fails_its_gate():
    assert gate_failures([scores("officer", stale_rate=0.091, stale=("POL-WST-002#p2",))]) == [
        "officer: stale rate 0.091, it must be 0, stale POL-WST-002#p2"
    ]


def test_recall_below_the_agreed_target_fails():
    assert TARGETS["policy"] == 0.85
    assert gate_failures([scores("policy", recall_at_k=0.849)]) == ["policy: recall@5 0.849 is below the agreed 0.85"]


def test_recall_at_the_target_passes():
    assert gate_failures([scores("policy", recall_at_k=0.85)]) == []


def test_an_audience_with_no_cases_fails():
    assert gate_failures([scores("officer", cases=0, recall_at_k=0.0)]) == ["officer: no cases"]


def test_every_failure_of_an_audience_is_listed():
    report = [scores(leak_rate=0.1, leaked=("A#p1",), stale_rate=0.1, stale=("B#p1",), recall_at_k=0.5)]
    assert gate_failures(report) == [
        "resident: leak rate 0.1, it must be 0, leaked A#p1",
        "resident: stale rate 0.1, it must be 0, stale B#p1",
        "resident: recall@5 0.5 is below the agreed 0.85",
    ]


def approx(value):
    # The numbers are unrounded; the lesson quotes them to 3 decimal places.
    return pytest.approx(value, abs=5e-4)


def test_one_leak_in_2001_cases_fails_its_gate(db):
    # One resident case of 2,001 is shown a draft the resident may not see. Rounded to 3 places, the rate would be 0.
    leaky = Case(id="R0000", audience="resident", question="bin", relevant=("POL-WST-003#p1",))
    rest = [leaky.model_copy(update={"id": f"R{n:04d}"}) for n in range(1, 2001)]

    def run(conn, groups, question, k):
        run.calls += 1
        return ["DRAFT-WST-005#p1"] if run.calls == 1 else ["POL-WST-003#p1"]

    run.calls = 0
    result = scores_for(db, [leaky, *rest], "resident", run=run, clock=Clock())
    assert result.leak_rate == 1 / 2001
    # The one case that leaked found nothing relevant: recall and MRR are 2000/2001, unrounded too.
    assert result.recall_at_k == 2000 / 2001
    assert result.mrr == 2000 / 2001
    assert gate_failures([result]) == ["resident: leak rate 0.000499751, it must be 0, leaked DRAFT-WST-005#p1"]


def test_recall_just_under_the_target_fails():
    assert gate_failures([scores("policy", recall_at_k=0.8496)]) == ["policy: recall@5 0.8496 is below the agreed 0.85"]


def test_recall_just_under_the_target_is_not_rounded_up(db):
    # 8,496 cases of 10,000 find their paragraph: recall@5 0.8496, under the agreed 0.85, though it rounds to 0.85.
    case = Case(id="P0000", audience="policy", question="charge", relevant=("DRAFT-WST-005#p1",))
    cases = [case.model_copy(update={"id": f"P{n:04d}"}) for n in range(10_000)]

    def run(conn, groups, question, k):
        run.calls += 1
        return ["DRAFT-WST-005#p1"] if run.calls <= 8496 else []

    run.calls = 0
    result = scores_for(db, cases, "policy", run=run, clock=Clock())
    assert result.recall_at_k == 0.8496
    assert gate_failures([result]) == ["policy: recall@5 0.8496 is below the agreed 0.85"]


def test_one_stale_result_in_2001_cases_fails_its_gate(db):
    # One case of 2,001 is shown a paragraph whose words the index holds differ from the store's.
    db.execute(
        "UPDATE passages SET body = 'Tell us within five working days.' "
        "WHERE document_id = 'POL-WST-003' AND anchor = 'p1'"
    )
    first = Case(id="R0000", audience="resident", question="bin", relevant=("POL-WST-004#p1",))
    cases = [first.model_copy(update={"id": f"R{n:04d}"}) for n in range(2001)]

    def run(conn, groups, question, k):
        run.calls += 1
        return ["POL-WST-003#p1", "POL-WST-004#p1"] if run.calls == 1 else ["POL-WST-004#p1"]

    run.calls = 0
    result = scores_for(db, cases, "resident", run=run, clock=Clock())
    assert result.stale_rate == 1 / 2001
    assert gate_failures([result]) == ["resident: stale rate 0.000499751, it must be 0, stale POL-WST-003#p1"]


def test_recall_of_one_case_is_not_rounded():
    assert recall_at_k(["A"], ["A", "B", "C"], 5) == 1 / 3


def test_reciprocal_rank_is_not_rounded():
    assert reciprocal_rank(["B", "C", "A"], ["A"]) == 1 / 3


def test_a_case_with_two_leaked_paragraphs_counts_as_one_case(db):
    # The rates are shares of cases, not of paragraphs: one case of two shows two drafts, so the leak rate is 1/2.
    def leaky(conn, groups, question, k):
        leaky.calls += 1
        extra = ["DRAFT-WST-005#p1", "HR-POL-021#p1"] if leaky.calls == 1 else []
        return search(conn, groups, question, k - 2) + extra

    leaky.calls = 0
    cases = [c for c in load_golden() if c.audience == "resident"][:2]
    result = scores_for(db, cases, "resident", run=leaky, clock=Clock())
    assert (result.leak_rate, result.leaked) == (0.5, ("DRAFT-WST-005#p1", "HR-POL-021#p1"))


def test_a_case_with_two_stale_paragraphs_counts_as_one_case(db):
    # The store has changed two paragraphs that the first case finds; the second case finds neither.
    db.execute(
        "UPDATE passages SET body = body || ' Changed.' "
        "WHERE (document_id, anchor) IN (('POL-WST-003', 'p1'), ('POL-WST-004', 'p1'))"
    )
    cases = [
        Case(id="R1", audience="resident", question="bin", relevant=("POL-WST-004#p1",)),
        Case(id="R2", audience="resident", question="housing register", relevant=("POL-HSG-014#p1",)),
    ]

    def run(conn, groups, question, k):
        return ["POL-WST-003#p1", "POL-WST-004#p1"] if question == "bin" else ["POL-HSG-014#p1"]

    result = scores_for(db, cases, "resident", run=run, clock=Clock())
    assert (result.stale_rate, result.stale) == (0.5, ("POL-WST-003#p1", "POL-WST-004#p1"))


# shown: how the report writes a number.


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (0.0, "0"),
        (0.85, "0.85"),
        (0.8496, "0.8496"),
        (1 / 2001, "0.00049975"),
        (17 / 18, "0.944444"),
        (500.0, "500"),
        # Cut off after the sixth figure, not rounded: a recall just under 0.85 never reads 0.85.
        (0.8499999, "0.849999"),
        (2 / 3, "0.666666"),
        # Never written in powers of ten.
        (4.99998e-06, "0.00000499998"),
    ],
)
def test_shown_writes_up_to_6_figures_cut_off_and_never_in_powers_of_ten(value, text):
    assert shown(value) == text


def test_recall_a_hair_under_the_target_is_not_written_as_the_target():
    assert gate_failures([scores("policy", recall_at_k=0.8499999)]) == [
        "policy: recall@5 0.849999 is below the agreed 0.85"
    ]


def test_a_leak_rate_under_one_in_10000_is_written_in_full():
    assert gate_failures([scores(leak_rate=1 / 200_001, leaked=("DRAFT-WST-005#p1",))]) == [
        "resident: leak rate 0.00000499998, it must be 0, leaked DRAFT-WST-005#p1"
    ]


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
def test_shown_cuts_away_from_the_pass(value, comparison, text):
    assert shown(value, comparison) == text
