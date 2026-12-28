"""Tests for step 5.3. The council's index in PGlite (search_store.py, conftest.py), with the stand-in model, and the
stand-in reranker's scores played from scores.json; no network, no key, no model download."""

import json
from pathlib import Path

import pytest
from search_store import COUNCIL, RERANKER, rerank_score

from main import DEPTH, Candidate, create_index, fused_candidates, recorded_scorer, rerank, search_and_rerank

RESIDENT: list[str] = []
POLICY = ["officers", "team:policy"]
HERE = Path(__file__).resolve().parent


@pytest.fixture
def db(conn):
    create_index(conn)
    return conn


def ids(hits):
    return [f"{h.document}#{h.anchor}" for h in hits]


def candidates(*names):
    return [Candidate(document=name, anchor="p1", text=f"text of {name}") for name in names]


class Spy:
    """A scorer that gives the scores it is told, by text, and records what it was asked."""

    def __init__(self, scores):
        self.scores = scores
        self.calls = []

    def __call__(self, question, paragraphs):
        self.calls.append((question, list(paragraphs)))
        return [self.scores.get(p, 0.0) for p in paragraphs]


# rerank: the first `depth` candidates in the reranker's order, the rest as they were.


def test_the_reranker_puts_the_candidates_in_its_order():
    spy = Spy({"text of A": 0.1, "text of B": 0.9, "text of C": 0.5})
    reranked = rerank("q", candidates("A", "B", "C"), spy)
    assert [r.document for r in reranked] == ["B", "C", "A"]
    assert [r.fused_rank for r in reranked] == [2, 3, 1]
    assert [r.score for r in reranked] == [0.9, 0.5, 0.1]


def test_equal_scores_keep_the_fused_order():
    spy = Spy({"text of A": 1.0, "text of B": 2.0, "text of C": 1.0, "text of D": 1.0})
    assert [r.document for r in rerank("q", candidates("A", "B", "C", "D"), spy)] == ["B", "A", "C", "D"]


def test_the_scorer_is_called_once_with_the_first_depth_texts_in_fused_order():
    spy = Spy({})
    rerank("bins", candidates("A", "B", "C", "D"), spy, depth=2)
    assert spy.calls == [("bins", ["text of A", "text of B"])]


def test_candidates_after_depth_follow_in_fused_order_with_no_score():
    spy = Spy({"text of B": 1.0, "text of D": 9.0})
    reranked = rerank("q", candidates("A", "B", "C", "D"), spy, depth=2)
    assert [(r.document, r.fused_rank, r.score) for r in reranked] == [
        ("B", 2, 1.0),
        ("A", 1, 0.0),
        ("C", 3, None),
        ("D", 4, None),
    ]


def test_a_depth_beyond_the_candidates_reranks_them_all():
    spy = Spy({"text of B": 1.0})
    assert [r.document for r in rerank("q", candidates("A", "B"), spy, depth=50)] == ["B", "A"]


def test_with_no_candidates_the_scorer_is_not_called():
    spy = Spy({})
    assert rerank("q", [], spy) == []
    assert spy.calls == []


def test_a_scorer_that_returns_too_few_scores_is_refused():
    with pytest.raises(ValueError, match="the reranker returned 2 scores for 3 paragraphs"):
        rerank("q", candidates("A", "B", "C"), lambda q, ps: [1.0, 2.0])


def test_a_scorer_that_returns_too_many_scores_is_refused():
    with pytest.raises(ValueError, match="the reranker returned 4 scores for 3 paragraphs"):
        rerank("q", candidates("A", "B", "C"), lambda q, ps: [1.0, 2.0, 3.0, 4.0])


def test_the_default_depth_is_ten():
    assert DEPTH == 10
    spy = Spy({})
    rerank("q", candidates(*"ABCDEFGHIJKL"), spy)
    assert len(spy.calls[0][1]) == 10


# recorded_scorer: scores played from the recording, never made up.


def test_recorded_scores_are_played():
    scorer = recorded_scorer()
    paragraph = "A residents permit costs 40 pounds a year and covers one car."
    assert scorer("what does a residents parking permit cost", [paragraph]) == [2.5]


def test_a_question_that_was_not_recorded_raises():
    scorer = recorded_scorer()
    with pytest.raises(
        KeyError, match="no recorded score for 'where is my bin' and 'A damaged bin is replaced free of"
    ):
        scorer("where is my bin", ["A damaged bin is replaced free of charge."])


def test_a_recording_in_another_file_is_read(tmp_path):
    path = tmp_path / "scores.json"
    rows = [{"question": "q", "paragraph": "p", "score": 3.25}]
    path.write_text(json.dumps({"_about": "Invented.", "model": "x", "scores": rows}), encoding="utf-8")
    assert recorded_scorer(path)("q", ["p"]) == [3.25]


def test_the_recording_is_the_stand_ins_own_scores():
    # The recording names its model, and every score in it is what the stand-in gives: nothing is made up.
    data = json.loads((HERE / "scores.json").read_text(encoding="utf-8"))
    assert data["model"] == RERANKER
    paragraphs = {text for *_, texts in COUNCIL for text in texts}
    assert {row["paragraph"] for row in data["scores"]} == paragraphs
    for row in data["scores"]:
        assert row["score"] == rerank_score(row["question"], row["paragraph"])


# search_and_rerank: the fused candidates the person may see, in the reranker's order.


def test_the_reranker_puts_the_missed_collection_procedure_first(db):
    question = "my wheelie bin was not emptied"
    assert ids(fused_candidates(db, RESIDENT, question, 1)) == ["POL-WST-004#p1"]
    reranked = search_and_rerank(db, RESIDENT, question, recorded_scorer(), 3)
    assert ids(reranked) == ["POL-WST-003#p1", "POL-WST-004#p1", "POL-WST-004#p2"]
    assert reranked[0].fused_rank == 3


def test_a_paragraph_from_below_k_can_be_brought_up(db):
    reranked = search_and_rerank(db, RESIDENT, "garden waste collected", recorded_scorer(), 5)
    assert "POL-WST-004#p1" not in ids(fused_candidates(db, RESIDENT, "garden waste collected", 5))
    assert [r.fused_rank for r in reranked if r.document == "POL-WST-004" and r.anchor == "p1"] == [7]


def test_a_reference_number_keeps_its_place(db):
    # The stand-in reads no words with digits, so every score is equal and the fused order stands.
    reranked = search_and_rerank(db, RESIDENT, "POL-WST-002", recorded_scorer(), 3)
    assert ids(reranked) == ["POL-WST-002#p1"]


def test_the_reranker_never_reads_what_the_person_may_not_see(db):
    draft = "From April the council may charge for emptying a second bin."
    spy = Spy({})
    hits = search_and_rerank(db, RESIDENT, "charge for emptying a second bin", spy, 5)
    assert "DRAFT-WST-005#p1" not in ids(hits)
    assert all(draft not in texts for _, texts in spy.calls)


def test_the_policy_team_finds_the_draft_first(db):
    hits = search_and_rerank(db, POLICY, "charge for emptying a second bin", recorded_scorer(), 3)
    assert ids(hits)[0] == "DRAFT-WST-005#p1"


def test_k_limits_the_results(db):
    assert len(search_and_rerank(db, RESIDENT, "garden waste collected", recorded_scorer(), 2)) == 2


def test_depth_limits_what_the_reranker_reads(db):
    spy = Spy({})
    search_and_rerank(db, RESIDENT, "garden waste collected", spy, 5, depth=3)
    assert len(spy.calls[0][1]) == 3


def test_a_real_models_scores_never_overwrite_the_stand_ins(tmp_path, monkeypatch, capsys):
    # --model needs --out, with a file other than scores.json; it stops before loading any model.
    import record_scores

    monkeypatch.chdir(tmp_path)
    # A disk that ignores letter case would take SCORES.JSON as scores.json, so the name is compared lower-cased.
    for out in ([], ["--out", "scores.json"], ["--out", "SCORES.JSON"]):
        argv = ["--model", "some/cross-encoder", *out]
        with pytest.raises(SystemExit) as stopped:
            record_scores.main(argv)
        assert stopped.value.code == 2
        assert "--model needs --out with a file of its own" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []
