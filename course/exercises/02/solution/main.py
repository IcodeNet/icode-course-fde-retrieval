"""Step 0.2: the demo that passed and the pilot that failed.

The demo search at Acme Vale District Council, an invented council, answered every question in its pilot. This step
audits what it returned: what each person may not see, what is out of date, what it missed and what its citations do
not say. Everything runs offline on pilot.json. Run it with `python main.py`.
"""

from collections.abc import Iterable
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

HERE = Path(__file__).resolve().parent
# How many results the answer is written from: a document further down is as good as not found.
TOP_K = 5
# The kinds of finding, in the order the course fixes them.
KINDS = ("leak", "stale", "missed", "unsupported")
FIXED_BY = {
    "leak": "Module 2, who may see what, fixes it.",
    "stale": "Module 4, keeping the index fresh, fixes it.",
    "missed": "Module 5, hybrid search and reranking, fixes it.",
    "unsupported": "Module 6, answers with citations, fixes it.",
}


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Paragraph(Frozen):
    anchor: str
    text: str


class Version(Frozen):
    number: int
    paragraphs: list[Paragraph]


class Document(Frozen):
    """A document in the council's catalogue. `current` is the version it publishes now; None means withdrawn."""

    id: str
    title: str
    audience: str
    allowed: frozenset[str] = frozenset()
    current: int | None
    versions: list[Version]


class Person(Frozen):
    id: str
    groups: frozenset[str] = frozenset()


class Result(Frozen):
    """One passage the search returned: a paragraph of one version of a document."""

    document: str
    version: int
    anchor: str


class Citation(Frozen):
    """A passage the answer cites, with the words it quotes from it."""

    document: str
    version: int
    anchor: str
    quote: str


class Run(Frozen):
    """One question in the pilot: who asked, the documents that answer it, what came back, and what was cited."""

    id: str
    asker: str
    question: str
    expected: list[str]
    results: list[Result]
    citations: list[Citation]


class Pilot(Frozen):
    about: str = Field(alias="_about")
    documents: list[Document]
    people: list[Person]
    runs: list[Run]


class Finding(Frozen):
    kind: str
    run: str
    document: str
    detail: str


def load_pilot(path: Path = HERE / "pilot.json") -> Pilot:
    """The pilot, read and checked by Pydantic. Given: nothing to write."""
    return Pilot.model_validate_json(path.read_text(encoding="utf-8"))


def may_see(person: Person, document: Document) -> bool:
    """Step 0.1's rule, given: public for everyone, officers for "officers", restricted for its groups, else nobody."""
    if document.audience == "public":
        return True
    if document.audience == "officers":
        return "officers" in person.groups
    if document.audience == "restricted":
        return bool(person.groups & document.allowed)
    return False


def demo_score(pilot: Pilot) -> float:
    """The demo's own measure, given: the share of questions answered with at least one citation."""
    return sum(1 for run in pilot.runs if run.citations) / len(pilot.runs)


def normalise(text: str) -> str:
    """Text with every run of spaces, tabs and line breaks made one space. Given."""
    return " ".join(text.split())


def audit_run(run: Run, pilot: Pilot, k: int = TOP_K) -> list[Finding]:
    """Every finding for one run, each once, sorted by kind (in KINDS order), then document, then detail.

    The results and the citations are both checked; a document that is both returned and cited gives one finding.

    - leak: a document the asker may not see, among all the results or citations.
        "<asker> may not see <document>". A document the catalogue does not hold:
        "<document> is not in the catalogue, so nobody may see it". Only the leak is reported for such a document.
    - stale: a version that is not the one the council publishes now.
        "<document> is withdrawn at source" (once per document), or
        "<document> version <v> is superseded by version <current>" (once per version).
    - missed: an expected document that the asker may see and that is not among the first `k` results.
        "<document> answers the question and is not in the top <k>". An expected document the asker may not see is
        never missed: leaving it out is right.
    - unsupported: a citation that its passage does not back, checked in this order:
        "<document> has no version <v>", "<document> version <v> has no paragraph <anchor>", or
        "the quote is not in <document> version <v> paragraph <anchor>". A quote is in the paragraph when, with
        `normalise` applied to both, it is a part of the text, letter for letter; an empty quote is never in it.

    No detail repeats a document's title or a paragraph's text: the audit report goes to people who may not see them.
    An asker who is not in `pilot.people` raises ValueError, because nobody can say what they may see.
    """
    people = {person.id: person for person in pilot.people}
    if run.asker not in people:
        raise ValueError(f"{run.asker} is not one of the pilot's people")
    asker = people[run.asker]
    catalogue = {document.id: document for document in pilot.documents}
    found: set[Finding] = set()

    def add(kind: str, document: str, detail: str) -> None:
        found.add(Finding(kind=kind, run=run.id, document=document, detail=detail))

    hits: list[Result | Citation] = [*run.results, *run.citations]
    for hit in hits:
        entry = catalogue.get(hit.document)
        if entry is None:
            add("leak", hit.document, f"{hit.document} is not in the catalogue, so nobody may see it")
            continue
        if not may_see(asker, entry):
            add("leak", entry.id, f"{asker.id} may not see {entry.id}")
        if entry.current is None:
            add("stale", entry.id, f"{entry.id} is withdrawn at source")
        elif hit.version != entry.current:
            add("stale", entry.id, f"{entry.id} version {hit.version} is superseded by version {entry.current}")

    top = {result.document for result in run.results[:k]}
    for expected in run.expected:
        entry = catalogue.get(expected)
        if entry is not None and may_see(asker, entry) and expected not in top:
            add("missed", expected, f"{expected} answers the question and is not in the top {k}")

    for citation in run.citations:
        entry = catalogue.get(citation.document)
        if entry is None:
            continue
        where = f"{entry.id} version {citation.version}"
        version = next((v for v in entry.versions if v.number == citation.version), None)
        if version is None:
            add("unsupported", entry.id, f"{entry.id} has no version {citation.version}")
            continue
        paragraph = next((p for p in version.paragraphs if p.anchor == citation.anchor), None)
        if paragraph is None:
            add("unsupported", entry.id, f"{where} has no paragraph {citation.anchor}")
            continue
        quote = normalise(citation.quote)
        if not quote or quote not in normalise(paragraph.text):
            add("unsupported", entry.id, f"the quote is not in {where} paragraph {citation.anchor}")

    return sorted(found, key=lambda f: (KINDS.index(f.kind), f.document, f.detail))


def audit(pilot: Pilot, k: int = TOP_K) -> list[Finding]:
    """The findings of every run, run by run in the pilot's order."""
    return [finding for run in pilot.runs for finding in audit_run(run, pilot, k)]


def summary(findings: Iterable[Finding]) -> list[str]:
    """One line per kind, in KINDS order, zeros included: "<kind>: <n> finding(s). <FIXED_BY[kind]>".

    "1 finding" is singular; every other count, 0 included, is "findings".
    """
    counts = dict.fromkeys(KINDS, 0)
    for finding in findings:
        counts[finding.kind] += 1
    return [f"{kind}: {n} finding{'' if n == 1 else 's'}. {FIXED_BY[kind]}" for kind, n in counts.items()]


if __name__ == "__main__":
    pilot = load_pilot()
    print(f"The demo's score: {demo_score(pilot):.0%} of questions answered with a citation.")
    findings = audit(pilot)
    for finding in findings:
        print(f"{finding.run}  {finding.kind:<11}  {finding.detail}")
    for line in summary(findings):
        print(line)
