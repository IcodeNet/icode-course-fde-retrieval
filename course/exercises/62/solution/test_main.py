"""Tests for step 6.2. The passages and the recorded replies of answers.py and replies.json; no network, no key, no
model."""

from datetime import date

import pytest
from answers import PASSAGES, Answer, Citation, RecordedModel, Sentence, passages_for

from main import HELD_BACK, NOT_FOUND, Response, quote_problems, respond, source_line, superseded_citations

RESIDENT: list[str] = []


@pytest.fixture
def model():
    return RecordedModel()


def said(found, *sentences, missing=()):
    return Answer(
        found=found,
        missing=tuple(missing),
        sentences=tuple(
            Sentence(text=t, citations=tuple(Citation(passage=p, quote=q) for p, q in c)) for t, c in sentences
        ),
    )


class Says:
    """A model that replies with one given answer."""

    def __init__(self, answer):
        self.answer = answer
        self.calls = 0

    def reply(self, question, passages):
        self.calls += 1
        return self.answer.model_dump_json()


GARDEN = passages_for(RESIDENT, "POL-WST-002")
EVERY_VERSION = passages_for(RESIDENT, "POL-WST-002", superseded=True)
CURRENT_CHARGE = ("POL-WST-002/v2#p2", "The garden waste charge is 52 pounds a year.")


# source_line: the version and date of every source.


def test_a_source_names_its_title_version_date_and_paragraph():
    current = next(p for p in PASSAGES if p.cited == "POL-WST-002/v2#p2")
    assert source_line(current) == (
        "Garden waste collection policy (POL-WST-002), version 2, published 1 December 2026, paragraph p2"
    )


def test_the_day_has_no_leading_zero():
    procedure = next(p for p in PASSAGES if p.document == "POL-WST-003")
    assert procedure.published_on == date(2026, 4, 1)
    assert "published 1 April 2026," in source_line(procedure)


# superseded_citations: quotes from a replaced version.


def test_a_quote_from_a_replaced_version_is_found():
    answer = said("all", ("48 pounds.", [("POL-WST-002/v1#p2", "48 pounds a year")]))
    assert superseded_citations(answer, EVERY_VERSION) == ["POL-WST-002/v1#p2"]


def test_quotes_from_current_versions_are_not():
    answer = said("all", ("52 pounds.", [CURRENT_CHARGE]))
    assert superseded_citations(answer, EVERY_VERSION) == []


def test_a_paragraph_not_given_is_left_to_the_quote_check():
    answer = said("all", ("48 pounds.", [("POL-WST-002/v1#p2", "48 pounds a year")]))
    assert superseded_citations(answer, GARDEN) == []


def test_each_replaced_source_is_named_once():
    answer = said(
        "all",
        ("A.", [("POL-WST-002/v1#p2", "48 pounds")]),
        ("B.", [("POL-WST-002/v1#p2", "a year")]),
    )
    assert superseded_citations(answer, EVERY_VERSION) == ["POL-WST-002/v1#p2"]


# respond: what cannot be found is said plainly.


def test_with_no_passages_the_answer_is_not_found_and_the_model_is_not_asked():
    says = Says(said("all", ("A.", [CURRENT_CHARGE])))
    assert respond("can I keep chickens", [], says) == Response(shown=True, text=NOT_FOUND, sources=(), problems=())
    assert says.calls == 0


def test_a_reply_that_finds_nothing_says_so(model):
    response = respond("can I keep chickens in my garden", GARDEN, model)
    assert response == Response(shown=True, text=NOT_FOUND, sources=(), problems=())


def test_a_reply_that_finds_nothing_yet_answers_is_held_back(model):
    response = respond("what does garden waste cost this year", GARDEN, model)
    assert response.problems == ("the reply says nothing was found, yet it answers",)
    assert response.text == HELD_BACK


def test_a_partial_answer_says_what_it_could_not_find(model):
    response = respond("what does garden waste cost and can I have a second bin", GARDEN, model)
    assert response.shown is True
    assert response.text == (
        "Garden waste costs 52 pounds a year. I could not find: whether a household can have a second garden waste bin."
    )
    assert response.sources == (
        "Garden waste collection policy (POL-WST-002), version 2, published 1 December 2026, paragraph p2",
    )


def test_several_missing_items_are_joined_with_semicolons():
    says = Says(said("partly", ("52 pounds.", [CURRENT_CHARGE]), missing=["bin sizes", "bank holidays"]))
    assert respond("q", GARDEN, says).text == "52 pounds. I could not find: bin sizes; bank holidays."


def test_a_partial_answer_that_names_nothing_missing_is_held_back():
    response = respond("q", GARDEN, Says(said("partly", ("52 pounds.", [CURRENT_CHARGE]))))
    assert response.problems == ("the reply answers in part, but says nothing of what is missing",)


def test_a_full_answer_has_no_missing_line():
    says = Says(said("all", ("52 pounds.", [CURRENT_CHARGE]), missing=["ignored"]))
    assert respond("q", GARDEN, says).text == "52 pounds."


# respond: a replaced version is never quoted to anyone.


def test_an_answer_from_a_replaced_version_is_held_back(model):
    response = respond("what was the garden waste charge", EVERY_VERSION, model)
    assert response == Response(
        shown=False,
        text=HELD_BACK,
        sources=(),
        problems=("POL-WST-002/v1#p2 is from a version that has been replaced",),
    )


def test_quote_problems_come_before_the_version_check():
    answer = said("all", ("48 pounds.", [("POL-WST-002/v1#p2", "49 pounds")]))
    response = respond("q", EVERY_VERSION, Says(answer))
    assert response.problems == ("sentence 1 quotes words that are not in POL-WST-002/v1#p2",)


def test_a_committee_decision_is_named_with_its_date(model):
    passages = passages_for(RESIDENT, "POL-WST-002", "CAB-2026-11-07-05")
    response = respond("is the garden waste charge going up in 2027", passages, model)
    assert response.shown is True
    assert response.sources == (
        "Garden waste charges for 2027 (CAB-2026-11-07-05), version 1, published 7 November 2026, paragraph p1",
    )


def test_a_reply_that_is_not_an_answer_is_held_back(model):
    response = respond("tell me about the depot", GARDEN, model)
    assert response.problems == ("the reply is not an answer in the agreed shape",)


# The review's cases: empty answers, later sentences, a lagging source.


@pytest.mark.parametrize("found", ["all", "partly"])
def test_an_answer_with_no_sentences_is_held_back(found):
    response = respond("q", GARDEN, Says(said(found, missing=["x"])))
    assert response == Response(shown=False, text=HELD_BACK, sources=(), problems=("the reply gives no answer",))


def test_a_replaced_version_quoted_in_a_later_sentence_is_held_back():
    answer = said(
        "all",
        ("It costs 52 pounds.", [CURRENT_CHARGE]),
        ("It used to cost 48.", [("POL-WST-002/v1#p2", "48 pounds a year")]),
    )
    response = respond("q", EVERY_VERSION, Says(answer))
    assert response.problems == ("POL-WST-002/v1#p2 is from a version that has been replaced",)


def test_a_replaced_version_is_held_back_even_when_it_arrives_alone():
    # A cache or a lagging connector sends only version 1: nothing newer is there to compare with.
    only_old = [p for p in EVERY_VERSION if p.cited == "POL-WST-002/v1#p2"]
    answer = said("all", ("48 pounds.", [("POL-WST-002/v1#p2", "48 pounds a year")]))
    assert respond("q", only_old, Says(answer)).problems == (
        "POL-WST-002/v1#p2 is from a version that has been replaced",
    )


def test_blank_missing_items_count_as_nothing_missing():
    says = Says(said("partly", ("52 pounds.", [CURRENT_CHARGE]), missing=["", "  "]))
    assert respond("q", GARDEN, says).problems == ("the reply answers in part, but says nothing of what is missing",)
    says = Says(said("partly", ("52 pounds.", [CURRENT_CHARGE]), missing=["", "bin sizes"]))
    assert respond("q", GARDEN, says).text == "52 pounds. I could not find: bin sizes."


def test_a_reply_that_finds_nothing_is_judged_before_its_quotes():
    answer = said("none", ("50 pounds.", [("POL-WST-002/v2#p2", "50 pounds a year")]))
    assert respond("q", GARDEN, Says(answer)).problems == ("the reply says nothing was found, yet it answers",)


def test_a_source_cited_twice_is_named_once():
    answer = said("all", ("52 pounds.", [CURRENT_CHARGE]), ("A year.", [("POL-WST-002/v2#p2", "a year")]))
    assert len(respond("q", GARDEN, Says(answer)).sources) == 1


def test_step_6_1s_checks_hold_back_a_sentence_that_says_nothing():
    blank = Answer(
        found="all",
        sentences=(Sentence(text=" ", citations=(Citation(passage="POL-WST-003/v1#p1", quote="two working days"),)),),
    )
    assert quote_problems(blank, passages_for([], "POL-WST-003")) == ["sentence 1 says nothing"]
