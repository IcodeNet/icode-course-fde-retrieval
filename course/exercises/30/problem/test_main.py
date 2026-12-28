"""Tests for step 3.1. Folders of invented files in pytest's tmp_path, and small fake connectors; no network."""

import json

import pytest
from connector import Access, Batch, Change, ResyncRequired, SourceDocument

from main import (
    FOREIGN_CURSOR,
    FolderConnector,
    changes_since,
    contract_problems,
    decode_cursor,
    invalid_metadata,
    read_document,
    snapshot,
    write_example,
)


@pytest.fixture
def folder(tmp_path):
    write_example(tmp_path, "POL-WST-002", "Garden waste collection policy", "public", [], "Collected fortnightly.")
    write_example(tmp_path, "HR-POL-021", "Lone working procedure", "officers", [], "Log every lone visit.")
    write_example(tmp_path, "DRAFT-PKG-001", "Draft parking policy", "restricted", ["team:policy"], "Station Road.")
    return tmp_path


def kinds(batch):
    return [(change.kind, change.source_id) for change in batch.changes]


# snapshot: the folder's state, and nothing delivered without metadata.


def test_snapshot_reads_every_document_with_its_metadata(folder):
    documents = snapshot(folder)
    assert list(documents) == ["DRAFT-PKG-001", "HR-POL-021", "POL-WST-002"]
    assert documents["HR-POL-021"] == read_document(folder, "HR-POL-021")


def test_a_text_without_metadata_is_never_delivered(folder):
    (folder / "CAB-2026-PROP-001.txt").write_text("The depot is to be sold.", encoding="utf-8")
    (folder / "ORPHAN-001.json").write_text(json.dumps({"title": "x", "audience": "public"}), encoding="utf-8")
    assert "CAB-2026-PROP-001" not in snapshot(folder)
    assert "ORPHAN-001" not in snapshot(folder)
    assert "CAB-2026-PROP-001" not in [c.source_id for c in changes_since(folder, None).changes]


def test_one_bad_metadata_file_never_stops_the_others(folder):
    write_example(folder, "A-1", "A notice", "everyone", [], "Invented words.")
    (folder / "B-1.txt").write_text("More invented words.", encoding="utf-8")
    (folder / "B-1.json").write_text("{not json", encoding="utf-8")
    try:
        documents = snapshot(folder)
    except Exception as error:  # the test reports a crash as a failed check
        pytest.fail(f"one bad metadata file stopped the snapshot: {type(error).__name__}")
    assert "A-1" not in documents and "B-1" not in documents and "POL-WST-002" in documents
    assert invalid_metadata(folder) == ["A-1: ValidationError", "B-1: JSONDecodeError"]


def test_the_revision_changes_with_the_text_and_with_the_access(folder):
    before = {sid: doc.revision for sid, doc in snapshot(folder).items()}
    write_example(folder, "HR-POL-021", "Lone working procedure", "officers", [], "Log every lone visit today.")
    after_text = {sid: doc.revision for sid, doc in snapshot(folder).items()}
    write_example(
        folder, "HR-POL-021", "Lone working procedure", "restricted", ["service:housing"], "Log every lone visit today."
    )
    after_access = {sid: doc.revision for sid, doc in snapshot(folder).items()}
    assert len({before["HR-POL-021"], after_text["HR-POL-021"], after_access["HR-POL-021"]}) == 3
    assert before["POL-WST-002"] == after_access["POL-WST-002"]


# changes_since: a full sync, then only what changed.


def test_a_full_sync_delivers_every_document_with_its_access(folder):
    batch = changes_since(folder, None)
    assert kinds(batch) == [("upsert", "DRAFT-PKG-001"), ("upsert", "HR-POL-021"), ("upsert", "POL-WST-002")]
    assert batch.more is False
    draft = batch.changes[0].document
    assert draft is not None and draft.access == Access(audience="restricted", allowed=("team:policy",))


def test_nothing_changed_gives_no_changes(folder):
    first = changes_since(folder, None)
    assert changes_since(folder, first.cursor).changes == ()


def test_a_changed_a_new_and_a_deleted_document(folder):
    first = changes_since(folder, None)
    write_example(folder, "HR-POL-021", "Lone working procedure", "officers", [], "Log every lone visit today.")
    write_example(folder, "POL-HSG-014", "Housing allocations policy", "public", [], "Three years.")
    (folder / "POL-WST-002.txt").unlink()
    later = changes_since(folder, first.cursor)
    assert kinds(later) == [("upsert", "HR-POL-021"), ("upsert", "POL-HSG-014"), ("delete", "POL-WST-002")]
    assert later.changes[2].document is None


def test_a_permission_change_alone_is_a_change(folder):
    first = changes_since(folder, None)
    write_example(
        folder, "HR-POL-021", "Lone working procedure", "restricted", ["service:housing"], "Log every lone visit."
    )
    later = changes_since(folder, first.cursor)
    assert kinds(later) == [("upsert", "HR-POL-021")]
    document = later.changes[0].document
    assert document is not None and document.access == Access(audience="restricted", allowed=("service:housing",))


def test_removing_the_metadata_deletes_the_document(folder):
    first = changes_since(folder, None)
    (folder / "DRAFT-PKG-001.json").unlink()
    assert kinds(changes_since(folder, first.cursor)) == [("delete", "DRAFT-PKG-001")]


def test_the_cursor_holds_the_state_now(folder):
    first = changes_since(folder, None)
    assert decode_cursor(folder, first.cursor) == {sid: doc.revision for sid, doc in snapshot(folder).items()}


def test_a_cursor_from_another_folder_asks_for_a_resync(folder, tmp_path_factory):
    other = tmp_path_factory.mktemp("other")
    cursor = changes_since(folder, None).cursor
    with pytest.raises(ResyncRequired):
        changes_since(other, cursor)


def test_the_upserts_and_the_cursor_come_from_one_read(folder, monkeypatch):
    import main

    reads = []
    real = main.read_document

    def counted(folder, source_id):
        reads.append(source_id)
        return real(folder, source_id)

    monkeypatch.setattr(main, "read_document", counted)
    changes_since(folder, None)
    assert sorted(reads) == ["DRAFT-PKG-001", "HR-POL-021", "POL-WST-002"]


def test_an_old_cursor_gives_the_same_changes_again(folder):
    first = changes_since(folder, None)
    write_example(folder, "POL-HSG-014", "Housing allocations policy", "public", [], "Three years.")
    assert kinds(changes_since(folder, first.cursor)) == kinds(changes_since(folder, first.cursor))


@pytest.mark.parametrize("cursor", [FOREIGN_CURSOR, "", "bnVsbA==", "WzFd"])
def test_a_cursor_from_elsewhere_asks_for_a_resync(folder, cursor):
    with pytest.raises(ResyncRequired):
        changes_since(folder, cursor)


# contract_problems: the folder connector keeps the contract, and each broken connector is caught.


def test_the_folder_connector_keeps_the_contract(folder):
    assert contract_problems(FolderConnector(folder)) == []


def test_an_empty_folder_keeps_the_contract(tmp_path):
    assert contract_problems(FolderConnector(tmp_path)) == []


def document(source_id):
    return SourceDocument(
        source="fake",
        source_id=source_id,
        document_id=source_id,
        title="An invented document",
        revision="1",
        content_type="text/plain",
        access=Access(audience="public"),
    )


class Fake:
    """A connector with two pages, A then B; each argument breaks one part of the contract."""

    name = "fake"

    def __init__(
        self, endless=False, wrong_id=False, unreadable=None, repeats=False, foreign=None, drifts=False, gone=False
    ):
        self.endless, self.wrong_id, self.unreadable = endless, wrong_id, unreadable
        self.repeats, self.foreign, self.drifts, self.gone = repeats, foreign, drifts, gone
        self.full_syncs = 0

    def changes(self, cursor):
        if cursor is None:
            self.full_syncs += 1
            ids = ["A", "C"] if self.drifts and self.full_syncs > 1 else ["A"]
            changes = tuple(self.upsert(i) for i in ids)
            if self.gone:
                changes = (*changes, self.upsert("G"), Change(kind="delete", source_id="G"))
            return Batch(changes=changes, cursor="page-2", more=True)
        endless = self.endless is True or (self.endless == "second" and self.full_syncs > 1)
        if cursor == "page-2" or (endless and cursor.startswith("page")):
            more = endless
            return Batch(changes=(self.upsert("B"), self.upsert("A")), cursor="page-3" if more else "end", more=more)
        if cursor == "end":
            return Batch(changes=(self.upsert("A"),) if self.repeats else (), cursor="end", more=False)
        if self.foreign == "accepts":
            return self.changes(None)
        if self.foreign == "crashes":
            raise KeyError(cursor)
        raise ResyncRequired(cursor)

    def upsert(self, source_id):
        carried = document("Z" if self.wrong_id and source_id == "B" else source_id)
        return Change(kind="upsert", source_id=source_id, document=carried)

    def content(self, source_id):
        if source_id == "G":
            raise FileNotFoundError(source_id)
        if self.unreadable == "raises" and source_id == "B":
            raise FileNotFoundError(source_id)
        if self.unreadable == "empty" and source_id == "B":
            return b""
        return b"Some invented text."


def test_a_well_behaved_fake_keeps_the_contract():
    assert contract_problems(Fake()) == []


def test_a_sync_that_never_ends_is_caught_and_stops_there():
    assert contract_problems(Fake(endless=True), max_pages=5) == ["the full sync does not end within 5 pages"]


def test_a_second_full_sync_that_never_ends_is_caught():
    assert contract_problems(Fake(endless="second"), max_pages=3) == [
        "the second full sync does not end within 3 pages"
    ]


def test_an_item_upserted_then_deleted_in_the_sync_is_not_read():
    assert contract_problems(Fake(gone=True)) == []


class Twice:
    """A connector whose first and second full syncs give the changes it is given, each in one page."""

    name = "twice"

    def __init__(self, first, second):
        self.syncs = [first, second]
        self.full_syncs = 0

    def changes(self, cursor):
        if cursor is None:
            self.full_syncs += 1
            changes = self.syncs[min(self.full_syncs, 2) - 1]
            return Batch(changes=tuple(changes), cursor=f"end-{self.full_syncs}", more=False)
        if cursor.startswith("end-"):
            return Batch(changes=(), cursor=cursor, more=False)
        raise ResyncRequired(cursor)

    def content(self, source_id):
        return b"Some invented text."


def up(source_id):
    return Change(kind="upsert", source_id=source_id, document=document(source_id))


def test_two_full_syncs_that_leave_the_same_documents_match():
    first = [up("A"), up("G"), Change(kind="delete", source_id="G")]
    assert contract_problems(Twice(first, [up("A")])) == []


def test_a_document_deleted_in_the_second_full_sync_is_a_difference():
    second = [Change(kind="delete", source_id="A")]
    assert contract_problems(Twice([up("A")], second)) == ["a second full sync gives other documents"]


def test_a_change_that_carries_another_document_is_caught():
    assert contract_problems(Fake(wrong_id=True)) == ["B: the change carries Z"]


def test_content_that_cannot_be_read_is_caught():
    assert contract_problems(Fake(unreadable="raises")) == ["B: content cannot be read (FileNotFoundError)"]


def test_empty_content_is_caught_once_for_an_id_seen_twice():
    assert contract_problems(Fake(unreadable="empty")) == ["B: content is empty"]


def test_a_last_cursor_that_gives_changes_again_is_caught():
    assert contract_problems(Fake(repeats=True)) == ["the last cursor gives 1 changes again"]


def test_a_full_sync_that_differs_the_second_time_is_caught():
    assert contract_problems(Fake(drifts=True)) == ["a second full sync gives other documents"]


def test_a_foreign_cursor_that_is_accepted_is_caught():
    assert contract_problems(Fake(foreign="accepts")) == ["a foreign cursor gives changes"]


def test_a_foreign_cursor_that_crashes_is_caught():
    assert contract_problems(Fake(foreign="crashes")) == ["a foreign cursor raises KeyError"]


def test_problems_come_in_the_order_of_the_contract():
    found = contract_problems(Fake(wrong_id=True, unreadable="empty", repeats=True, foreign="accepts"))
    assert found == [
        "B: the change carries Z",
        "B: content is empty",
        "the last cursor gives 1 changes again",
        "a foreign cursor gives changes",
    ]
