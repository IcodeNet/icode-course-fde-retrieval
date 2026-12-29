"""Step 8.4: search and answers, end to end. A question goes through the hybrid search and the reranker as the
person who asks it, the model writes an answer from what was found, and the answer is checked in code before anyone
sees it: every sentence cited, every citation to a paragraph the person was given, every quote in its paragraph.

Run it with `python main.py`: it asks the council's questions as a resident and as a cabinet member.
"""

import re
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

from answers import Answer, Passage, RecordedModel, ReplyModel
from database import Connection, fresh_schema, pglite
from library import AUDIENCES, as_person, load_library, search
from pydantic import BaseModel, ConfigDict, ValidationError

HERE = Path(__file__).resolve().parent
NOT_FOUND = "No paragraph you may see answers this question."
WITHHELD = "The answer could not be checked against the council's documents, so it is not shown."
NOT_IN_SHAPE = "the reply is not an answer in the agreed shape"
# The council's sites, as in step 6.3. They are invented: `.example` names never reach a real site.
PUBLIC_SITE = {
    "policies": "https://www.acme-vale.example/policies",
    "committee": "https://democracy.acme-vale.example/papers",
}
STAFF_SITE = "https://intranet.acme-vale.example"


class Source(BaseModel):
    """A paragraph under an answer: its cited name, its document's title, version and date, and where it is."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    cited: str
    title: str
    version: int
    published_on: date
    link: str


class Response(BaseModel):
    """What the person sees: `status`, `text`, what is `missing` and the `sources`. `problems` are for the team's
    log only, and never name a paragraph the person was not given."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["answered", "partly found", "not found", "withheld"]
    text: str
    missing: tuple[str, ...] = ()
    sources: tuple[Source, ...] = ()
    problems: tuple[str, ...] = ()


def link(passage: Passage) -> str:
    """Step 6.3's link, given: a public paragraph on the public site, any other in the source system for staff."""
    if passage.audience == "public":
        return f"{PUBLIC_SITE[passage.system]}/{passage.document}#{passage.anchor}"
    return f"{STAFF_SITE}/{passage.system}/{passage.document}/v{passage.version}#{passage.anchor}"


def normalised(text: str) -> str:
    """Text with every run of spaces, tabs and line breaks made one space, and none at either end. Given."""
    return re.sub(r"\s+", " ", text).strip()


def retrieve(conn: Connection, groups: Sequence[str], question: str, k: int = 5) -> list[Passage]:
    """The k best paragraphs for the question that a person with `groups` may see: library.search, run inside
    `as_person(conn, groups)`, so that row-level security stands behind its filter."""
    with as_person(conn, groups):
        return search(conn, groups, question, k)


def answer_problems(answer: Answer, passages: Sequence[Passage]) -> list[str]:
    """What stops an answer being shown, in this order:

    - found "none" with sentences: "found is none, but the answer has sentences";
    - found "all" or "partly" with no sentences: "found is <found>, but the answer has no sentences";
    - then, for each sentence, numbered from 1, and each of its citations in order:
      - a sentence whose text is empty or only spaces and line breaks: "sentence <n>: no text", because a citation
        under nothing would be shown as an answer;
      - a sentence with no citation: "sentence <n>: no citation";
      - a citation whose passage is not one of `passages` (by `Passage.cited`): "sentence <n>: cites a paragraph that
        was not given", without its name, which may be a paper the person may not see;
      - a quote that is not in its passage's text, both `normalised` (an empty quote is never in it):
        "sentence <n>: the quote is not in <cited>".
    """
    problems: list[str] = []
    if answer.found == "none" and answer.sentences:
        problems.append("found is none, but the answer has sentences")
    if answer.found != "none" and not answer.sentences:
        problems.append(f"found is {answer.found}, but the answer has no sentences")
    given = {p.cited: p for p in passages}
    for n, sentence in enumerate(answer.sentences, start=1):
        if not sentence.text.strip():
            problems.append(f"sentence {n}: no text")
        if not sentence.citations:
            problems.append(f"sentence {n}: no citation")
        for citation in sentence.citations:
            passage = given.get(citation.passage)
            if passage is None:
                problems.append(f"sentence {n}: cites a paragraph that was not given")
                continue
            quote = normalised(citation.quote)
            if not quote or quote not in normalised(passage.text):
                problems.append(f"sentence {n}: the quote is not in {citation.passage}")
    return problems


def respond(conn: Connection, groups: Sequence[str], question: str, model: ReplyModel, k: int = 5) -> Response:
    """The response to one question from a person with `groups`:

    1. `retrieve` the passages. With none, "not found" with NOT_FOUND, and the model is not called.
    2. `model.reply(question, passages)`, read with `Answer.model_validate_json`. A reply that does not read:
       "withheld" with WITHHELD and problems (NOT_IN_SHAPE,).
    3. Any answer_problems: "withheld" with WITHHELD and those problems.
    4. found "none": "not found" with NOT_FOUND and the answer's missing.
    5. Otherwise "answered" (found "all") or "partly found" (found "partly"): the sentences' texts joined by one space,
       the answer's missing, and one Source per cited passage, in the order first cited, each once, with its `link`.
    """
    passages = retrieve(conn, groups, question, k)
    if not passages:
        return Response(status="not found", text=NOT_FOUND)
    try:
        answer = Answer.model_validate_json(model.reply(question, passages))
    except ValidationError:
        return Response(status="withheld", text=WITHHELD, problems=(NOT_IN_SHAPE,))
    problems = answer_problems(answer, passages)
    if problems:
        return Response(status="withheld", text=WITHHELD, problems=tuple(problems))
    if answer.found == "none":
        return Response(status="not found", text=NOT_FOUND, missing=answer.missing)
    given = {p.cited: p for p in passages}
    cited = dict.fromkeys(c.passage for s in answer.sentences for c in s.citations)
    sources = tuple(
        Source(cited=name, title=p.title, version=p.version, published_on=p.published_on, link=link(p))
        for name in cited
        for p in [given[name]]
    )
    return Response(
        status="answered" if answer.found == "all" else "partly found",
        text=" ".join(s.text for s in answer.sentences),
        missing=answer.missing,
        sources=sources,
    )


if __name__ == "__main__":
    model = RecordedModel(HERE / "council_replies.json")
    with pglite() as url, fresh_schema(url) as conn:
        load_library(conn, datetime.now(UTC))
        for who in ("resident", "councillor"):
            for question in ("how often is garden waste collected", "is the Mill Lane depot being sold"):
                response = respond(conn, AUDIENCES[who], question, model)
                print(f"{who}, {question!r}: {response.status}: {response.text}")
                for source in response.sources:
                    print(f"    {source.title}, version {source.version}: {source.link}")
