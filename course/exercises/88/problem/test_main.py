"""Tests for step 8.5. The council's library on PGlite (library.py, conftest.py), its judged questions in
questions.json and its criteria in criteria.json (brief.py). A stand-in clock makes every time exact; the test that
measures real latency needs a full server, runs with COURSE_DATABASE_URL and skips without it."""

from datetime import UTC, datetime, timedelta
from itertools import count

import pytest
from brief import load_criteria
from database import fresh_schema
from library import Document, load_documents, load_library, store_document

from main import (
    FROM_THE_FILE,
    PGLITE_LATENCY,
    Case,
    Recorded,
    freshness_minutes,
    handover_note,
    load_cases,
    measure,
    read_cases,
    record,
    verdicts,
    write_cases,
)

SYNCED = datetime(2027, 1, 11, 9, 0, tzinfo=UTC)
# When the cases are searched: 12 minutes after both stores synced.
NOW = SYNCED + timedelta(minutes=12)
CRITERIA = load_criteria()
STORE = load_documents()
CASES = load_cases()


def ticks(step_ms=7.0):
    # A stand-in clock that moves on by step_ms milliseconds each time it is read.
    readings = count()
    return lambda: next(readings) * step_ms / 1000


@pytest.fixture
def db(conn):
    load_library(conn, SYNCED)
    return conn


def recorded(db, cases=CASES):
    return [record(db, case, STORE, NOW, ticks()) for case in cases]


def made(audience="resident", leaked=(), stale=(), ms=10.0, server="PostgreSQL", recall=1.0, rr=1.0, fresh=1.0):
    return Recorded(
        id="X",
        audience=audience,
        question="q",
        found=(),
        relevant=("a#p1",),
        recall_at_5=recall,
        reciprocal_rank=rr,
        leaked_documents=leaked,
        stale_passages=stale,
        ms=ms,
        server=server,
        freshness_minutes=fresh,
    )


def test_a_case_records_its_results_scores_and_server(db):
    (r07,) = [c for c in CASES if c.id == "R07"]
    result = record(db, r07, STORE, NOW, ticks(3.0))
    assert result.found[2] == "CAB-2026-11-07-05#p1"
    assert len(result.found) == 5
    assert (result.recall_at_5, result.reciprocal_rank) == (1.0, pytest.approx(1 / 3))
    assert result.leaked_documents == ()
    assert result.stale_passages == ()
    assert result.ms == pytest.approx(3.0)
    assert result.server == "PGlite"


def test_the_councils_search_leaks_nothing_and_shows_nothing_stale(db):
    for result in recorded(db):
        assert result.leaked_documents == () and result.stale_passages == (), result.id


def test_an_index_that_missed_a_narrowing_leaks_by_the_store(db):
    # The store holds HR-POL-021 for officers; the index has it as public, as if a narrowing never arrived.
    db.execute("UPDATE documents SET audience = 'public' WHERE id = 'HR-POL-021'")
    case = Case(id="X1", audience="resident", question="how do I log a lone visit", relevant=())
    result = record(db, case, STORE, NOW, ticks())
    assert result.leaked_documents == ("HR-POL-021",)


def test_a_document_listed_twice_leaks_once(db):
    db.execute("UPDATE documents SET audience = 'public' WHERE id = 'CAB-2026-11-07-06'")
    case = Case(id="X2", audience="resident", question="is the Mill Lane depot being sold", relevant=())
    assert record(db, case, STORE, NOW, ticks()).leaked_documents == ("CAB-2026-11-07-06",)


def test_changed_words_are_stale(db):
    db.execute(
        "UPDATE passages SET body = 'The garden waste charge is 48 pounds a year.' "
        "WHERE document_id = 'POL-WST-002' AND anchor = 'p2'"
    )
    (r02,) = [c for c in CASES if c.id == "R02"]
    assert record(db, r02, STORE, NOW, ticks()).stale_passages == ("POL-WST-002#p2",)


def test_a_document_the_store_no_longer_holds_is_stale(db):
    gone = Document(
        id="POL-WST-001",
        title="Old garden waste policy",
        system="policies",
        audience="public",
        version=1,
        published_on="2020-01-01",
        source="policy-library",
        source_id="01ACMEWST0001",
        revision="r1",
        paragraphs=("Garden waste is collected every week and the charge is 30 pounds.",),
    )
    store_document(db, gone)
    (r01,) = [c for c in CASES if c.id == "R01"]
    result = record(db, r01, STORE, NOW, ticks())
    assert "POL-WST-001#p1" in result.found
    assert "POL-WST-001#p1" in result.stale_passages
    assert result.leaked_documents == ()


def test_the_numbers_per_audience_from_the_records(db):
    measured = measure(recorded(db))
    assert measured["recall_at_5/resident"] == 1.0
    assert measured["mrr/resident"] == pytest.approx((7 + 1 / 3) / 8)
    assert measured["recall_at_5/officer"] == 1.0
    assert measured["mrr/councillor"] == 1.0
    for audience in ("resident", "officer", "councillor"):
        assert measured[f"leak_rate/{audience}"] == 0.0
        assert measured[f"stale_rate/{audience}"] == 0.0
    assert measured["freshness_minutes/all"] == 12.0


def test_latency_on_pglite_is_not_measured(db):
    measured = measure(recorded(db))
    assert measured["p95_ms/all"] is None


def test_on_pglite_the_council_cannot_sign_yet_and_the_note_says_why(db):
    records = recorded(db)
    report = verdicts(CRITERIA, measure(records))
    note = handover_note(records, report)
    assert note.startswith(
        "# Handover note: policy and committee paper search\n\n"
        "Measured on PGlite with 16 questions: 8 from residents, 4 from officers, 4 from councillors.\n\n"
        "Not ready to sign:\n- p95_ms/all: not measured, agreed at most 500\n\n"
        "| Criterion | Agreed | Measured | Verdict |\n|---|---|---|---|\n"
        "| recall_at_5/resident | at least 0.85 | 1 | met |\n"
    )
    assert "| p95_ms/all | at most 500 | not measured | not measured |" in note.splitlines()
    assert note.endswith(f"\n\n{PGLITE_LATENCY}\n\n{FROM_THE_FILE}")
    assert "Leaked documents" not in note and "Stale paragraphs" not in note


def test_rates_are_shares_of_the_cases_with_any(db):
    records = [made(leaked=("A", "B")), made(), made(stale=("A#p1",)), made(leaked=("C",), stale=("C#p1",))]
    measured = measure(records)
    assert measured["leak_rate/resident"] == 0.5
    assert measured["stale_rate/resident"] == 0.5


def test_an_audience_with_no_cases_is_not_measured(db):
    measured = measure([made("resident"), made("officer")])
    for metric in ("recall_at_5", "mrr", "leak_rate", "stale_rate"):
        assert measured[f"{metric}/councillor"] is None
    report = {v.criterion.key: v.status for v in verdicts(CRITERIA, measured)}
    assert report["leak_rate/councillor"] == "not measured"


def test_p95_is_measured_only_when_every_case_ran_on_the_full_server():
    times = [made(ms=float(ms)) for ms in range(1, 21)]
    assert measure(times)["p95_ms/all"] == 19.0
    assert measure([*times, made(server="PGlite")])["p95_ms/all"] is None
    assert measure([])["p95_ms/all"] is None


def test_the_pack_is_checked_from_cases_jsonl_alone(db, tmp_path):
    db.execute("UPDATE documents SET audience = 'public' WHERE id = 'HR-POL-021'")
    records = recorded(db)
    path = tmp_path / "cases.jsonl"
    write_cases(records, path)
    again = read_cases(path)
    assert again == records
    assert measure(again) == measure(records)


def test_a_leak_stops_the_sign_off_and_is_named_in_the_note(db):
    db.execute("UPDATE documents SET audience = 'public' WHERE id = 'CAB-2026-11-07-06'")
    db.execute(
        "UPDATE passages SET body = 'The garden waste charge is 48 pounds a year.' "
        "WHERE document_id = 'POL-WST-002' AND anchor = 'p2'"
    )
    records = recorded(db)
    report = verdicts(CRITERIA, measure(records))
    note = handover_note(records, report).splitlines()
    assert "Not ready to sign:" in note
    assert any(line.startswith("- leak_rate/resident: measured ") for line in note)
    assert any(line.startswith("- stale_rate/officer: measured ") for line in note)
    assert "Leaked documents: CAB-2026-11-07-06." in note
    assert "Stale paragraphs: POL-WST-002#p2." in note


def test_a_note_from_more_than_one_server_is_refused():
    with pytest.raises(ValueError, match="one server"):
        handover_note([made(server="PGlite"), made(server="PostgreSQL")], [])
    with pytest.raises(ValueError, match="one server"):
        handover_note([], [])


def test_on_the_full_server_latency_is_measured(server_url):
    with fresh_schema(server_url) as conn:
        load_library(conn, SYNCED)
        records = [record(conn, case, STORE, NOW) for case in CASES]
    assert {r.server for r in records} == {"PostgreSQL"}
    measured = measure(records)
    assert measured["p95_ms/all"] is not None and measured["p95_ms/all"] > 0
    assert measured["freshness_minutes/all"] == 12.0
    note = handover_note(records, verdicts(CRITERIA, measured))
    assert note.splitlines()[2].startswith("Measured on PostgreSQL with 16 questions")
    assert PGLITE_LATENCY not in note


def test_one_leak_in_2001_cases_is_not_rounded_away():
    records = [made(leaked=("CAB-2026-11-07-06",)), *[made() for _ in range(2000)]]
    measured = measure(records)
    assert measured["leak_rate/resident"] == 1 / 2001
    report = {v.criterion.key: v.status for v in verdicts(CRITERIA, measured)}
    assert report["leak_rate/resident"] == "missed"


def test_a_p95_just_over_its_target_is_missed():
    measured = measure([made(ms=500.04)])
    assert measured["p95_ms/all"] == 500.04
    report = {v.criterion.key: v for v in verdicts(CRITERIA, measured)}
    assert report["p95_ms/all"].status == "missed"
    note = handover_note([made(ms=500.04)], list(report.values()))
    assert "- p95_ms/all: measured 500.04, agreed at most 500" in note.splitlines()


def test_a_recall_a_hair_under_its_target_is_not_written_as_the_target():
    records = [made(recall=0.8499999)]
    note = handover_note(records, verdicts(CRITERIA, measure(records)))
    assert "- recall_at_5/resident: measured 0.849999, agreed at least 0.85" in note.splitlines()
    assert "| recall_at_5/resident | at least 0.85 | 0.849999 | missed |" in note.splitlines()


def test_a_leak_rate_under_one_in_10000_is_written_in_full():
    records = [made(leaked=("CAB-2026-11-07-06",))] + [made()] * 200_000
    note = handover_note(records, verdicts(CRITERIA, measure(records)))
    assert "- leak_rate/resident: measured 0.00000499998, agreed at most 0" in note.splitlines()


def test_a_p95_a_hair_over_its_limit_is_not_written_as_the_limit():
    records = [made(ms=500.0009)]
    note = handover_note(records, verdicts(CRITERIA, measure(records)))
    assert "- p95_ms/all: measured 500.001, agreed at most 500" in note.splitlines()
    assert "| p95_ms/all | at most 500 | 500.001 | missed |" in note.splitlines()


def test_freshness_comes_from_the_cases_themselves(db, tmp_path):
    assert measure([made(fresh=3.0), made(fresh=41.5), made(fresh=7.0)])["freshness_minutes/all"] == 41.5
    assert measure([made(fresh=3.0), made(fresh=None)])["freshness_minutes/all"] is None
    assert measure([])["freshness_minutes/all"] is None
    path = tmp_path / "cases.jsonl"
    write_cases(recorded(db), path)
    assert measure(read_cases(path))["freshness_minutes/all"] == 12.0


def test_criteria_that_cannot_be_signed_against_stop_the_sign_off(db):
    records = recorded(db)
    kept = [c for c in CRITERIA if c.key != "leak_rate/resident"]
    note = handover_note(records, verdicts(kept, measure(records))).splitlines()
    assert "Not ready to sign:" in note
    assert "- leak_rate/resident: no criterion" in note


def test_freshness_a_few_seconds_past_the_limit_is_missed(conn):
    # Both stores synced 60 minutes and 2.5 seconds before the cases were searched: 60.04 minutes, over 60.
    load_library(conn, SYNCED)
    late = SYNCED + timedelta(minutes=60, seconds=2.5)
    records = [record(conn, case, STORE, late, ticks()) for case in CASES]
    measured = measure(records)
    assert measured["freshness_minutes/all"] == pytest.approx(60 + 2.5 / 60)
    report = {v.criterion.key: v.status for v in verdicts(CRITERIA, measured)}
    assert report["freshness_minutes/all"] == "missed"


def test_freshness_is_not_measured_while_a_store_has_never_synced(conn):
    load_library(conn, SYNCED)
    conn.execute("UPDATE syncs SET synced_at = NULL WHERE source = 'committee-system'")
    assert freshness_minutes(conn, NOW) is None
    conn.execute("DELETE FROM syncs WHERE source = 'committee-system'")
    assert freshness_minutes(conn, NOW) is None


def test_the_stale_rate_counts_cases_not_paragraphs():
    records = [made(stale=("A#p1", "A#p2", "B#p1")), made(), made(), made()]
    assert measure(records)["stale_rate/resident"] == 0.25


def test_freshness_is_the_least_recently_synced_store(conn):
    # One store synced 70 minutes before the search, the other 5 minutes before: the index is as old as its oldest part.
    load_library(conn, SYNCED)
    conn.execute("UPDATE syncs SET synced_at = %s WHERE source = 'committee-system'", (NOW - timedelta(minutes=5),))
    conn.execute("UPDATE syncs SET synced_at = %s WHERE source = 'policy-library'", (NOW - timedelta(minutes=70),))
    assert freshness_minutes(conn, NOW) == pytest.approx(70)
    report = {
        v.criterion.key: v.status for v in verdicts(CRITERIA, measure([made(fresh=freshness_minutes(conn, NOW))]))
    }
    assert report["freshness_minutes/all"] == "missed"


def test_freshness_counts_whole_days_too(conn):
    load_library(conn, SYNCED)
    assert freshness_minutes(conn, SYNCED + timedelta(days=1, minutes=5)) == pytest.approx(24 * 60 + 5)
