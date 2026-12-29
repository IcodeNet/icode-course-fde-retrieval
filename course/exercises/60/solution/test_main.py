"""Tests for step 6.1. The passages and the recorded replies of answers.py and replies.json; no network, no key, no
model."""

import json

import pytest
from answers import Answer, Citation, RecordedModel, Sentence, passages_for

from main import HELD_BACK, Checked, answer_question, normalise, parse_reply, quote_problems

RESIDENT: list[str] = []
OFFICER = ["officers"]


@pytest.fixture
def model():
    return RecordedModel()


def said(*sentences):
    return Answer(found="all", sentences=tuple(Sentence(text=t, citations=tuple(c)) for t, c in sentences))


def cite(passage, quote):
    return Citation(passage=passage, quote=quote)


GARDEN = passages_for(RESIDENT, "POL-WST-002")


# parse_reply: the reply in the agreed shape, or nothing.


def test_a_reply_in_the_agreed_shape_is_read(model):
    answer = parse_reply(model.replies["how often is garden waste collected"])
    assert answer is not None
    assert answer.sentences[0].citations[0].passage == "POL-WST-002/v2#p1"


@pytest.mark.parametrize(
    "raw",
    [
        "Sure! The Mill Lane depot is being sold, as far as I know.",
        json.dumps({"sentences": []}),
        json.dumps({"found": "all", "sentences": [{"text": "x", "citations": [{"passage": "A"}]}]}),
        json.dumps({"found": "maybe", "sentences": []}),
        'Sure! {"found": "all", "sentences": []}',
        "",
    ],
)
def test_a_reply_in_another_shape_is_not_read(raw):
    assert parse_reply(raw) is None


# quote_problems: every quote is the passage's own words.


def test_an_exact_quote_passes():
    answer = said(("Every two weeks.", [cite("POL-WST-002/v2#p1", "collected every two weeks")]))
    assert quote_problems(answer, GARDEN) == []


def test_a_quote_must_be_from_the_paragraph_it_cites():
    # Paragraph p1's own words, cited as p2: true words, wrong paragraph.
    answer = said(("Every two weeks.", [cite("POL-WST-002/v2#p2", "collected every two weeks")]))
    assert quote_problems(answer, GARDEN) == ["sentence 1 quotes words that are not in POL-WST-002/v2#p2"]


def test_a_quote_may_not_run_across_two_paragraphs():
    answer = said(("Until November; it costs.", [cite("POL-WST-002/v2#p1", "to November. The garden waste charge")]))
    assert quote_problems(answer, GARDEN) == ["sentence 1 quotes words that are not in POL-WST-002/v2#p1"]


def test_a_quote_may_not_cut_a_number_or_a_word_in_half():
    cut_number = said(("The charge is 5 pounds.", [cite("POL-WST-002/v2#p2", "charge is 5")]))
    cut_word = said(("Waste is collected.", [cite("POL-WST-002/v2#p1", "waste is collect")]))
    assert quote_problems(cut_number, GARDEN) == ["sentence 1 quotes words that are not in POL-WST-002/v2#p2"]
    assert quote_problems(cut_word, GARDEN) == ["sentence 1 quotes words that are not in POL-WST-002/v2#p1"]


def test_a_quote_of_one_word_proves_nothing():
    answer = said(("A year.", [cite("POL-WST-002/v2#p2", "a")]))
    assert quote_problems(answer, GARDEN) == ["sentence 1 quotes words that are not in POL-WST-002/v2#p2"]


def test_the_check_proves_the_quote_is_real_not_that_the_sentence_agrees():
    # The limit the lesson names: a true quote under a false sentence passes. Module 7 and course 5 measure that.
    answer = said(
        ("The charge is 50 pounds a year.", [cite("POL-WST-002/v2#p2", "The garden waste charge is 52 pounds a year.")])
    )
    assert quote_problems(answer, GARDEN) == []


def test_spaces_and_line_breaks_in_a_quote_do_not_matter():
    answer = said(("52 pounds.", [cite("POL-WST-002/v2#p2", "The garden waste  charge is 52 pounds\na year.")]))
    assert quote_problems(answer, GARDEN) == []


def test_a_quote_that_is_not_the_passages_words_is_a_problem():
    answer = said(("50 pounds.", [cite("POL-WST-002/v2#p2", "The garden waste charge is 50 pounds a year.")]))
    assert quote_problems(answer, GARDEN) == ["sentence 1 quotes words that are not in POL-WST-002/v2#p2"]


def test_letter_case_counts_in_a_quote():
    answer = said(("52 pounds.", [cite("POL-WST-002/v2#p2", "the GARDEN waste charge")]))
    assert quote_problems(answer, GARDEN) == ["sentence 1 quotes words that are not in POL-WST-002/v2#p2"]


def test_an_empty_quote_is_a_problem():
    answer = said(("52 pounds.", [cite("POL-WST-002/v2#p2", "  \n ")]))
    assert quote_problems(answer, GARDEN) == ["sentence 1 quotes words that are not in POL-WST-002/v2#p2"]


def test_a_sentence_with_no_citation_is_a_problem():
    answer = said(("Bins are emptied every week.", []))
    assert quote_problems(answer, GARDEN) == ["sentence 1 cites nothing"]


def test_a_paragraph_the_model_was_not_given_is_a_problem():
    # An officers' procedure, which a resident's search never returned: citing it is a leak or an invention.
    answer = said(("Crews log it.", [cite("HR-POL-021/v3#p1", "log it in the lone working diary")]))
    assert quote_problems(answer, GARDEN) == ["sentence 1 cites HR-POL-021/v3#p1, which it was not given"]


def test_the_version_is_part_of_the_citation():
    # Version 1 of the same paragraph was not given: its words cannot be quoted under version 2's name either.
    answer = said(("48 pounds.", [cite("POL-WST-002/v2#p2", "48 pounds a year")]))
    assert quote_problems(answer, GARDEN) == ["sentence 1 quotes words that are not in POL-WST-002/v2#p2"]


def test_every_problem_is_listed_in_order():
    answer = said(
        ("One.", []),
        ("Two.", [cite("POL-WST-002/v2#p1", "every two weeks"), cite("HR-POL-021/v3#p1", "diary")]),
        ("Three.", [cite("POL-WST-002/v2#p2", "free of charge")]),
    )
    assert quote_problems(answer, GARDEN) == [
        "sentence 1 cites nothing",
        "sentence 2 cites HR-POL-021/v3#p1, which it was not given",
        "sentence 3 quotes words that are not in POL-WST-002/v2#p2",
    ]


def test_normalise_makes_every_run_of_space_one_space():
    assert normalise("  a\tb \n\n c ") == "a b c"


# answer_question: nothing unchecked is shown.


def test_a_checked_answer_is_shown_with_its_sources(model):
    checked = answer_question("how often is garden waste collected", GARDEN, model)
    assert checked == Checked(
        shown=True,
        text="Garden waste is collected every two weeks, from March to November.",
        sources=("POL-WST-002/v2#p1",),
        problems=(),
    )


def test_the_model_is_asked_once_with_the_passages_it_may_use(model):
    answer_question("what does garden waste cost", GARDEN, model)
    assert model.calls == [("what does garden waste cost", ["POL-WST-002/v2#p1", "POL-WST-002/v2#p2"])]


def test_an_invented_quote_is_held_back(model):
    checked = answer_question("how much is the garden waste charge", GARDEN, model)
    assert (checked.shown, checked.text, checked.sources) == (False, HELD_BACK, ())
    assert "50 pounds" not in checked.text


def test_an_answer_citing_what_the_resident_may_not_see_is_held_back(model):
    passages = passages_for(RESIDENT, "POL-WST-003", "HR-POL-021")
    checked = answer_question("what happens if my bin is missed", passages, model)
    assert checked.shown is False
    assert checked.problems == ("sentence 2 cites HR-POL-021/v3#p1, which it was not given",)


def test_the_same_answer_is_shown_to_an_officer(model):
    passages = passages_for(OFFICER, "POL-WST-003", "HR-POL-021")
    checked = answer_question("what happens if my bin is missed", passages, model)
    assert checked.shown is True
    assert checked.sources == ("POL-WST-003/v1#p1", "HR-POL-021/v3#p1")


def test_a_reply_that_is_not_an_answer_is_held_back(model):
    checked = answer_question("tell me about the depot", GARDEN, model)
    assert checked == Checked(
        shown=False, text=HELD_BACK, sources=(), problems=("the reply is not an answer in the agreed shape",)
    )


def test_a_sentence_without_a_citation_holds_the_answer_back(model):
    checked = answer_question("when is my bin emptied", GARDEN, model)
    assert checked.problems == ("sentence 1 cites nothing",)
    assert checked.text == HELD_BACK


@pytest.mark.parametrize("found", ["all", "partly", "none"])
def test_a_reply_with_no_sentences_is_held_back(found):
    class Empty:
        def reply(self, question, passages):
            return Answer(found=found, sentences=()).model_dump_json()

    checked = answer_question("q", GARDEN, Empty())
    assert checked == Checked(shown=False, text=HELD_BACK, sources=(), problems=("the reply gives no answer",))


def test_a_source_cited_twice_is_listed_once():
    class Twice:
        def reply(self, question, passages):
            return said(
                ("A.", [cite("POL-WST-002/v2#p2", "52 pounds")]),
                ("B.", [cite("POL-WST-002/v2#p1", "every two weeks"), cite("POL-WST-002/v2#p2", "a year")]),
            ).model_dump_json()

    checked = answer_question("q", GARDEN, Twice())
    assert checked.sources == ("POL-WST-002/v2#p2", "POL-WST-002/v2#p1")
    assert checked.text == "A. B."


def test_a_question_with_no_reply_written_is_never_made_up(model):
    with pytest.raises(KeyError, match="no reply written for 'where is the town hall'"):
        answer_question("where is the town hall", GARDEN, model)


@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_a_sentence_that_says_nothing_is_held_back(text):
    blank = said((text, [cite("POL-WST-002/v2#p1", "collected every two weeks")]))
    assert quote_problems(blank, GARDEN) == ["sentence 1 says nothing"]
