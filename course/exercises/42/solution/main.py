"""Step 4.2: deletes and narrowed audiences first. A withdrawn paper leaves search, and a narrowed audience takes
effect, before any new words are embedded; a widened audience waits for the words it is for. Each page of changes is
recorded with its cursor in one transaction, so nothing is lost, and a full sync withdraws what the store no longer
has.

Run it with `python main.py`: it loads three council documents, then applies a batch of changes in which the content
load of one document fails, and shows what each person can find.
"""

import hashlib
import secrets
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime

import numpy as np
from connector import Access, Audience, Change, SourceDocument
from database import Connection, fresh_schema, pglite
from pydantic import BaseModel, ConfigDict
from store import MODEL, Embedder, Passage, create_store, search

Embed = Callable[[Sequence[str]], list[np.ndarray]]
# What a content load needs from the connector: the version's publication date and its paragraphs (step 3.4).
LoadContent = Callable[[SourceDocument], "Fetched"]


class Stored(BaseModel):
    """What the index holds for a document from a store: its id, access and the store's revision last applied."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    document_id: str
    access: Access
    revision: str | None
    withdrawn: bool


SYNC_SQL = """
-- The cursor each store gave out last, saved in the same transaction as the changes it follows.
CREATE TABLE sync_state (
    source text PRIMARY KEY,
    cursor text NOT NULL
);
-- Content changes still owed to the index: recorded with the page, done one at a time, and kept until they succeed.
-- The token is new each time the row is written, so a load can tell whether what it loaded is still what is owed.
CREATE TABLE pending_content (
    source text NOT NULL,
    source_id text NOT NULL,
    document jsonb NOT NULL,
    token text NOT NULL,
    PRIMARY KEY (source, source_id)
);
"""
# Who sees more, from fewer to more: an audience may only narrow along this order.
WIDTH = {"restricted": 0, "officers": 1, "public": 2}


class Fetched(BaseModel):
    """What a content load brought: the version's publication date, its paragraphs (step 3.4), and the revision and
    access of the item the store actually returned, which may be newer than the change being applied."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    published_on: date
    passages: list[Passage]
    revision: str
    access: Access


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


def lock_source(conn: Connection, source: str) -> None:
    """Take the source's lock until the end of the transaction: `pg_advisory_xact_lock`, a lock on a number that
    PostgreSQL holds for us, here the hash of the source's name. Given. Every transaction that reads or clears what
    is owed for a source takes it first, so two calls of apply_changes for one source take turns there."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (source,))


def new_token() -> str:
    """A new random value for a row of pending_content. Given."""
    return secrets.token_hex(8)


class DocumentIdTaken(ValueError):
    """Another store already has a document with this id: two stores never share one document id."""


def current_hashes(conn: Connection, document_id: str) -> dict[str, str]:
    """The current version's paragraphs that have a vector of MODEL: anchor to body_hash. Given."""
    rows = conn.execute(
        "SELECT p.anchor, p.body_hash FROM passages p JOIN documents d ON d.id = p.document_id "
        "AND d.current_version = p.version JOIN passage_embeddings e ON (e.document_id, e.version, e.anchor) "
        "= (p.document_id, p.version, p.anchor) AND e.model = %s WHERE d.id = %s",
        (MODEL, document_id),
    ).fetchall()
    return {str(a): str(h) for a, h in rows}


def store_content(
    conn: Connection, doc: SourceDocument, published_on: date, passages: Sequence[Passage], embed: Embed, token: str
) -> bool:
    """Step 4.1's store_version, given, for one owed document, loaded from its pending_content row with `token`.

    First, with no transaction open and no lock held, the paragraphs whose hash the current version does not have
    are sent to `embed`: a slow model never holds up a delete or a permission change of the same source.
    Then one transaction: take the source's lock, then lock the document's row, so that two writers of one document
    take turns and never pair one version's words with another's vectors. Check that the owed row is still there
    with the same revision and token, and that the current version's hashes are those the embedding was planned
    against: if a withdrawal, a newer change or another version came meanwhile, store nothing and return False.
    When the document id is already another store's item, raise DocumentIdTaken and store nothing: checked under the
    row lock, and read after the version check's hashes, so that an id another store published while the words were
    with the model, or a moment before, is reported as taken, not as a replaced change. The check is also part of
    the insert itself (`ON CONFLICT (id) DO UPDATE ... WHERE` the owner is the same `RETURNING id`), so two stores
    that publish the same new id at the same moment cannot both succeed: the second waits for the first,
    and then gets no row back.
    Otherwise insert or update the document row (title, access, revision, no longer withdrawn), store the new
    version, with the vectors of unchanged paragraphs copied and the others from the embedding, make it current,
    take the document off pending_content, and return True. The access goes in with the words, so a widened audience
    never reaches old words."""
    texts = {p.anchor: " ".join(p.text.split()) for p in passages}
    digest = {a: hashlib.sha256(t.encode("utf-8")).hexdigest() for a, t in texts.items()}
    planned = current_hashes(conn, doc.document_id)
    fresh = [a for a in texts if planned.get(a) != digest[a]]
    vectors = dict(zip(fresh, embed([texts[a] for a in fresh]), strict=True)) if fresh else {}
    with conn.transaction():
        lock_source(conn, doc.source)
        conn.execute("SELECT 1 FROM documents WHERE id = %s FOR UPDATE", (doc.document_id,))
        owed = conn.execute(
            "SELECT document->>'revision', token FROM pending_content WHERE source = %s AND source_id = %s",
            (doc.source, doc.source_id),
        ).fetchone()
        if owed is None or tuple(owed) != (doc.revision, token):
            return False
        moved = current_hashes(conn, doc.document_id) != planned
        # Read after the hashes: a new id has no row to lock, and a later read sees whoever published it meanwhile.
        owner = conn.execute("SELECT source, source_id FROM documents WHERE id = %s", (doc.document_id,)).fetchone()
        if owner is not None and tuple(owner) != (doc.source, doc.source_id):
            raise DocumentIdTaken(f"{doc.document_id} belongs to {owner[0]} item {owner[1]}")
        if moved:
            return False
        published = conn.execute(
            "INSERT INTO documents (id, title, audience, allowed, source, source_id, revision) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO UPDATE SET title = excluded.title, "
            "audience = excluded.audience, allowed = excluded.allowed, revision = excluded.revision, "
            "withdrawn_at = NULL "
            "WHERE documents.source = excluded.source AND documents.source_id = excluded.source_id RETURNING id",
            (
                doc.document_id,
                doc.title,
                doc.access.audience,
                list(doc.access.allowed),
                doc.source,
                doc.source_id,
                doc.revision,
            ),
        ).fetchone()
        if published is None:
            owner = conn.execute("SELECT source, source_id FROM documents WHERE id = %s", (doc.document_id,)).fetchone()
            assert owner is not None  # the insert met a row with this id, and documents are never deleted
            raise DocumentIdTaken(f"{doc.document_id} belongs to {owner[0]} item {owner[1]}")
        row = conn.execute(
            "SELECT coalesce(max(version), 0) + 1, (SELECT current_version FROM documents WHERE id = %s) "
            "FROM document_versions WHERE document_id = %s",
            (doc.document_id, doc.document_id),
        ).fetchone()
        assert row is not None
        version, old = int(row[0]), row[1]
        conn.execute("INSERT INTO document_versions VALUES (%s, %s, %s)", (doc.document_id, version, published_on))
        with conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO passages VALUES (%s, %s, %s, %s, %s, %s)",
                [
                    (doc.document_id, version, p.anchor, i, texts[p.anchor], digest[p.anchor])
                    for i, p in enumerate(passages, start=1)
                ],
            )
        reuse = [a for a in texts if a not in vectors]
        if reuse and old is not None:
            conn.execute(
                "INSERT INTO passage_embeddings SELECT document_id, %s, anchor, model, embedding FROM "
                "passage_embeddings WHERE document_id = %s AND version = %s AND model = %s AND anchor = ANY(%s)",
                (version, doc.document_id, old, MODEL, reuse),
            )
        if vectors:
            with conn.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO passage_embeddings VALUES (%s, %s, %s, %s, %s)",
                    [(doc.document_id, version, a, MODEL, v) for a, v in vectors.items()],
                )
        conn.execute("UPDATE documents SET current_version = %s WHERE id = %s", (version, doc.document_id))
        conn.execute("DELETE FROM pending_content WHERE source = %s AND source_id = %s", (doc.source, doc.source_id))
    return True


def create_sync_tables(conn: Connection) -> None:
    """Create sync_state and pending_content. Given."""
    conn.execute(SYNC_SQL)


def saved_cursor(conn: Connection, source: str) -> str | None:
    """The cursor saved for a store, or None before its first sync. Given."""
    row = conn.execute("SELECT cursor FROM sync_state WHERE source = %s", (source,)).fetchone()
    return None if row is None else str(row[0])


def save_cursor(conn: Connection, source: str, cursor: str) -> None:
    """Save a store's cursor. Given. Call it inside the transaction that records the changes it follows."""
    conn.execute(
        "INSERT INTO sync_state VALUES (%s, %s) ON CONFLICT (source) DO UPDATE SET cursor = excluded.cursor",
        (source, cursor),
    )


def apply_delete(conn: Connection, source: str, source_id: str, now: datetime) -> None:
    """Withdraw the document: no current version, the time it was withdrawn, and nothing still owed for it. Given.
    Its row, versions and passages stay, as a tombstone: the record of what was published and when it left. Search
    joins on the current version, so the document is gone from search the moment this commits."""
    conn.execute(
        "UPDATE documents SET current_version = NULL, withdrawn_at = %s WHERE source = %s AND source_id = %s",
        (now, source, source_id),
    )
    forget_pending(conn, source, source_id)


def apply_permissions(conn: Connection, source: str, source_id: str, access: Access) -> None:
    """Set the document's audience and allowed groups to `access`, without touching its content. Given."""
    conn.execute(
        "UPDATE documents SET audience = %s, allowed = %s WHERE source = %s AND source_id = %s",
        (access.audience, list(access.allowed), source, source_id),
    )


def forget_pending(conn: Connection, source: str, source_id: str) -> None:
    """Take an item off pending_content. Given."""
    conn.execute("DELETE FROM pending_content WHERE source = %s AND source_id = %s", (source, source_id))


def withdraw_missing(conn: Connection, source: str, present: set[str], now: datetime) -> list[str]:
    """After a whole full sync: withdraw every document of `source` that the index holds, is not withdrawn already,
    and whose source id is not in `present`, the source ids of every page of that full sync; forget anything still
    owed for an item not in `present`, indexed or not; and return the withdrawn document ids, sorted. Given. A full
    sync lists what exists, so whatever it leaves out was deleted while the cursor could not be used."""
    rows = conn.execute(
        "UPDATE documents SET current_version = NULL, withdrawn_at = %s WHERE source = %s AND withdrawn_at IS NULL "
        "AND NOT (source_id = ANY(%s)) RETURNING id",
        (now, source, sorted(present)),
    ).fetchall()
    conn.execute(
        "DELETE FROM pending_content WHERE source = %s AND NOT (source_id = ANY(%s))", (source, sorted(present))
    )
    return sorted(str(d) for (d,) in rows)


def coalesce(changes: Sequence[Change]) -> list[Change]:
    """The last change of each source id, as step 3.1's contract says: an item that appears twice counts as its last
    occurrence. In the order of those last occurrences. So an upsert followed by a delete is a delete, and two
    upserts are the later one."""
    last: dict[str, Change] = {}
    for change in changes:
        last.pop(change.source_id, None)
        last[change.source_id] = change
    return list(last.values())


def narrows(old: Access, new: Access) -> bool:
    """Whether everyone who may see a document with `new` access could see it with `old` access already: then the
    change only takes people away, and can safely go ahead of the content.

    - new public: only when old is public too;
    - new officers: when old is public or officers, or restricted with "officers" among its allowed groups;
    - new restricted: when old is public; when old is officers and the new allowed groups are at most "officers";
      when old is restricted and every new allowed group was allowed before. Restricted to no groups (nobody)
      always narrows.
    """
    if new.audience == "public":
        return old.audience == "public"
    if new.audience == "officers":
        return old.audience in ("public", "officers") or "officers" in old.allowed
    if old.audience == "public":
        return True
    if old.audience == "officers":
        return set(new.allowed) <= {"officers"}
    return set(new.allowed) <= set(old.allowed)


def common_access(old: Access, new: Access) -> Access:
    """Access that lets in no one whom either `old` or `new` keeps out, for a permissions step ahead of the content.
    Given. For a narrowing it is `new`. For a change that both takes some people away and adds others, such as a paper
    moved from team:alpha to team:beta, it is restricted to the groups both let in ("officers" for officers, the
    allowed groups for restricted): to no groups, which is nobody, when they share none. Never more people than either.
    """
    if old.audience == "public":
        return new
    if new.audience == "public":
        return old

    def groups(access: Access) -> set[str]:
        return {"officers"} if access.audience == "officers" else set(access.allowed)

    return Access(audience="restricted", allowed=tuple(sorted(groups(old) & groups(new))))


def steps_for(change: Change, stored: Stored | None) -> list[str]:
    """What applying one change takes, in the order it is applied: some of "delete", "permissions" and "content".

    - A delete: ["delete"] when the index holds the document and it is not withdrawn already; otherwise [] (a repeated
      delete, or a delete of something never indexed, changes nothing).
    - An upsert of a document the index has never had: ["content"]. Its access goes in with its content, so it is
      never searchable without it.
    - An upsert of a document the index has:
      - "permissions" when its access differs from the stored access and takes anyone away: everyone who could see
        it can no longer (`narrows(new, stored)` is False). That goes first, on its own: apply_changes writes the
        common_access of the two, which for a narrowing is the new access;
      - then "content" when its revision differs from the stored revision, or the document is withdrawn, or its
        access adds anyone (`narrows(stored, new)` is False): a widened or sideways access goes in only with the
        words it is for. A sideways change, such as team:alpha to team:beta, has both steps.
      Nothing when access and revision are the same: a repeated delivery changes nothing.
    """
    if change.kind == "delete":
        return ["delete"] if stored is not None and not stored.withdrawn else []
    assert change.document is not None
    if stored is None:
        return ["content"]
    steps = []
    changed_access = change.document.access != stored.access
    if changed_access and not narrows(change.document.access, stored.access):
        steps.append("permissions")
    if (
        change.document.revision != stored.revision
        or stored.withdrawn
        or (changed_access and not narrows(stored.access, change.document.access))
    ):
        steps.append("content")
    return steps


def apply_changes(
    conn: Connection,
    source: str,
    changes: Sequence[Change],
    load_content: LoadContent,
    embed: Embed,
    now: datetime,
    cursor: str | None = None,
    full_present: set[str] | None = None,
) -> Report:
    """Apply one page of changes from one store, the urgent ones first, without ever losing one.

    1. In ONE transaction (`with conn.transaction():`), in this order:
       - lock_source, first, so that a call for the same source that is publishing words waits, or makes this one
         wait;
       - then, under that lock, coalesce(changes) and each change's steps (steps_for) against the index as it is
         now: a plan made before the lock could miss a document that another call published meanwhile;
       - every delete: apply_delete when steps_for says so; forget_pending for every delete, indexed or not, so that
         nothing owed for a deleted item is ever loaded;
       - on the last page of a full sync, `full_present` is the source ids of every page of it: withdraw_missing
         with it (a single page's upserts are not enough when the full sync has several pages);
       - every "permissions" step (apply_permissions), with common_access(stored access, delivered access): the
         new access for a narrowing, and for a change that both takes people away and adds others only the groups
         both let in, until its content arrives;
       - for every upsert: when its steps include "content", record it in pending_content with its document as JSON
         (`document.model_dump_json()`) and a new_token(), replacing anything owed for that item before; otherwise
         forget_pending, so
         that an older change still owed can never be installed over the state the store now reports;
       - and, when `cursor` is given, save_cursor. The cursor is saved
       only with the changes it follows: if anything fails, neither the changes nor the cursor are saved, and the
       caller asks again from the old cursor. During a full sync the caller passes no cursor (None) for every page
       but the last, and the last page's cursor together with `full_present`: a crash in the middle leaves the old,
       expired cursor saved, the connector answers it with ResyncRequired, and a fresh full sync starts over.
    2. Then every content change owed for this source, oldest page or not, in order of source id, read with its
       token in a transaction that takes lock_source first: load_content, then store_content with that token, which
       takes it off pending_content. When store_content returns False, because a withdrawal or a newer change
       replaced the row while the words loaded, nothing is stored and the failure is "<document id>: withdrawn or
       replaced while its words loaded"; whatever replaced it wins. When the Fetched access is not the change's
       access, nothing is stored either: "<document id>: the store has changed who may see it". A connector may
       return the item as it is now, newer than the change: when the Fetched revision is not the change's revision,
       nothing is stored, the failure is "<document id>: the store has moved on to another revision", and the change
       stays owed until the next page brings the newer one. A content step that raises is recorded in `failed` as
       "<document id>: <the exception's class name>", stays owed, and is tried again by the next call, whatever the
       connector delivers then.
    `done` records each step applied, in order, as "<step> <document id>": "delete", "permissions" or "content".
    """
    done: list[str] = []
    with conn.transaction():
        lock_source(conn, source)
        plans = []
        for change in coalesce(changes):
            stored = stored_state(conn, source, change.source_id)
            plans.append((change, stored, steps_for(change, stored)))
        for change, stored, steps in plans:
            if "delete" in steps and stored is not None:
                apply_delete(conn, source, change.source_id, now)
                done.append(f"delete {stored.document_id}")
            elif change.kind == "delete":
                forget_pending(conn, source, change.source_id)
        if full_present is not None:
            withdrawn = withdraw_missing(conn, source, full_present, now)
            done.extend(f"delete {document_id}" for document_id in withdrawn)
        for change, stored, steps in plans:
            if "permissions" in steps and change.document is not None and stored is not None:
                apply_permissions(conn, source, change.source_id, common_access(stored.access, change.document.access))
                done.append(f"permissions {change.document.document_id}")
        for change, _, steps in plans:
            if change.document is None:
                continue
            if "content" in steps:
                conn.execute(
                    "INSERT INTO pending_content VALUES (%s, %s, %s, %s) ON CONFLICT (source, source_id) "
                    "DO UPDATE SET document = excluded.document, token = excluded.token",
                    (source, change.source_id, change.document.model_dump_json(), new_token()),
                )
            else:
                forget_pending(conn, source, change.source_id)
        if cursor is not None:
            save_cursor(conn, source, cursor)
    failed: list[str] = []
    with conn.transaction():
        lock_source(conn, source)
        owed = conn.execute(
            "SELECT document::text, token FROM pending_content WHERE source = %s ORDER BY source_id", (source,)
        ).fetchall()
    for text, token in owed:
        document = SourceDocument.model_validate_json(text)
        try:
            fetched = load_content(document)
            if fetched.revision != document.revision:
                failed.append(f"{document.document_id}: the store has moved on to another revision")
                continue
            if fetched.access != document.access:
                failed.append(f"{document.document_id}: the store has changed who may see it")
                continue
            if not store_content(conn, document, fetched.published_on, fetched.passages, embed, str(token)):
                failed.append(f"{document.document_id}: withdrawn or replaced while its words loaded")
                continue
        except Exception as error:  # one bad document never stops the rest, and stays owed
            failed.append(f"{document.document_id}: {type(error).__name__}")
            continue
        done.append(f"content {document.document_id}")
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
    ("CAB-2026-11-07-06", "2"): "Item 6 concerned a property matter; the decision will be published.",
    ("POL-WST-002", "3"): "Garden waste is collected every two weeks all year.",
}


def load_words(doc: SourceDocument) -> Fetched:
    """The invented connector's content: one paragraph per paper, of the revision asked for. Given."""
    words = WORDS[(doc.document_id, doc.revision)]
    return Fetched(
        published_on=date(2026, 12, 1),
        passages=[Passage(anchor="p1", text=words)],
        revision=doc.revision,
        access=doc.access,
    )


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
        create_sync_tables(conn)
        model = Embedder()
        day1, day2 = datetime(2026, 12, 1, 9, tzinfo=UTC), datetime(2026, 12, 2, 9, tzinfo=UTC)
        print("First load:", apply_changes(conn, "folder", FIRST, load_words, model, day1, cursor="c1").done)

        def slow(doc: SourceDocument) -> Fetched:
            if doc.document_id == "POL-WST-002":
                raise TimeoutError("the policy library did not answer")
            return load_words(doc)

        report = apply_changes(conn, "folder", NEXT, slow, model, day2, cursor="c2")
        print("Next sync:", report.done, "failed:", report.failed)
        print("A resident asks about the depot:", search(conn, [], "is the mill lane depot being sold", 3))
        again = apply_changes(conn, "folder", [], load_words, model, day2, cursor="c2")
        print("The sync after, with no changes delivered:", again.done)
