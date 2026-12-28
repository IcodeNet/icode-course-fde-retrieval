"""Step 4.2: deletes and permission changes first. A withdrawn paper leaves search, and a narrowed audience takes
effect, before any new words are embedded.

Run it with `python main.py`: it loads three council documents, then applies a batch of changes in which the content
load of one document fails, and shows what each person can find.
"""

import hashlib
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime

import numpy as np
from connector import Access, Audience, Change, SourceDocument
from database import Connection, fresh_schema, pglite
from pydantic import BaseModel, ConfigDict
from store import MODEL, Embedder, Passage, create_store, search

Embed = Callable[[Sequence[str]], list[np.ndarray]]
# What a content load needs from the connector: the version's publication date and its paragraphs (step 3.4).
LoadContent = Callable[[SourceDocument], tuple[date, list[Passage]]]


class Stored(BaseModel):
    """What the index holds for a document from a store: its id, access and the store's revision last applied."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    document_id: str
    access: Access
    revision: str | None
    withdrawn: bool


class Report(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    done: tuple[str, ...]
    failed: tuple[str, ...]


def stored_state(conn: Connection, source: str, source_id: str) -> Stored | None:
    """The index's row for an item of a store, or None when the index has never had it. Given."""
    row = conn.execute(
        "SELECT id, audience, allowed, revision, withdrawn_at IS NOT NULL FROM documents "
        "WHERE source = %s AND source_id = %s",
        (source, source_id),
    ).fetchone()
    if row is None:
        return None
    document_id, audience, allowed, revision, withdrawn = row
    return Stored(
        document_id=document_id,
        access=Access(audience=audience, allowed=tuple(sorted(allowed))),
        revision=revision,
        withdrawn=withdrawn,
    )


def store_content(
    conn: Connection, doc: SourceDocument, published_on: date, passages: Sequence[Passage], embed: Embed
) -> None:
    """Step 4.1's store_version, given, for one delivered document: in one transaction, insert or update the document
    row (title, access, revision, no longer withdrawn), store the new version with only changed paragraphs embedded,
    and make it current."""
    with conn.transaction():
        conn.execute(
            "INSERT INTO documents (id, title, audience, allowed, source, source_id, revision) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO UPDATE SET title = excluded.title, "
            "audience = excluded.audience, allowed = excluded.allowed, revision = excluded.revision, "
            "withdrawn_at = NULL",
            (
                doc.document_id,
                doc.title,
                doc.access.audience,
                list(doc.access.allowed),
                doc.source,
                doc.source_id,
                doc.revision,
            ),
        )
        current = conn.execute(
            "SELECT p.anchor, p.body_hash FROM passages p JOIN documents d ON d.id = p.document_id "
            "AND d.current_version = p.version WHERE d.id = %s",
            (doc.document_id,),
        ).fetchall()
        hashes = {str(a): str(h) for a, h in current}
        row = conn.execute(
            "SELECT coalesce(max(version), 0) + 1, (SELECT current_version FROM documents WHERE id = %s) "
            "FROM document_versions WHERE document_id = %s",
            (doc.document_id, doc.document_id),
        ).fetchone()
        assert row is not None
        version, old = int(row[0]), row[1]
        texts = {p.anchor: " ".join(p.text.split()) for p in passages}
        digest = {a: hashlib.sha256(t.encode("utf-8")).hexdigest() for a, t in texts.items()}
        conn.execute("INSERT INTO document_versions VALUES (%s, %s, %s)", (doc.document_id, version, published_on))
        with conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO passages VALUES (%s, %s, %s, %s, %s, %s)",
                [
                    (doc.document_id, version, p.anchor, i, texts[p.anchor], digest[p.anchor])
                    for i, p in enumerate(passages, start=1)
                ],
            )
        reuse = [a for a in texts if hashes.get(a) == digest[a]]
        fresh = [a for a in texts if hashes.get(a) != digest[a]]
        if reuse and old is not None:
            conn.execute(
                "INSERT INTO passage_embeddings SELECT document_id, %s, anchor, model, embedding FROM "
                "passage_embeddings WHERE document_id = %s AND version = %s AND model = %s AND anchor = ANY(%s)",
                (version, doc.document_id, old, MODEL, reuse),
            )
        if fresh:
            vectors = embed([texts[a] for a in fresh])
            with conn.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO passage_embeddings VALUES (%s, %s, %s, %s, %s)",
                    [(doc.document_id, version, a, MODEL, v) for a, v in zip(fresh, vectors, strict=True)],
                )
        conn.execute("UPDATE documents SET current_version = %s WHERE id = %s", (version, doc.document_id))


def steps_for(change: Change, stored: Stored | None) -> list[str]:
    """What applying one change takes, in the order it is applied: some of "delete", "permissions" and "content".

    - A delete: ["delete"] when the index holds the document and it is not withdrawn already; otherwise [] (a repeated
      delete, or a delete of something never indexed, changes nothing).
    - An upsert of a document the index has never had: ["content"]. Its access goes in with its content, so it is
      never searchable without it.
    - An upsert of a document the index has: "permissions" when its access differs from the stored access, then
      "content" when its revision differs from the stored revision or the document is withdrawn. Nothing when both are
      the same: a repeated delivery changes nothing.
    """
    if change.kind == "delete":
        return ["delete"] if stored is not None and not stored.withdrawn else []
    assert change.document is not None
    if stored is None:
        return ["content"]
    steps = []
    if change.document.access != stored.access:
        steps.append("permissions")
    if change.document.revision != stored.revision or stored.withdrawn:
        steps.append("content")
    return steps


def apply_delete(conn: Connection, source: str, source_id: str, now: datetime) -> None:
    """Withdraw the document: no current version, and the time it was withdrawn, in one statement. Its row, versions
    and passages stay, as a tombstone: the record of what was published and when it left. Search joins on the current
    version, so the document is gone from search the moment this commits."""
    conn.execute(
        "UPDATE documents SET current_version = NULL, withdrawn_at = %s WHERE source = %s AND source_id = %s",
        (now, source, source_id),
    )


def apply_permissions(conn: Connection, source: str, source_id: str, access: Access) -> None:
    """Set the document's audience and allowed groups to `access`, in one statement, without touching its content."""
    conn.execute(
        "UPDATE documents SET audience = %s, allowed = %s WHERE source = %s AND source_id = %s",
        (access.audience, list(access.allowed), source, source_id),
    )


def apply_changes(
    conn: Connection, source: str, changes: Sequence[Change], load_content: LoadContent, embed: Embed, now: datetime
) -> Report:
    """Apply a batch of changes from one store, the urgent ones first.

    Work out every change's steps (steps_for, against the index as it is before the batch). Then, in three passes:
    1. every delete (apply_delete);
    2. every permission change (apply_permissions);
    3. every content change: load_content(document), then store_content.
    Each pass keeps the order of `changes`, and each step commits on its own, so a failure later in the batch never
    undoes a delete or a permission change already applied. A content step that raises is recorded in `failed` as
    "<document id>: <the exception's class name>", and the batch goes on. `done` records each step applied as
    "<step> <document id>" (the source id for a delete of a document the index has under that id).
    """
    plans = []
    for change in changes:
        stored = stored_state(conn, source, change.source_id)
        plans.append((change, stored, steps_for(change, stored)))
    done: list[str] = []
    failed: list[str] = []
    for change, stored, steps in plans:
        if "delete" in steps and stored is not None:
            apply_delete(conn, source, change.source_id, now)
            done.append(f"delete {stored.document_id}")
    for change, _, steps in plans:
        if "permissions" in steps and change.document is not None:
            apply_permissions(conn, source, change.source_id, change.document.access)
            done.append(f"permissions {change.document.document_id}")
    for change, _, steps in plans:
        if "content" in steps and change.document is not None:
            try:
                published_on, passages = load_content(change.document)
                store_content(conn, change.document, published_on, passages, embed)
            except Exception as error:  # one bad document never stops the rest of the batch
                failed.append(f"{change.document.document_id}: {type(error).__name__}")
                continue
            done.append(f"content {change.document.document_id}")
    return Report(done=tuple(done), failed=tuple(failed))


def document(
    document_id: str, revision: str, audience: Audience = "public", allowed: tuple[str, ...] = ()
) -> SourceDocument:
    """An invented delivery from the folder connector. Given."""
    return SourceDocument(
        source="folder",
        source_id=document_id,
        document_id=document_id,
        title=f"Invented paper {document_id}",
        revision=revision,
        content_type="text/plain",
        access=Access(audience=audience, allowed=allowed),
    )


# The words of each invented paper, by document id and revision.
WORDS = {
    ("POL-WST-002", "1"): "Garden waste is collected every two weeks from March to November.",
    ("POL-WST-002", "2"): "Garden waste is collected every two weeks from February to December.",
    ("NOT-DEPOT-001", "1"): "The Mill Lane depot site is to be sold to the highest bidder.",
    ("NOT-DEPOT-001", "2"): "The Mill Lane depot site is to be sold to the highest bidder.",
    ("CAB-2026-11-07-06", "1"): "Cabinet is asked to agree the sale of the Mill Lane depot site.",
}


def load_words(doc: SourceDocument) -> tuple[date, list[Passage]]:
    """The invented connector's content: one paragraph per paper. Given."""
    return date(2026, 12, 1), [Passage(anchor="p1", text=WORDS[(doc.document_id, doc.revision)])]


def upsert(doc: SourceDocument) -> Change:
    return Change(kind="upsert", source_id=doc.source_id, document=doc)


FIRST = [
    upsert(document("POL-WST-002", "1")),
    upsert(document("NOT-DEPOT-001", "1")),
    upsert(document("CAB-2026-11-07-06", "1", "restricted", ("committee:cabinet", "service:property"))),
]
# The next sync: new words for the garden waste policy, a depot notice published by mistake and now restricted to the
# property service, and the Cabinet paper withdrawn.
NEXT = [
    upsert(document("POL-WST-002", "2")),
    upsert(document("NOT-DEPOT-001", "2", "restricted", ("service:property",))),
    Change(kind="delete", source_id="CAB-2026-11-07-06"),
]


if __name__ == "__main__":
    with pglite() as url, fresh_schema(url) as conn:
        create_store(conn)
        model = Embedder()
        print(
            "First load:",
            apply_changes(conn, "folder", FIRST, load_words, model, datetime(2026, 12, 1, 9, tzinfo=UTC)).done,
        )

        def slow(doc: SourceDocument) -> tuple[date, list[Passage]]:
            if doc.document_id == "POL-WST-002":
                raise TimeoutError("the policy library did not answer")
            return load_words(doc)

        report = apply_changes(conn, "folder", NEXT, slow, model, datetime(2026, 12, 2, 9, tzinfo=UTC))
        print("Next sync:", report.done, "failed:", report.failed)
        print("A resident asks about the depot:", search(conn, [], "is the mill lane depot being sold", 3))
