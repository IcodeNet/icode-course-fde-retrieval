"""Step 3.1: a connector contract. One interface for every document store, held by a connector over a folder of files.

Run it with `python main.py`: it builds a small folder of invented council documents, syncs it, changes it, syncs
again, and checks the folder connector against the contract.
"""

import base64
import binascii
import hashlib
import json
import tempfile
from pathlib import Path

from connector import Access, Batch, Change, Connector, ResyncRequired, SourceDocument

# A store that takes more pages than this for one full sync is treated as never finishing.
MAX_PAGES = 100
# A cursor that no store would hand out. The contract asks a connector to refuse it with ResyncRequired.
FOREIGN_CURSOR = "not-a-cursor-from-this-store"


def read_document(folder: Path, source_id: str) -> SourceDocument:
    """The document `<source_id>.txt` with its metadata `<source_id>.json`, as a SourceDocument. Given.

    The metadata holds the title, the audience and the allowed groups. The revision is the SHA-256 of the text and of
    the metadata together, so it changes when either changes. The source id is the file name without `.txt`, and it is
    also the council's document id.
    """
    text = (folder / f"{source_id}.txt").read_bytes()
    meta = json.loads((folder / f"{source_id}.json").read_text(encoding="utf-8"))
    access = Access(audience=meta["audience"], allowed=tuple(sorted(set(meta.get("allowed", [])))))
    canonical = json.dumps({"title": meta["title"], "access": access.model_dump(mode="json")}, sort_keys=True)
    revision = hashlib.sha256(text + b"\x00" + canonical.encode("utf-8")).hexdigest()
    return SourceDocument(
        source="folder",
        source_id=source_id,
        document_id=source_id,
        title=meta["title"],
        revision=revision,
        content_type="text/plain",
        access=access,
    )


def folder_id(folder: Path) -> str:
    """A short name for the folder, the same every time: the first 16 hex digits of the SHA-256 of its full path.
    Given."""
    return hashlib.sha256(str(folder.resolve()).encode("utf-8")).hexdigest()[:16]


# What read_document raises for metadata that is not valid JSON or does not fit SourceDocument: json's and pydantic's
# errors are ValueErrors, a missing field is a KeyError, a field of the wrong kind a TypeError.
BAD_METADATA = (ValueError, KeyError, TypeError)


def invalid_metadata(folder: Path) -> list[str]:
    """The source ids whose metadata cannot be read, with the error's class name, for the records manager. Given."""
    found: list[str] = []
    for meta in sorted(folder.glob("*.json")):
        try:
            read_document(folder, meta.stem)
        except FileNotFoundError:
            continue
        except BAD_METADATA as error:
            found.append(f"{meta.stem}: {type(error).__name__}")
    return found


def encode_cursor(folder: Path, state: dict[str, str]) -> str:
    """A cursor that holds the folder's state and which folder gave it out: the URL-safe base64 of the JSON
    {"folder": folder_id(folder), "state": state}, with sorted keys. Given."""
    payload = {"folder": folder_id(folder), "state": state}
    return base64.urlsafe_b64encode(json.dumps(payload, sort_keys=True).encode("utf-8")).decode("ascii")


def decode_cursor(folder: Path, cursor: str) -> dict[str, str]:
    """The state a cursor holds. A cursor that is not one this folder gave out, damaged or from another folder,
    raises ResyncRequired. Given."""
    try:
        payload = json.loads(base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8"))
    except (ValueError, UnicodeError, binascii.Error):
        raise ResyncRequired("the cursor is not one this folder gave out") from None
    state = payload.get("state") if isinstance(payload, dict) else None
    if (
        not isinstance(payload, dict)
        or payload.get("folder") != folder_id(folder)
        or not isinstance(state, dict)
        or not all(isinstance(k, str) and isinstance(v, str) for k, v in state.items())
    ):
        raise ResyncRequired("the cursor is not one this folder gave out")
    return state


def snapshot(folder: Path) -> dict[str, SourceDocument]:
    """The folder's documents now, read once each: {source_id: read_document(folder, source_id)} for every `<id>.txt`
    that has its metadata file `<id>.json`, in order of source id.

    A text file without its metadata is left out: with no metadata nobody knows who may see it, so the connector
    never delivers it (deny by default). A metadata file without its text is left out too. So is a document whose
    metadata cannot be read or is not valid (read_document raises one of BAD_METADATA): one bad file never stops the
    others, and invalid_metadata reports it.
    """
    documents: dict[str, SourceDocument] = {}
    for text in sorted(folder.glob("*.txt")):
        source_id = text.stem
        if (folder / f"{source_id}.json").is_file():
            try:
                documents[source_id] = read_document(folder, source_id)
            except BAD_METADATA:
                continue
    return documents


def changes_since(folder: Path, cursor: str | None) -> Batch:
    """What changed in the folder since `cursor`, in one page (`more` is False).

    With no cursor, every document is new. Otherwise the cursor holds the state that the last call returned
    (decode_cursor). The folder is read once (snapshot), and the upserts and the new cursor both come from that one
    read, so a file that changes meanwhile can never leave the cursor out of step with what was delivered. An upsert
    for every source id whose revision is new or different, with its document; a delete for every source id that the
    old state has and the folder no longer has. Upserts first, then deletes, each sorted by source id. The new cursor
    is encode_cursor(folder, {source_id: revision} of the documents read).
    """
    old = {} if cursor is None else decode_cursor(folder, cursor)
    now = snapshot(folder)
    upserts = [
        Change(kind="upsert", source_id=sid, document=doc)
        for sid, doc in sorted(now.items())
        if old.get(sid) != doc.revision
    ]
    deletes = [Change(kind="delete", source_id=sid) for sid in sorted(set(old) - set(now))]
    state = {sid: doc.revision for sid, doc in now.items()}
    return Batch(changes=(*upserts, *deletes), cursor=encode_cursor(folder, state), more=False)


class FolderConnector:
    """A connector over a folder of files, through snapshot and changes_since. Given."""

    name = "folder"

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def changes(self, cursor: str | None) -> Batch:
        return changes_since(self.folder, cursor)

    def content(self, source_id: str) -> bytes:
        return (self.folder / f"{source_id}.txt").read_bytes()


def present(changes: list[Change]) -> set[str]:
    """The source ids whose last change in `changes` is an upsert: the documents a sync leaves in place. Given."""
    last = {change.source_id: change.kind for change in changes}
    return {source_id for source_id, kind in last.items() if kind == "upsert"}


def contract_problems(connector: Connector, max_pages: int = MAX_PAGES) -> list[str]:
    """Run a connector through the contract, against a store that does not change meanwhile, and return the problems
    found, in the order below. An empty list means the connector keeps the contract.

    1. A full sync, changes(None) and then each page's cursor while `more` is True, ends within `max_pages` pages.
       Otherwise return only ["the full sync does not end within <max_pages> pages"].
    2. Every change's source_id is its document's source_id: "<source_id>: the change carries <document's id>".
    3. The content of every item whose last change in the sync is an upsert can be read and is not empty:
       "<source_id>: content cannot be read (<the exception's class name>)" or "<source_id>: content is empty". The
       same source id can appear more than once in a sync, and the last occurrence counts: an item upserted and then
       deleted is not read. Each id is checked once, in the order of its first appearance.
    4. Asking again with the last page's cursor gives no changes: "the last cursor gives <n> changes again".
    5. A second full sync ends within `max_pages` pages too ("the second full sync does not end within <max_pages>
       pages") and gives the same documents ("a second full sync gives other documents"): the same source ids whose
       last change is an upsert (present). An item upserted and then deleted within a sync is not a document.
    6. A cursor from elsewhere (FOREIGN_CURSOR) raises ResyncRequired: "a foreign cursor gives changes" when it
       returns, "a foreign cursor raises <class name>" when it raises something else.
    """
    pages: list[Batch] = []
    cursor: str | None = None
    for _ in range(max_pages):
        page = connector.changes(cursor)
        pages.append(page)
        cursor = page.cursor
        if not page.more:
            break
    else:
        return [f"the full sync does not end within {max_pages} pages"]
    changes = [change for page in pages for change in page.changes]
    problems: list[str] = []
    for change in changes:
        if change.document is not None and change.document.source_id != change.source_id:
            problems.append(f"{change.source_id}: the change carries {change.document.source_id}")
    last = {change.source_id: change.kind for change in changes}
    for source_id in dict.fromkeys(c.source_id for c in changes if last[c.source_id] == "upsert"):
        try:
            data = connector.content(source_id)
        except Exception as error:  # the contract reports any failure to read, whatever its kind
            problems.append(f"{source_id}: content cannot be read ({type(error).__name__})")
            continue
        if not data:
            problems.append(f"{source_id}: content is empty")
    again = connector.changes(pages[-1].cursor)
    if again.changes:
        problems.append(f"the last cursor gives {len(again.changes)} changes again")
    second: list[Change] = []
    cursor = None
    for _ in range(max_pages):
        page = connector.changes(cursor)
        second.extend(page.changes)
        cursor = page.cursor
        if not page.more:
            if present(second) != present(changes):
                problems.append("a second full sync gives other documents")
            break
    else:
        problems.append(f"the second full sync does not end within {max_pages} pages")
    try:
        connector.changes(FOREIGN_CURSOR)
        problems.append("a foreign cursor gives changes")
    except ResyncRequired:
        pass
    except Exception as error:  # anything but ResyncRequired breaks the contract
        problems.append(f"a foreign cursor raises {type(error).__name__}")
    return problems


def write_example(folder: Path, source_id: str, title: str, audience: str, allowed: list[str], text: str) -> None:
    """Write one invented document and its metadata into `folder`. Given."""
    (folder / f"{source_id}.txt").write_text(text, encoding="utf-8")
    meta = {"_about": "Invented for the course.", "title": title, "audience": audience, "allowed": allowed}
    (folder / f"{source_id}.json").write_text(json.dumps(meta), encoding="utf-8")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        write_example(folder, "POL-WST-002", "Garden waste collection policy", "public", [], "Collected fortnightly.")
        write_example(folder, "HR-POL-021", "Lone working procedure", "officers", [], "Log every lone visit.")
        first = changes_since(folder, None)
        print("First sync:", [(c.kind, c.source_id) for c in first.changes])
        write_example(folder, "HR-POL-021", "Lone working procedure", "restricted", ["service:housing"], "Log it.")
        (folder / "POL-WST-002.txt").unlink()
        (folder / "POL-WST-002.json").unlink()
        later = changes_since(folder, first.cursor)
        print("Later sync:", [(c.kind, c.source_id) for c in later.changes])
        print("Contract problems:", contract_problems(FolderConnector(folder)) or "none")
