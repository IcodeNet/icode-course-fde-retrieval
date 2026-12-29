"""Step 6.1: citations to the paragraph. The model's answer cites the paragraphs it relies on and quotes them, and every
quote is checked in code against its passage before anyone sees the answer.

Run it with `python main.py`: it answers a resident's questions from the recorded replies, and shows which answers
pass the checks and which are held back, and why.
"""

from collections.abc import Sequence

from answers import Answer, Passage, RecordedModel, ReplyModel, passages_for
from pydantic import BaseModel, ConfigDict, ValidationError

# What the person sees when an answer fails its checks: no unchecked words are ever shown.
HELD_BACK = "I could not check an answer to this against the council's documents, so I am not showing one."


class Checked(BaseModel):
    """The result of the checks. The person sees `text` and `sources`: the answer's words and the paragraphs it cites,
    or HELD_BACK and nothing. `problems` are the reasons, for the team's log: they are never shown to the person,
    because a reason can name a paper the person may not see."""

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
    """The model's reply as an Answer (`Answer.model_validate_json`), or None when it is not JSON in that shape."""
    try:
        return Answer.model_validate_json(raw)
    except ValidationError:
        return None


def quote_problems(answer: Answer, passages: Sequence[Passage]) -> list[str]:
    """Everything that stops the answer being shown, in order, sentence by sentence (counting from 1):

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


def answer_question(question: str, passages: Sequence[Passage], model: ReplyModel) -> Checked:
    """Ask `model` once, with the question and the passages, and check its reply before anything is shown.

    - A reply that parse_reply cannot read: held back, with the problem "the reply is not an answer in the agreed
      shape".
    - A reply with no sentences: held back, "the reply gives no answer": there would be nothing to show or check.
    - A reply with quote_problems: held back, with those problems.
    - Otherwise shown: the sentences' texts joined by one space, and the cited passages in the order first cited,
      each once.
    A held-back answer has the text HELD_BACK and no sources.
    """
    answer = parse_reply(model.reply(question, passages))
    if answer is None:
        return Checked(
            shown=False, text=HELD_BACK, sources=(), problems=("the reply is not an answer in the agreed shape",)
        )
    if not answer.sentences:
        return Checked(shown=False, text=HELD_BACK, sources=(), problems=("the reply gives no answer",))
    problems = quote_problems(answer, passages)
    if problems:
        return Checked(shown=False, text=HELD_BACK, sources=(), problems=tuple(problems))
    sources = dict.fromkeys(c.passage for s in answer.sentences for c in s.citations)
    return Checked(shown=True, text=" ".join(s.text for s in answer.sentences), sources=tuple(sources), problems=())


if __name__ == "__main__":
    model = RecordedModel()
    resident: list[str] = []
    for question, documents in [
        ("how often is garden waste collected", ("POL-WST-002",)),
        ("how much is the garden waste charge", ("POL-WST-002",)),
        ("what happens if my bin is missed", ("POL-WST-003",)),
    ]:
        checked = answer_question(question, passages_for(resident, *documents), model)
        print(f"\n{question!r}")
        print(" ", checked.text)
        print("  sources:", ", ".join(checked.sources) or "none")
        print("  for the team's log only:", "; ".join(checked.problems) or "no problems")
