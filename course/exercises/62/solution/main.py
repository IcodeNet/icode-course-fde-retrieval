"""Step 6.2: not found, partly found, superseded. An answer says plainly what the council's documents do not answer,
and names the version and date of every policy it quotes; an answer from a replaced version is never shown.

Run it with `python main.py`: it answers a resident's questions from the recorded replies.
"""

from collections.abc import Sequence

from answers import Answer, Passage, RecordedModel, ReplyModel, passages_for
from pydantic import BaseModel, ConfigDict, ValidationError

HELD_BACK = "I could not check an answer to this against the council's documents, so I am not showing one."
NOT_FOUND = "I could not find this in the council's published documents."


class Response(BaseModel):
    """The result of the checks. The person sees `text` and `sources`: the words and a line for each source quoted, or
    HELD_BACK and nothing. `problems` are the reasons, for the team's log: they are never shown to the person."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    shown: bool
    text: str
    sources: tuple[str, ...]
    problems: tuple[str, ...]


def normalise(text: str) -> str:
    """The words of a text with every run of spaces, tabs and line breaks made one space. Given."""
    return " ".join(text.split())


def quoted(quote: str, text: str) -> bool:
    """True when `quote` is a run of whole words of `text`: it appears in it, and neither starts nor ends inside a word
    or a number. Given."""
    start = text.find(quote)
    while start != -1:
        end = start + len(quote)
        if (start == 0 or not text[start - 1].isalnum()) and (end == len(text) or not text[end].isalnum()):
            return True
        start = text.find(quote, start + 1)
    return False


def parse_reply(raw: str) -> Answer | None:
    """The model's reply as an Answer, or None when it is not JSON in that shape. Given: step 6.1."""
    try:
        return Answer.model_validate_json(raw)
    except ValidationError:
        return None


def quote_problems(answer: Answer, passages: Sequence[Passage]) -> list[str]:
    """Step 6.1's checks, given: everything that stops the answer being shown, sentence by sentence (counting from 1):

    - "sentence <n> says nothing" for a sentence whose text is empty or only spaces and line breaks: its citations
      would be shown under no words;
    - "sentence <n> cites nothing" for a sentence with no citation;
    - "sentence <n> cites <passage>, which it was not given" for a citation of a paragraph not among `passages`,
      the ones the person may see that the model was given;
    - "sentence <n> quotes words that are not in <passage>" when the quote, normalised, is fewer than two words, or
      is not a run of whole words of that passage's own text, normalised (`quoted`): not of another paragraph, and
      not across two. Letter case counts: a quote is the passage's own words.
    """
    given = {p.cited: p for p in passages}
    problems: list[str] = []
    for n, sentence in enumerate(answer.sentences, start=1):
        if not sentence.text.strip():
            problems.append(f"sentence {n} says nothing")
        if not sentence.citations:
            problems.append(f"sentence {n} cites nothing")
        for citation in sentence.citations:
            passage = given.get(citation.passage)
            if passage is None:
                problems.append(f"sentence {n} cites {citation.passage}, which it was not given")
                continue
            quote = normalise(citation.quote)
            if len(quote.split()) < 2 or not quoted(quote, normalise(passage.text)):
                problems.append(f"sentence {n} quotes words that are not in {citation.passage}")
    return problems


def superseded_citations(answer: Answer, passages: Sequence[Passage]) -> list[str]:
    """The cited names of the passages the answer quotes that belong to a replaced version (`current` is False), in
    the order first cited, each once. A citation of a passage not among `passages` is not counted here: quote_problems
    reports it."""
    given = {p.cited: p for p in passages}
    cited = dict.fromkeys(c.passage for s in answer.sentences for c in s.citations)
    return [name for name in cited if name in given and not given[name].current]


def source_line(passage: Passage) -> str:
    """How a source is named under an answer: "<title> (<document>), version <n>, published <day> <month> <year>,
    paragraph <anchor>", with the day as a plain number: "Garden waste collection policy (POL-WST-002), version 2,
    published 1 December 2026, paragraph p2"."""
    day = passage.published_on
    return (
        f"{passage.title} ({passage.document}), version {passage.version}, "
        f"published {day.day} {day:%B %Y}, paragraph {passage.anchor}"
    )


def held(*problems: str) -> Response:
    """An answer held back for these reasons. Given."""
    return Response(shown=False, text=HELD_BACK, sources=(), problems=problems)


def respond(question: str, passages: Sequence[Passage], model: ReplyModel) -> Response:
    """The answer a person sees, in this order of checks:

    1. No passages at all: NOT_FOUND, shown, with no sources, and the model is not asked.
    2. A reply that parse_reply cannot read: held back, "the reply is not an answer in the agreed shape".
    3. `found` is "none": NOT_FOUND, shown, when the reply has no sentences; held back, "the reply says nothing was
       found, yet it answers", when it has some. `found` "all" or "partly" with no sentences: held back, "the reply
       gives no answer".
    4. quote_problems: held back, with those problems.
    5. superseded_citations: held back, with "<passage> is from a version that has been replaced" for each.
    6. `found` is "partly" with nothing in `missing` (items that are blank count as nothing): held back, "the reply
       answers in part, but says nothing of what is missing".
    Otherwise shown: the sentences' texts joined by one space; with `found` "partly", then " I could not find: " and
    the missing items joined by "; ", and a full stop. The sources are source_line of each passage cited, in the
    order first cited, each once.
    """
    if not passages:
        return Response(shown=True, text=NOT_FOUND, sources=(), problems=())
    answer = parse_reply(model.reply(question, passages))
    if answer is None:
        return held("the reply is not an answer in the agreed shape")
    if answer.found == "none":
        if answer.sentences:
            return held("the reply says nothing was found, yet it answers")
        return Response(shown=True, text=NOT_FOUND, sources=(), problems=())
    if not answer.sentences:
        return held("the reply gives no answer")
    problems = quote_problems(answer, passages)
    if problems:
        return held(*problems)
    old = superseded_citations(answer, passages)
    if old:
        return held(*(f"{name} is from a version that has been replaced" for name in old))
    missing = [item for item in answer.missing if item.strip()]
    if answer.found == "partly" and not missing:
        return held("the reply answers in part, but says nothing of what is missing")
    text = " ".join(s.text for s in answer.sentences)
    if answer.found == "partly":
        text += " I could not find: " + "; ".join(missing) + "."
    given = {p.cited: p for p in passages}
    cited = dict.fromkeys(c.passage for s in answer.sentences for c in s.citations)
    return Response(shown=True, text=text, sources=tuple(source_line(given[n]) for n in cited), problems=())


if __name__ == "__main__":
    model = RecordedModel()
    resident: list[str] = []
    for question, documents, superseded in [
        ("can I keep chickens in my garden", ("POL-WST-002",), False),
        ("what does garden waste cost and can I have a second bin", ("POL-WST-002",), False),
        ("what was the garden waste charge", ("POL-WST-002",), True),
    ]:
        response = respond(question, passages_for(resident, *documents, superseded=superseded), model)
        print(f"\n{question!r}")
        print(" ", response.text)
        for line in response.sources:
            print("  source:", line)
        for problem in response.problems:
            print("  held back:", problem)
