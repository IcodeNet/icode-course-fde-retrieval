"""Tests for step 3.3. The invented export in committee.json, read as of fixed dates; no network, no clock."""

from datetime import date

import pytest
from connector import Access, ResyncRequired
from pydantic import ValidationError

from main import (
    SCHEDULE,
    CommitteeConnector,
    Exemption,
    Item,
    agenda_text,
    documents_from_export,
    exemptions_ending,
    load_export,
    paper_access,
    repeated_ids,
)

TODAY = date(2027, 1, 5)


@pytest.fixture
def export():
    return load_export()


def item(exemption=None, also=()):
    return Item(number=1, title="Disposal of land at Mill Lane depot", exemption=exemption, also=list(also), papers=[])


def exemption(until):
    return Exemption(paragraph=3, until=until, public_title="Property matter")


# paper_access: public unless exempt today.


def test_an_item_with_no_exemption_is_public():
    assert paper_access(item(), "cabinet", TODAY) == Access(audience="public")


def test_an_exempt_item_is_for_the_committee_and_the_service():
    found = paper_access(item(exemption(None), ["service:property", "service:property"]), "cabinet", TODAY)
    assert found == Access(audience="restricted", allowed=("committee:cabinet", "service:property"))


def test_an_exempt_item_with_no_service_is_for_the_committee_only():
    assert paper_access(item(exemption(None)), "licensing", TODAY) == Access(
        audience="restricted", allowed=("committee:licensing",)
    )


def test_the_last_day_of_an_exemption_is_still_exempt():
    assert paper_access(item(exemption(TODAY)), "cabinet", TODAY).audience == "restricted"


def test_the_day_after_the_exemption_ends_the_papers_are_public():
    assert paper_access(item(exemption(date(2027, 1, 4))), "cabinet", TODAY) == Access(audience="public")


def test_an_exemption_with_no_end_never_ends_by_itself():
    assert paper_access(item(exemption(None)), "cabinet", date(2099, 1, 1)).audience == "restricted"


# agenda_text: the public agenda never says what an exempt item is about.


def test_the_public_agenda_names_exempt_items_only_by_their_public_title(export):
    text = agenda_text(export.meetings[0], TODAY)
    assert text.split("\n\n") == [
        "Cabinet, 7 November 2026",
        "Item 5: Garden waste charges for 2027.",
        f"Item 6: Property matter in the east of the district. Exempt under paragraph 3 of {SCHEDULE}.",
        f"Item 7: Contract matter: leisure services. Exempt under paragraph 3 of {SCHEDULE}.",
    ]


def test_no_exempt_title_appears_in_any_agenda(export):
    for meeting in export.meetings:
        text = agenda_text(meeting, TODAY)
        for agenda_item in meeting.items:
            if agenda_item.exemption is not None and (
                agenda_item.exemption.until is None or TODAY <= agenda_item.exemption.until
            ):
                assert agenda_item.title not in text
                assert all(paper.title not in text for paper in agenda_item.papers)


def test_an_item_whose_exemption_has_ended_shows_its_title(export):
    assert "Item 5: Enforcement notice: land at Church Street." in agenda_text(export.meetings[1], TODAY)
    later = agenda_text(export.meetings[0], date(2027, 2, 1))
    assert "Item 7: Leisure centre contract extension." in later


# documents_from_export: agendas and papers, with who may see each.


def test_every_meeting_gives_its_agenda_then_its_papers(export):
    assert [d.document_id for d in documents_from_export(export, TODAY)] == [
        "CAB-2026-11-07-AGENDA",
        "CAB-2026-11-07-05",
        "CAB-2026-11-07-06",
        "CAB-2026-11-07-07",
        "PLN-2026-12-03-AGENDA",
        "PLN-2026-12-03-04",
        "PLN-2026-12-03-05",
        "LIC-2026-12-10-AGENDA",
        "LIC-2026-12-10-03",
    ]


def test_meetings_come_in_order_of_date_whatever_the_export_order(export):
    reordered = export.model_copy(update={"meetings": list(reversed(export.meetings))})
    assert documents_from_export(reordered, TODAY) == documents_from_export(export, TODAY)


def test_agendas_are_public_with_the_council_title(export):
    agenda = documents_from_export(export, TODAY)[0]
    assert (agenda.title, agenda.access, agenda.source, agenda.content_type) == (
        "Cabinet agenda, 7 November 2026",
        Access(audience="public"),
        "committee",
        "text/plain",
    )


def test_papers_carry_the_access_of_their_item(export):
    documents = {d.document_id: d for d in documents_from_export(export, TODAY)}
    assert documents["CAB-2026-11-07-05"].access == Access(audience="public")
    assert documents["CAB-2026-11-07-06"].access.allowed == ("committee:cabinet", "service:property")
    assert documents["LIC-2026-12-10-03"].access.allowed == ("committee:licensing", "service:licensing")
    assert documents["PLN-2026-12-03-05"].access == Access(audience="public")


def test_a_withdrawn_paper_is_left_out(export):
    assert "LIC-2026-12-10-04" not in [d.document_id for d in documents_from_export(export, TODAY)]


def test_a_revision_changes_when_an_exemption_ends(export):
    before = {d.document_id: d.revision for d in documents_from_export(export, TODAY)}
    after = {d.document_id: d.revision for d in documents_from_export(export, date(2027, 2, 1))}
    changed = sorted(i for i in before if before[i] != after[i])
    assert changed == ["CAB-2026-11-07-07", "CAB-2026-11-07-AGENDA"]


# exemptions_ending: what the freshness job must act on.


def test_exemptions_ending_gives_the_first_public_day(export):
    assert exemptions_ending(export, TODAY, 30) == [("CAB-2026-11-07-07", date(2027, 2, 1))]


def test_an_exemption_ending_after_the_window_is_not_listed(export):
    assert exemptions_ending(export, TODAY, 26) == []
    assert exemptions_ending(export, TODAY, 27) == [("CAB-2026-11-07-07", date(2027, 2, 1))]


def test_an_exemption_that_has_ended_already_is_not_listed(export):
    assert exemptions_ending(export, date(2027, 2, 1), 30) == []
    assert exemptions_ending(export, date(2026, 12, 20), 1) == [("PLN-2026-12-03-05", date(2026, 12, 21))]


def test_exemptions_are_sorted_by_day_then_id(export):
    assert exemptions_ending(export, date(2026, 12, 1), 90) == [
        ("PLN-2026-12-03-05", date(2026, 12, 21)),
        ("CAB-2026-11-07-07", date(2027, 2, 1)),
    ]


# One id is one document.


def test_an_export_that_reuses_a_paper_id_is_refused(export):
    meetings = export.model_dump(by_alias=True)["meetings"]
    reused = {"id": "CAB-2026-11-07-06", "title": "Redacted", "paragraphs": ["Nothing here."]}
    meetings[1]["items"][0]["papers"].append(reused)
    with pytest.raises(ValidationError, match="ids used more than once: CAB-2026-11-07-06"):
        type(export).model_validate({"_about": export.about, "system": export.system, "meetings": meetings})


def test_a_large_export_is_checked_quickly(export):
    import time

    items = [
        {"number": n, "title": f"Item {n}", "papers": [{"id": f"BIG-{n:05d}", "title": "Paper", "paragraphs": ["x"]}]}
        for n in range(16_000)
    ]
    meetings = [{"id": "BIG-2027-01-01", "committee": "cabinet", "date": "2027-01-01", "items": items}]
    start = time.perf_counter()
    type(export).model_validate({"_about": export.about, "system": export.system, "meetings": meetings})
    assert time.perf_counter() - start < 2.0


class Counted(str):
    """An id that counts how often it is compared for equality, whatever the speed of the computer."""

    comparisons = 0

    def __eq__(self, other):
        Counted.comparisons += 1
        return str.__eq__(self, other)

    __hash__ = str.__hash__


def test_repeated_ids_are_found_without_comparing_every_pair():
    # A scan that compares each id with every other makes about n * n comparisons: 4,000,000 for these 2,000 ids.
    # One pass with a Counter or a set compares only ids whose hashes match, here none.
    ids = [Counted(f"BIG-{n:05d}") for n in range(2_000)] + [Counted("BIG-00007"), Counted("BIG-00042")]
    Counted.comparisons = 0
    assert repeated_ids(ids) == ["BIG-00007", "BIG-00042"]
    assert Counted.comparisons <= len(ids)


def test_the_export_uses_repeated_ids(export, monkeypatch):
    import main

    seen = []
    monkeypatch.setattr(main, "repeated_ids", lambda ids: seen.append(list(ids)) or [])
    type(export).model_validate(export.model_dump(by_alias=True))
    assert seen and "PLN-2026-12-03-AGENDA" in seen[0]


def test_a_paper_with_an_agenda_id_is_refused(export):
    meetings = export.model_dump(by_alias=True)["meetings"]
    meetings[0]["items"][0]["papers"][0]["id"] = "PLN-2026-12-03-AGENDA"
    with pytest.raises(ValidationError, match="PLN-2026-12-03-AGENDA"):
        type(export).model_validate({"_about": export.about, "system": export.system, "meetings": meetings})


# The connector: a whole export each night, turned into changes.


def connector_on(export, days):
    return CommitteeConnector(lambda: export, lambda: days[0])


def test_the_connector_reports_an_ending_exemption_with_no_change_to_the_export(export):
    days = [TODAY]
    connector = connector_on(export, days)
    first = connector.changes(None)
    days[0] = date(2027, 2, 1)
    later = connector.changes(first.cursor)
    assert [(c.kind, c.source_id) for c in later.changes] == [
        ("upsert", "CAB-2026-11-07-07"),
        ("upsert", "CAB-2026-11-07-AGENDA"),
    ]


def test_the_connector_reports_a_withdrawn_paper_as_a_delete(export):
    days = [TODAY]
    first = connector_on(export, days).changes(None)
    meetings = export.model_dump(by_alias=True)["meetings"]
    meetings[0]["items"][0]["papers"][0]["withdrawn"] = True
    changed = type(export).model_validate({"_about": export.about, "system": export.system, "meetings": meetings})
    later = connector_on(changed, days).changes(first.cursor)
    assert [(c.kind, c.source_id) for c in later.changes] == [("delete", "CAB-2026-11-07-05")]


@pytest.mark.parametrize("cursor", ["not-a-cursor-from-this-store", '{"OTHER-STORE-PAPER": "other-revision"}'])
def test_the_connector_refuses_a_foreign_cursor(export, cursor):
    with pytest.raises(ResyncRequired):
        connector_on(export, [TODAY]).changes(cursor)


def test_the_connector_refuses_a_cursor_from_another_committee_system(export):
    cursor = connector_on(export, [TODAY]).changes(None).cursor
    other = export.model_copy(update={"system": "another-council-committees"})
    with pytest.raises(ResyncRequired):
        connector_on(other, [TODAY]).changes(cursor)


def test_the_connector_gives_the_public_agenda_as_content(export):
    content = connector_on(export, [TODAY]).content("CAB-2026-11-07-AGENDA").decode("utf-8")
    assert "Mill Lane" not in content and "Property matter in the east of the district" in content
