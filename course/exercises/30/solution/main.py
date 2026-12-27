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


def encode_cursor(state: dict[str, str]) -> str:
    """A cursor that holds the folder's state: the URL-safe base64 of its JSON, with sorted keys. Given."""
    return base64.urlsafe_b64encode(json.dumps(state, sort_keys=True).encode("utf-8")).decode("ascii")


def decode_cursor(cursor: str) -> dict[str, str]:
    """The state a cursor holds. A cursor that is not one of ours raises ResyncRequired. Given."""
    try:
        state = json.loads(base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8"))
    except (ValueError, UnicodeError, binascii.Error):
        raise ResyncRequired("the cursor is not one this folder gave out") from None
    if not isinstance(state, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in state.items()):
        raise ResyncRequired("the cursor is not one this folder gave out")
    return state


def snapshot(folder: Path) -> dict[str, str]:
    """The folder's state now: {source_id: revision} for every `<id>.txt` that has its metadata file `<id>.json`.

    A text file without its metadata is left out: with no metadata nobody knows who may see it, so the connector
    never delivers it (deny by default). A metadata file without its text is left out too. The revision is
    read_document's.
    """
    state: dict[str, str] = {}
    for text in sorted(folder.glob("*.txt")):
        source_id = text.stem
        if (folder / f"{source_id}.json").is_file():
            state[source_id] = read_document(folder, source_id).revision
    return state


def changes_since(folder: Path, cursor: str | None) -> Batch:
    """What changed in the folder since `cursor`, in one page (`more` is False).

    With no cursor, every document is new. Otherwise the cursor holds the state that the last call returned
    (decode_cursor). An upsert for every source id whose revision is new or different, with its document as it is now;
    a delete for every source id that the old state has and the folder no longer has. Upserts first, then deletes,
    each sorted by source id. The new cursor is encode_cursor(the state now).
    """
    old = {} if cursor is None else decode_cursor(cursor)
    now = snapshot(folder)
    upserts = [
        Change(kind="upsert", source_id=sid, document=read_document(folder, sid))
        for sid in sorted(now)
        if old.get(sid) != now[sid]
    ]
    deletes = [Change(kind="delete", source_id=sid) for sid in sorted(set(old) - set(now))]
    return Batch(changes=(*upserts, *deletes), cursor=encode_cursor(now), more=False)


class FolderConnector:
    """A connector over a folder of files, through snapshot and changes_since. Given."""

    name = "folder"

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def changes(self, cursor: str | None) -> Batch:
        return changes_since(self.folder, cursor)

    def content(self, source_id: str) -> bytes:
        return (self.folder / f"{source_id}.txt").read_bytes()


def contract_problems(connector: Connector, max_pages: int = MAX_PAGES) -> list[str]:
    """Run a connector through the contract, against a store that does not change meanwhile, and return the problems
    found, in the order below. An empty list means the connector keeps the contract.

    1. A full sync, changes(None) and then each page's cursor while `more` is True, ends within `max_pages` pages.
       Otherwise return only ["the full sync does not end within <max_pages> pages"].
    2. Every change's source_id is its document's source_id: "<source_id>: the change carries <document's id>".
    3. Every upsert's content can be read and is not empty: "<source_id>: content cannot be read (<the exception's
       class name>)" or "<source_id>: content is empty". The same source id can appear more than once in a sync (the
       last occurrence counts), and each id is checked once, in the order of its first appearance.
    4. Asking again with the last page's cursor gives no changes: "the last cursor gives <n> changes again".
    5. A second full sync gives the same source ids: "a second full sync gives other documents".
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
    for source_id in dict.fromkeys(c.source_id for c in changes if c.kind == "upsert"):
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
            break
    if {c.source_id for c in second} != {c.source_id for c in changes}:
        problems.append("a second full sync gives other documents")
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
