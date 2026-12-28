"""Step 3.3: the committee system's export. Meetings, agenda items, papers, and exempt items that stay restricted until
their exemption ends.

Run it with `python main.py`: it reads committee.json as of two dates, and shows what each paper's audience is, what
the public agenda says, and which exemptions end soon.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import date, timedelta
from pathlib import Path
from typing import Self

from connector import Access, Batch, Change, Frozen, ResyncRequired, SourceDocument
from pydantic import Field, model_validator

HERE = Path(__file__).resolve().parent
COMMITTEES = {"cabinet": "Cabinet", "planning": "Planning Committee", "licensing": "Licensing Committee"}
# The law that lets a council keep an item from the public: Schedule 12A to the Local Government Act 1972, whose
# Part 1 lists seven paragraphs of exempt information.
SCHEDULE = "Schedule 12A to the Local Government Act 1972"


class Exemption(Frozen):
    """Why and how long an item is kept from the public. `paragraph` is the paragraph of Schedule 12A, Part 1, that the
    item falls under. `until` is the last day the exemption applies, or None when it applies until someone reviews it.
    `public_title` is what the public agenda says instead of the item's title."""

    paragraph: int = Field(ge=1, le=7)
    until: date | None
    public_title: str


def repeated_ids(ids: Iterable[str]) -> list[str]:
    """The ids that appear more than once, sorted. Given. One pass with a Counter, so an export of tens of thousands of
    papers is checked in a time that grows with its size, not with its square."""
    return sorted(i for i, n in Counter(ids).items() if n > 1)


class Paper(Frozen):
    id: str
    title: str
    paragraphs: list[str]
    withdrawn: bool = False


class Item(Frozen):
    """One agenda item. `also` names the council groups, beside the committee's members, who may see it while it is
    exempt: the service that wrote the paper."""

    number: int
    title: str
    exemption: Exemption | None = None
    also: list[str] = []
    papers: list[Paper]


class Meeting(Frozen):
    id: str
    committee: str
    date: date
    items: list[Item]


class Export(Frozen):
    """A whole export. `system` names the committee system that wrote it, the same in every export it writes.

    One id is one document: an export in which two papers share an id, or a paper has the id of a meeting's agenda,
    is refused as a whole. Otherwise a report carried to a later agenda under the same id could take its access from
    one item and its words from another.
    """

    about: str = Field(alias="_about")
    system: str
    meetings: list[Meeting]

    @model_validator(mode="after")
    def _one_id_one_document(self) -> Self:
        ids = [f"{meeting.id}-AGENDA" for meeting in self.meetings]
        ids += [paper.id for meeting in self.meetings for item in meeting.items for paper in item.papers]
        repeated = repeated_ids(ids)
        if repeated:
            raise ValueError(f"ids used more than once: {', '.join(repeated)}")
        return self


def load_export(path: Path = HERE / "committee.json") -> Export:
    """The invented export in committee.json, read and checked. Given."""
    return Export.model_validate_json(path.read_text(encoding="utf-8"))


def long_date(day: date) -> str:
    """A date as the council writes it: "7 November 2026". Given."""
    return f"{day.day} {day:%B %Y}"


def is_exempt(item: Item, today: date) -> bool:
    """Whether the item is kept from the public on `today`: it has an exemption, and the exemption has no end or ends
    on or after today. Given."""
    return item.exemption is not None and (item.exemption.until is None or today <= item.exemption.until)


def paper_access(item: Item, committee: str, today: date) -> Access:
    """Who may see the item's papers on `today`.

    Public, unless the item is exempt today (is_exempt). While it is exempt: "restricted", allowed to the committee's
    members, "committee:<committee>", and to the groups in `item.also`, sorted, without repeats. From the day after
    `until`, the papers are public.
    """
    if not is_exempt(item, today):
        return Access(audience="public")
    return Access(audience="restricted", allowed=tuple(sorted({f"committee:{committee}", *item.also})))


def agenda_text(meeting: Meeting, today: date) -> str:
    """The public agenda of a meeting on `today`, as paragraphs separated by one blank line.

    The first paragraph is "<committee's name from COMMITTEES>, <long_date(meeting.date)>". Then one paragraph per
    item, in the export's order: "Item <number>: <title>." for an item that is not exempt today, and, for an item that
    is, "Item <number>: <public_title>. Exempt under paragraph <paragraph> of <SCHEDULE>." The item's own title and its
    papers' titles never appear while it is exempt.
    """
    lines = [f"{COMMITTEES[meeting.committee]}, {long_date(meeting.date)}"]
    for item in meeting.items:
        if is_exempt(item, today) and item.exemption is not None:
            exemption = item.exemption
            lines.append(
                f"Item {item.number}: {exemption.public_title}. "
                f"Exempt under paragraph {exemption.paragraph} of {SCHEDULE}."
            )
        else:
            lines.append(f"Item {item.number}: {item.title}.")
    return "\n\n".join(lines)


def revision_of(*parts: object) -> str:
    """The SHA-256 of the JSON of `parts`, with sorted keys: a revision that changes when any part does. Given."""
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def documents_from_export(export: Export, today: date) -> list[SourceDocument]:
    """Every document the export holds on `today`, each with source "committee" and content type "text/plain".

    For each meeting, in order of date and then id: first its agenda, then its papers in the order of the items.
    - The agenda: source_id and document_id "<meeting id>-AGENDA", title "<committee's name> agenda, <long date>",
      public, revision revision_of(agenda_text(meeting, today), "public").
    - Each paper that is not withdrawn: source_id and document_id its id, its title, paper_access for its item, and
      revision revision_of(title, paragraphs, access.model_dump(mode="json")). A withdrawn paper is left out, so the
      connector reports it as deleted.
    """
    documents: list[SourceDocument] = []
    for meeting in sorted(export.meetings, key=lambda m: (m.date, m.id)):
        name = COMMITTEES[meeting.committee]
        agenda_id = f"{meeting.id}-AGENDA"
        documents.append(
            SourceDocument(
                source="committee",
                source_id=agenda_id,
                document_id=agenda_id,
                title=f"{name} agenda, {long_date(meeting.date)}",
                revision=revision_of(agenda_text(meeting, today), "public"),
                content_type="text/plain",
                access=Access(audience="public"),
            )
        )
        for item in meeting.items:
            access = paper_access(item, meeting.committee, today)
            for paper in item.papers:
                if paper.withdrawn:
                    continue
                documents.append(
                    SourceDocument(
                        source="committee",
                        source_id=paper.id,
                        document_id=paper.id,
                        title=paper.title,
                        revision=revision_of(paper.title, paper.paragraphs, access.model_dump(mode="json")),
                        content_type="text/plain",
                        access=access,
                    )
                )
    return documents


def exemptions_ending(export: Export, today: date, within_days: int) -> list[tuple[str, date]]:
    """The papers that become public within the next `within_days` days: (paper id, the first day it is public, the
    day after `until`), for every paper that is not withdrawn and whose first public day is after `today` and no later
    than today + within_days. Sorted by that day, then by paper id. An exemption with no end never ends here.
    """
    ending: list[tuple[str, date]] = []
    last = today + timedelta(days=within_days)
    for meeting in export.meetings:
        for item in meeting.items:
            if item.exemption is None or item.exemption.until is None:
                continue
            public_on = item.exemption.until + timedelta(days=1)
            if today < public_on <= last:
                ending.extend((paper.id, public_on) for paper in item.papers if not paper.withdrawn)
    return sorted(ending, key=lambda pair: (pair[1], pair[0]))


def encode_state(system: str, state: dict[str, str]) -> str:
    """The cursor: the JSON of {"system": <the export's system>, "state": {source_id: revision}}, with sorted keys.
    Given."""
    return json.dumps({"system": system, "state": state}, sort_keys=True)


def decode_state(system: str, cursor: str) -> dict[str, str]:
    """The state a cursor holds. A cursor that is not one, or that another committee system's export gave out,
    raises ResyncRequired. Given."""
    try:
        payload = json.loads(cursor)
    except ValueError:
        raise ResyncRequired("the cursor is not one this connector gave out") from None
    state = payload.get("state") if isinstance(payload, dict) else None
    if (
        not isinstance(payload, dict)
        or payload.get("system") != system
        or not isinstance(state, dict)
        or not all(isinstance(k, str) and isinstance(v, str) for k, v in state.items())
    ):
        raise ResyncRequired("the cursor is not one this connector gave out")
    return state


class CommitteeConnector:
    """Step 3.1's contract over the nightly export. Given.

    An export is a whole copy, not a feed of changes, so the connector works out the changes as the folder connector
    does: the documents now, compared with the state in the cursor. Each call reads the export again and asks `today`
    for the date, so an exemption that ends shows as an upsert even when the export itself has not changed. `today`
    must give the council's own date, in Europe/London: a server clock in a zone ahead of the UK would publish an
    exempt paper early, as `datetime.now(ZoneInfo("Europe/London")).date()` never does.
    """

    name = "committee"

    def __init__(self, read: Callable[[], Export], today: Callable[[], date]) -> None:
        self.read, self.today = read, today

    def changes(self, cursor: str | None) -> Batch:
        export = self.read()
        old = {} if cursor is None else decode_state(export.system, cursor)
        now = {doc.source_id: doc for doc in documents_from_export(export, self.today())}
        upserts = [
            Change(kind="upsert", source_id=sid, document=doc)
            for sid, doc in sorted(now.items())
            if old.get(sid) != doc.revision
        ]
        deletes = [Change(kind="delete", source_id=sid) for sid in sorted(set(old) - set(now))]
        state = {sid: doc.revision for sid, doc in now.items()}
        return Batch(changes=(*upserts, *deletes), cursor=encode_state(export.system, state), more=False)

    def content(self, source_id: str) -> bytes:
        export, today = self.read(), self.today()
        for meeting in export.meetings:
            if source_id == f"{meeting.id}-AGENDA":
                return agenda_text(meeting, today).encode("utf-8")
            for item in meeting.items:
                for paper in item.papers:
                    if paper.id == source_id and not paper.withdrawn:
                        return "\n\n".join(paper.paragraphs).encode("utf-8")
        raise KeyError(source_id)


if __name__ == "__main__":
    export = load_export()
    for today in (date(2027, 1, 5), date(2027, 2, 1)):
        print(f"\nAs of {long_date(today)}")
        for doc in documents_from_export(export, today):
            print(f"  {doc.document_id:22} {doc.access.audience:10} {', '.join(doc.access.allowed)}")
        print("  Cabinet agenda:", agenda_text(export.meetings[0], today).replace("\n\n", " | "))
        print("  Becoming public in the next 30 days:", exemptions_ending(export, today, 30))
