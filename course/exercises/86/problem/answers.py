"""Given: the passages an answer is built from, and the model that writes it, the same in every step of Module 6.

Nothing to write here. Acme Vale District Council is invented, and so is every document and every reply.

The passages are what Module 5's search returns for a person: each with its document, its anchor, its words, who may
see it, and which version of the document it belongs to. The model is an interface of our own, `ReplyModel`, in the
shape of course 2's step 7.1, "An interface of our own"
(https://github.com/IcodeNet/icode-course-fde-models/blob/main/course/exercises/70/README.md, read at commit
a42b870): the course's code names no provider. `RecordedModel` plays replies from `replies.json`, which is written
for the course: invented replies in the shape a model is asked for, some of them wrong on purpose. No reply comes
from a real model, and no test calls one.
"""

import json
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

HERE = Path(__file__).resolve().parent
Audience = Literal["public", "officers", "restricted"]


class Passage(BaseModel):
    """One paragraph of one version of a document, as the search returns it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    document: str
    anchor: str
    title: str
    audience: Audience
    allowed: tuple[str, ...] = ()
    # Where the document lives: the policy library, or the committee system.
    system: Literal["policies", "committee"]
    version: int
    published_on: date
    # False for a version that a newer one has replaced.
    current: bool = True
    text: str

    @property
    def cited(self) -> str:
        """How an answer names this paragraph: "<document>/v<version>#<anchor>", so that two versions of one paragraph
        are never mistaken for each other."""
        return f"{self.document}/v{self.version}#{self.anchor}"


def may_see(passage: Passage, groups: Sequence[str]) -> bool:
    """Step 2.1's rule: public for everyone, officers for the officers group, restricted for its allowed groups."""
    if passage.audience == "public":
        return True
    if passage.audience == "officers":
        return "officers" in groups
    return bool(set(passage.allowed) & set(groups))


PASSAGES = [
    Passage(
        document="POL-WST-002",
        anchor="p1",
        title="Garden waste collection policy",
        audience="public",
        system="policies",
        version=2,
        published_on=date(2026, 12, 1),
        text="Garden waste is collected every two weeks from March to November.",
    ),
    Passage(
        document="POL-WST-002",
        anchor="p2",
        title="Garden waste collection policy",
        audience="public",
        system="policies",
        version=2,
        published_on=date(2026, 12, 1),
        text="The garden waste charge is 52 pounds a year.",
    ),
    Passage(
        document="POL-WST-002",
        anchor="p2",
        title="Garden waste collection policy",
        audience="public",
        system="policies",
        version=1,
        published_on=date(2025, 12, 1),
        current=False,
        text="The garden waste charge is 48 pounds a year.",
    ),
    Passage(
        document="POL-WST-003",
        anchor="p1",
        title="Missed collections procedure",
        audience="public",
        system="policies",
        version=1,
        published_on=date(2026, 4, 1),
        text="If your bin is missed on collection day, tell us within two working days and we will return.",
    ),
    Passage(
        document="HR-POL-021",
        anchor="p1",
        title="Lone working procedure",
        audience="officers",
        system="policies",
        version=3,
        published_on=date(2026, 9, 14),
        text="Crews who find a street they cannot reach log it in the lone working diary.",
    ),
    Passage(
        document="CAB-2026-11-07-06",
        anchor="p1",
        title="Sale of the Mill Lane depot site",
        audience="restricted",
        allowed=("committee:cabinet", "service:property"),
        system="committee",
        version=1,
        published_on=date(2026, 11, 7),
        text="Cabinet is asked to agree the sale of the Mill Lane depot site.",
    ),
    Passage(
        document="CAB-2026-11-07-05",
        anchor="p1",
        title="Garden waste charges for 2027",
        audience="public",
        system="committee",
        version=1,
        published_on=date(2026, 11, 7),
        text="Cabinet agreed to keep the garden waste charge at 52 pounds for 2027.",
    ),
]


def passages_for(groups: Sequence[str], *documents: str, superseded: bool = False) -> list[Passage]:
    """The passages of the named documents that a person with `groups` may see, as a search would return them: current
    versions only, as Module 4's search does, unless `superseded` asks for the replaced versions too (step 6.2)."""
    return [p for p in PASSAGES if p.document in documents and may_see(p, groups) and (p.current or superseded)]


class Citation(BaseModel):
    """A paragraph an answer relies on, by its cited name, and the words of it that the answer quotes."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    passage: str
    quote: str


class Sentence(BaseModel):
    """One sentence of an answer, with the paragraphs it relies on."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str
    citations: tuple[Citation, ...] = ()


class Answer(BaseModel):
    """The shape the model is asked to reply in, as JSON. `found` says whether the passages answer the question in
    full, in part or not at all, and `missing` names what they do not answer (step 6.2)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    found: Literal["all", "partly", "none"]
    missing: tuple[str, ...] = ()
    sentences: tuple[Sentence, ...] = ()


class ReplyModel(Protocol):
    """A model that is given a question and passages, and replies with text. Our own interface: no provider's SDK."""

    def reply(self, question: str, passages: Sequence[Passage]) -> str: ...


class RecordedModel:
    """Plays the reply written for each question in replies.json, and records what it was given. A question that has no
    reply raises KeyError: no reply is ever made up."""

    def __init__(self, path: Path = HERE / "replies.json") -> None:
        data = json.loads(path.read_text(encoding="utf-8"))
        self.replies: dict[str, str] = dict(data["replies"])
        self.calls: list[tuple[str, list[str]]] = []

    def reply(self, question: str, passages: Sequence[Passage]) -> str:
        self.calls.append((question, [p.cited for p in passages]))
        if question not in self.replies:
            raise KeyError(f"no reply written for {question!r}")
        return self.replies[question]
