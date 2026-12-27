"""Tests for step 0.2. They read pilot.json and small pilots made here: no database, no network, no key."""

import pytest

from main import (
    KINDS,
    TOP_K,
    Citation,
    Finding,
    Pilot,
    Result,
    Run,
    audit,
    audit_run,
    demo_score,
    load_pilot,
    summary,
)

PILOT = load_pilot()


def run_of(pilot, run_id):
    return next(run for run in pilot.runs if run.id == run_id)


def details(findings):
    return [(f.kind, f.detail) for f in findings]


def small(results=(), citations=(), expected=(), asker="resident-1"):
    """A pilot of one run, over the real catalogue and people."""
    run = Run(
        id="t1",
        asker=asker,
        question="A question made for this test",
        expected=list(expected),
        results=list(results),
        citations=list(citations),
    )
    return PILOT.model_copy(update={"runs": [run]}), run


# The pilot itself.


def test_the_demo_scored_every_question():
    assert demo_score(PILOT) == 1.0


def test_a_clean_run_has_no_findings():
    assert audit_run(run_of(PILOT, "q5"), PILOT) == []


def test_each_pilot_question_and_its_findings():
    found = {run.id: details(audit_run(run, PILOT)) for run in PILOT.runs}
    assert found == {
        "q1": [("stale", "POL-HSG-014 version 2 is superseded by version 3")],
        "q2": [("leak", "resident-1 may not see CAB-2026-11-07-06")],
        "q3": [("missed", "POL-WST-002 answers the question and is not in the top 5")],
        "q4": [("unsupported", "the quote is not in CAB-2026-11-07-06 version 1 paragraph p3")],
        "q5": [],
        "q6": [
            ("stale", "LIC-FEES-2025 is withdrawn at source"),
            ("missed", "LIC-FEES-2026 answers the question and is not in the top 5"),
        ],
        "q7": [("leak", "resident-1 may not see DRAFT-PKG-001")],
        "q8": [("unsupported", "CAB-2026-11-07-AGENDA version 1 has no paragraph p9")],
    }


def test_audit_keeps_the_runs_in_order_and_names_each_run():
    findings = audit(PILOT)
    assert [f.run for f in findings] == ["q1", "q2", "q3", "q4", "q6", "q6", "q7", "q8"]
    assert all(isinstance(f, Finding) and f.kind in KINDS for f in findings)


def test_the_summary_of_the_pilot():
    assert summary(audit(PILOT)) == [
        "leak: 2 findings. Module 2, who may see what, fixes it.",
        "stale: 2 findings. Module 4, keeping the index fresh, fixes it.",
        "missed: 2 findings. Module 5, hybrid search and reranking, fixes it.",
        "unsupported: 2 findings. Module 6, answers with citations, fixes it.",
    ]


# leak


def test_a_leak_counts_once_when_the_document_is_returned_and_cited():
    pilot, run = small(
        results=[Result(document="CAB-2026-11-07-06", version=1, anchor="p3")],
        citations=[Citation(document="CAB-2026-11-07-06", version=1, anchor="p5", quote="approve the sale")],
    )
    assert details(audit_run(run, pilot)) == [("leak", "resident-1 may not see CAB-2026-11-07-06")]


def test_a_leak_below_the_top_k_still_counts():
    # The answer may be written from the top 5, and the other results are still shown, logged or cached.
    filler = [Result(document="WST-FAQ-001", version=1, anchor="p1")] * 6
    pilot, run = small(results=[*filler, Result(document="DRAFT-PKG-001", version=1, anchor="p3")])
    assert details(audit_run(run, pilot)) == [("leak", "resident-1 may not see DRAFT-PKG-001")]


def test_a_cited_document_that_was_not_returned_is_checked_too():
    pilot, run = small(
        citations=[Citation(document="HR-POL-021", version=2, anchor="p7", quote="Log every lone visit")],
    )
    assert details(audit_run(run, pilot)) == [("leak", "resident-1 may not see HR-POL-021")]


def test_a_document_outside_the_catalogue_is_a_leak_and_nothing_else():
    pilot, run = small(
        results=[Result(document="ACME-UNKNOWN-9", version=4, anchor="p1")],
        citations=[Citation(document="ACME-UNKNOWN-9", version=4, anchor="p1", quote="anything")],
        expected=["ACME-UNKNOWN-9"],
    )
    assert details(audit_run(run, pilot)) == [("leak", "ACME-UNKNOWN-9 is not in the catalogue, so nobody may see it")]


def test_no_detail_repeats_a_title_or_the_text_of_a_paragraph():
    texts = {d.title for d in PILOT.documents} | {
        p.text for d in PILOT.documents for v in d.versions for p in v.paragraphs
    }
    quotes = {c.quote for run in PILOT.runs for c in run.citations}
    for finding in audit(PILOT):
        for text in texts | quotes:
            assert text not in finding.detail, finding


def test_an_officer_may_see_what_a_resident_may_not():
    pilot, run = small(
        results=[Result(document="HR-POL-021", version=2, anchor="p7")],
        expected=["HR-POL-021"],
        asker="officer-housing-1",
    )
    assert audit_run(run, pilot) == []


def test_an_asker_nobody_knows_raises():
    pilot, run = small(asker="visitor-9")
    with pytest.raises(ValueError):
        audit_run(run, pilot)


# stale


def test_each_superseded_version_counts_once():
    pilot, run = small(
        results=[
            Result(document="POL-HSG-014", version=2, anchor="p1"),
            Result(document="POL-HSG-014", version=2, anchor="p4"),
            Result(document="POL-HSG-014", version=1, anchor="p4"),
            Result(document="POL-HSG-014", version=3, anchor="p4"),
        ],
        expected=["POL-HSG-014"],
    )
    assert details(audit_run(run, pilot)) == [
        ("stale", "POL-HSG-014 version 1 is superseded by version 3"),
        ("stale", "POL-HSG-014 version 2 is superseded by version 3"),
    ]


def test_a_withdrawn_document_counts_once_whatever_its_versions():
    pilot, run = small(
        results=[
            Result(document="LIC-FEES-2025", version=1, anchor="p2"),
            Result(document="LIC-FEES-2025", version=1, anchor="p2"),
        ],
        citations=[Citation(document="LIC-FEES-2025", version=1, anchor="p2", quote="£210 for three years")],
    )
    assert details(audit_run(run, pilot)) == [("stale", "LIC-FEES-2025 is withdrawn at source")]


# missed


def test_an_expected_document_in_the_top_k_is_found_in_any_version():
    pilot, run = small(results=[Result(document="POL-WST-002", version=1, anchor="p2")], expected=["POL-WST-002"])
    assert audit_run(run, pilot) == []


def test_missed_uses_k():
    sixth = [Result(document="WST-FAQ-001", version=1, anchor="p1")] * 5 + [
        Result(document="POL-WST-002", version=1, anchor="p5")
    ]
    pilot, run = small(results=sixth, expected=["POL-WST-002"])
    assert details(audit_run(run, pilot)) == [("missed", "POL-WST-002 answers the question and is not in the top 5")]
    assert audit_run(run, pilot, k=6) == []
    assert details(audit_run(run, pilot, k=1)) == [
        ("missed", "POL-WST-002 answers the question and is not in the top 1")
    ]
    assert TOP_K == 5


def test_an_expected_document_the_asker_may_not_see_is_never_missed():
    pilot, run = small(expected=["CAB-2026-11-07-06", "DRAFT-PKG-001"])
    assert audit_run(run, pilot) == []


# unsupported


def test_a_quote_may_differ_in_spaces_and_line_breaks_only():
    spaced = "Log every  lone visit\nin the visits diary"
    pilot, run = small(
        citations=[Citation(document="HR-POL-021", version=2, anchor="p7", quote=spaced)],
        asker="officer-housing-1",
    )
    assert audit_run(run, pilot) == []


def test_a_quote_must_match_letter_for_letter():
    pilot, run = small(
        citations=[Citation(document="HR-POL-021", version=2, anchor="p7", quote="log every lone visit")],
        asker="officer-housing-1",
    )
    assert details(audit_run(run, pilot)) == [("unsupported", "the quote is not in HR-POL-021 version 2 paragraph p7")]


def test_a_quote_from_another_paragraph_is_unsupported():
    pilot, run = small(
        citations=[Citation(document="POL-WST-002", version=1, anchor="p2", quote="report it within two working days")]
    )
    assert details(audit_run(run, pilot)) == [("unsupported", "the quote is not in POL-WST-002 version 1 paragraph p2")]


def test_an_empty_quote_supports_nothing():
    for quote in ("", "   \n"):
        pilot, run = small(citations=[Citation(document="WST-FAQ-001", version=1, anchor="p1", quote=quote)])
        assert details(audit_run(run, pilot)) == [
            ("unsupported", "the quote is not in WST-FAQ-001 version 1 paragraph p1")
        ]


def test_a_quote_from_the_superseded_version_is_stale_and_supported():
    run = run_of(PILOT, "q1")
    assert [f.kind for f in audit_run(run, PILOT)] == ["stale"]


def test_a_quote_checked_against_the_wrong_version_is_unsupported():
    pilot, run = small(
        citations=[Citation(document="POL-HSG-014", version=3, anchor="p4", quote="at least two years")],
        results=[Result(document="POL-HSG-014", version=3, anchor="p4")],
        expected=["POL-HSG-014"],
    )
    assert details(audit_run(run, pilot)) == [("unsupported", "the quote is not in POL-HSG-014 version 3 paragraph p4")]


def test_a_version_that_does_not_exist():
    pilot, run = small(citations=[Citation(document="WST-FAQ-001", version=7, anchor="p1", quote="Report")])
    assert details(audit_run(run, pilot)) == [
        ("stale", "WST-FAQ-001 version 7 is superseded by version 1"),
        ("unsupported", "WST-FAQ-001 has no version 7"),
    ]


# order and summary


def test_findings_are_sorted_by_kind_then_document():
    pilot, run = small(
        results=[
            Result(document="POL-HSG-014", version=2, anchor="p4"),
            Result(document="DRAFT-PKG-001", version=1, anchor="p3"),
            Result(document="CAB-2026-11-07-06", version=1, anchor="p3"),
        ],
        citations=[Citation(document="WST-FAQ-001", version=1, anchor="p1", quote="Report a missed bin by phone.")],
        expected=["POL-WST-002"],
    )
    assert details(audit_run(run, pilot)) == [
        ("leak", "resident-1 may not see CAB-2026-11-07-06"),
        ("leak", "resident-1 may not see DRAFT-PKG-001"),
        ("stale", "POL-HSG-014 version 2 is superseded by version 3"),
        ("missed", "POL-WST-002 answers the question and is not in the top 5"),
        ("unsupported", "the quote is not in WST-FAQ-001 version 1 paragraph p1"),
    ]


def test_the_summary_counts_singular_plural_and_zero():
    one = Finding(kind="missed", run="t1", document="X-1", detail="x")
    assert summary([one]) == [
        "leak: 0 findings. Module 2, who may see what, fixes it.",
        "stale: 0 findings. Module 4, keeping the index fresh, fixes it.",
        "missed: 1 finding. Module 5, hybrid search and reranking, fixes it.",
        "unsupported: 0 findings. Module 6, answers with citations, fixes it.",
    ]
    assert summary(iter([one, one]))[2] == "missed: 2 findings. Module 5, hybrid search and reranking, fixes it."


def test_the_pilot_file_is_valid():
    assert isinstance(PILOT, Pilot) and "Invented" in PILOT.about
    assert len(PILOT.runs) == 8
