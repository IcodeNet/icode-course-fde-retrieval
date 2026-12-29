"""Tests for step 8.4. The council's library on PGlite (library.py, conftest.py) and the model played from
council_replies.json by answers.py's RecordedModel: no provider, no key, no cost."""

from datetime import UTC, date, datetime

import pytest
from answers import Answer, Citation, RecordedModel, Sentence
from library import AUDIENCES, load_library, search

from main import HERE, NOT_FOUND, NOT_IN_SHAPE, WITHHELD, answer_problems, respond, retrieve

RESIDENT, OFFICER, COUNCILLOR = AUDIENCES["resident"], AUDIENCES["officer"], AUDIENCES["councillor"]


@pytest.fixture
def db(conn):
    load_library(conn, datetime(2027, 1, 11, 9, 0, tzinfo=UTC))
    return conn


@pytest.fixture
def model():
    return RecordedModel(HERE / "council_replies.json")


def answer(found="all", *sentences, missing=()):
    return Answer(found=found, missing=missing, sentences=sentences)


def sentence(*citations, text="A sentence."):
    return Sentence(text=text, citations=tuple(Citation(passage=p, quote=q) for p, q in citations))


def test_retrieve_runs_as_the_person(db):
    found = retrieve(db, RESIDENT, "is the Mill Lane depot being sold", 10)
    assert found
    assert "CAB-2026-11-07-06" not in {p.document for p in found}
    assert db.execute("SELECT current_user").fetchone()[0] != "council_search"
    assert retrieve(db, COUNCILLOR, "is the Mill Lane depot being sold", 1)[0].cited == "CAB-2026-11-07-06/v1#p1"


def test_retrieve_is_held_by_row_level_security_too(db, monkeypatch):
    import main

    def forgets_the_filter(conn, groups, query, k):
        return search(conn, ["committee:cabinet", "officers", "team:policy"], query, k)

    monkeypatch.setattr(main, "search", forgets_the_filter)
    found = {p.document for p in retrieve(db, RESIDENT, "is the Mill Lane depot being sold", 10)}
    assert found.isdisjoint({"CAB-2026-11-07-06", "DRAFT-WST-005", "HR-POL-021"})


def test_an_answer_with_every_quote_in_its_paragraph_is_answered_with_its_sources(db, model):
    response = respond(db, RESIDENT, "how often is garden waste collected", model)
    assert response.status == "answered"
    assert response.text == "Garden waste is collected every two weeks, from March to November."
    assert [s.model_dump() for s in response.sources] == [
        {
            "cited": "POL-WST-002/v2#p1",
            "title": "Garden waste collection policy",
            "version": 2,
            "published_on": date(2026, 12, 1),
            "link": "https://www.acme-vale.example/policies/POL-WST-002#p1",
        }
    ]
    assert response.problems == ()


def test_a_quote_that_differs_only_in_spaces_and_line_breaks_is_in_its_paragraph(db, model):
    assert respond(db, RESIDENT, "what does garden waste cost", model).status == "answered"


def test_a_quote_with_a_wrong_number_is_withheld(db, model):
    response = respond(db, RESIDENT, "how much is the garden waste charge", model)
    assert response.status == "withheld"
    assert response.text == WITHHELD
    assert response.problems == ("sentence 1: the quote is not in POL-WST-002/v2#p2",)
    assert response.sources == ()


def test_a_citation_to_a_paper_the_resident_was_not_given_is_withheld_without_its_name(db, model):
    response = respond(db, RESIDENT, "is the Mill Lane depot being sold", model)
    assert response.status == "withheld"
    assert response.problems == ("sentence 1: cites a paragraph that was not given",)
    assert "CAB-2026-11-07-06" not in response.model_dump_json()
    assert "depot" not in response.model_dump_json()


def test_the_same_answer_for_a_cabinet_member_is_answered_with_a_staff_link(db, model):
    response = respond(db, COUNCILLOR, "is the Mill Lane depot being sold", model)
    assert response.status == "answered"
    assert [s.link for s in response.sources] == [
        "https://intranet.acme-vale.example/committee/CAB-2026-11-07-06/v1#p1"
    ]


def test_a_sources_list_names_each_paragraph_once_in_the_order_cited(db, model):
    response = respond(db, RESIDENT, "is the garden waste charge going up in 2027", model)
    assert response.status == "answered"
    assert [s.cited for s in response.sources] == ["CAB-2026-11-07-05/v1#p1", "POL-WST-002/v2#p2"]
    assert response.sources[0].link == "https://democracy.acme-vale.example/papers/CAB-2026-11-07-05#p1"


def test_an_officer_gets_the_officers_procedure(db, model):
    response = respond(db, OFFICER, "how do I log a lone visit", model)
    assert response.status == "answered"
    assert response.sources[0].link == "https://intranet.acme-vale.example/policies/HR-POL-021/v3#p1"


def test_a_partial_answer_says_what_it_does_not_answer(db, model):
    response = respond(db, RESIDENT, "how do I join the housing register and what does it cost", model)
    assert response.status == "partly found"
    assert response.missing == ("the cost of joining",)
    assert [s.cited for s in response.sources] == ["POL-HSG-014/v1#p1"]


def test_nothing_found_says_so(db, model):
    response = respond(db, RESIDENT, "can I keep chickens in my garden", model)
    assert response.status == "not found"
    assert response.text == NOT_FOUND
    assert response.missing == ("keeping chickens",)


class Writes:
    """A stand-in model that gives the same reply to every question and records each question it is asked."""

    def __init__(self, reply):
        self.reply_text = reply
        self.calls = []

    def reply(self, question, passages):
        self.calls.append(question)
        return self.reply_text


def test_with_no_passages_the_model_is_not_called(db):
    model = Writes(answer("none", missing=("anything",)).model_dump_json())
    response = respond(db, RESIDENT, "2028", model)
    assert response.status == "not found"
    assert model.calls == []


def test_a_paragraph_cited_twice_is_one_source(db):
    twice = answer(
        "all",
        sentence(("POL-WST-002/v2#p2", "52 pounds a year"), text="It costs 52 pounds a year."),
        sentence(("POL-WST-002/v2#p2", "The garden waste charge"), text="That is the garden waste charge."),
    )
    response = respond(db, RESIDENT, "garden waste charge", Writes(twice.model_dump_json()))
    assert response.status == "answered"
    assert response.text == "It costs 52 pounds a year. That is the garden waste charge."
    assert [s.cited for s in response.sources] == ["POL-WST-002/v2#p2"]


def test_the_model_is_given_only_what_the_person_may_see(db, model):
    respond(db, RESIDENT, "is the Mill Lane depot being sold", model)
    ((_, given),) = model.calls
    assert given and not any(name.startswith("CAB-2026-11-07-06") for name in given)


def test_a_sentence_without_a_citation_is_withheld(db, model):
    response = respond(db, RESIDENT, "when is my bin emptied", model)
    assert response.status == "withheld"
    assert response.problems == ("sentence 1: no citation",)


def test_a_reply_that_is_not_json_is_withheld(db, model):
    response = respond(db, RESIDENT, "tell me about the depot", model)
    assert (response.status, response.problems) == ("withheld", (NOT_IN_SHAPE,))


def test_found_none_with_sentences_is_withheld(db):
    model = RecordedModel(HERE / "council_replies.json")
    response = respond(db, ["team:policy"], "what is the charge for a second bin", model)
    assert response.status == "withheld"
    assert response.problems == ("found is none, but the answer has sentences",)


def test_answer_problems_lists_every_problem_in_order(db):
    passages = retrieve(db, RESIDENT, "garden waste charge", 5)
    names = [p.cited for p in passages]
    assert "POL-WST-002/v2#p2" in names
    bad = answer(
        "all",
        sentence(("POL-WST-002/v2#p2", "52 pounds a year")),
        sentence(),
        sentence(("HR-POL-021/v3#p1", "lone working diary"), ("POL-WST-002/v2#p2", "  ")),
    )
    assert answer_problems(bad, passages) == [
        "sentence 2: no citation",
        "sentence 3: cites a paragraph that was not given",
        "sentence 3: the quote is not in POL-WST-002/v2#p2",
    ]
    assert answer_problems(answer("partly", missing=("x",)), passages) == [
        "found is partly, but the answer has no sentences"
    ]
    assert answer_problems(answer("none", missing=("x",)), passages) == []


@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_a_sentence_with_no_text_is_withheld(db, text):
    blank = answer("all", sentence(("POL-WST-002/v2#p1", "collected every two weeks"), text=text))
    response = respond(db, RESIDENT, "how often is garden waste collected", Writes(blank.model_dump_json()))
    assert response.status == "withheld"
    assert response.problems == ("sentence 1: no text",)
