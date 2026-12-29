"""Step 8.3: ingestion. Two connectors, the policy library and the committee system, feed one index, and the freshness
job says when either falls behind.

Each page of changes is applied in two parts: first what takes access away (deletes and narrowings), at once and on
its own; then the content, with the page's cursor in the same transaction. Run it with `python main.py`: it syncs both
stores into an empty index, then the policy library's next page, and prints the freshness alerts.
"""

import json
import math
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from pathlib import Path
from typing import Any, Literal

from connector import Access, Batch, Change, Connector, ResyncRequired, SourceDocument
from database import Connection, fresh_schema, pglite
from library import SOURCES, Document, create_schema, store_document, withdraw

HERE = Path(__file__).resolve().parent
# Which of the council's systems each store holds.
SYSTEMS: dict[str, Literal["policies", "committee"]] = {"policy-library": "policies", "committee-system": "committee"}


class RecordedConnector:
    """A connector under step 3.1's contract that plays one recorded feed of feeds.json. Given.

    `name` is the store, `feed` the recording (the store's name unless given). A cursor in the feed's "expired" list
    raises ResyncRequired, as Graph's 410 Gone does in step 3.2. `content` gives an item's content at the revision this
    connector last reported for it; an item in `failing` raises ConnectionError instead, as a store that is down does.
    """

    def __init__(self, name: str, feed: str | None = None, failing: Sequence[str] = ()) -> None:
        data = json.loads((HERE / "feeds.json").read_text(encoding="utf-8"))
        self.name = name
        self.recording: dict[str, Any] = data["feeds"][feed or name]
        self.stored: dict[str, Any] = data["content"]
        self.failing = set(failing)
        self.revisions: dict[str, str] = {}

    def changes(self, cursor: str | None) -> Batch:
        if cursor in self.recording["expired"]:
            raise ResyncRequired(f"{self.name}: the cursor has expired")
        batch = Batch.model_validate(self.recording["pages"][cursor or ""])
        for change in batch.changes:
            if change.document is not None:
                self.revisions[change.source_id] = change.document.revision
        return batch

    def content(self, source_id: str) -> bytes:
        if source_id in self.failing:
            raise ConnectionError(f"{self.name} did not answer for {source_id}")
        return json.dumps(self.stored[f"{source_id}@{self.revisions[source_id]}"]).encode("utf-8")


def number(value: float, comparison: str = "at_least") -> str:
    """Step 8.1's way of writing a number, given: 0.85, 500, 0. Up to 6 significant figures.
    Figures after the sixth are cut off in the direction away from the pass, never towards it: down for a number that
    must be at least its target, so 0.8499999 is written 0.849999, never the 0.85 it is below; up for one that must
    be at most its target (`comparison` "at_most"), so 500.0009 is written 500.001, never the 500 it is above. Never
    in powers of ten, so 0.00000499998 is not 4.99998e-06."""
    if value == 0 or not math.isfinite(value):
        return f"{value:g}"
    exact = Decimal(repr(value))
    away_from_the_pass = ROUND_CEILING if comparison == "at_most" else ROUND_FLOOR
    cut = exact.quantize(Decimal(1).scaleb(exact.adjusted() - 5), rounding=away_from_the_pass)
    text = f"{cut:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def narrows(old: Access, new: Access) -> bool:
    """Step 4.2's narrows, given: whether everyone who may see a document with `new` access could see it with `old`
    access already, so that the change only takes people away."""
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
    """Access that lets in no one whom either `old` or `new` keeps out, for a change that both adds and takes away
    people, such as a paper moved from team:alpha to team:beta. It may let in fewer people than both allow: never more.

    - Either side public: the other side.
    - Otherwise each side lets in its groups ("officers" for officers, the allowed groups for restricted), and the
      result is restricted to the groups both let in; to no groups, which is nobody, when they share none.
    """
    if old.audience == "public":
        return new
    if new.audience == "public":
        return old

    def groups(access: Access) -> set[str]:
        return {"officers"} if access.audience == "officers" else set(access.allowed)

    return Access(audience="restricted", allowed=tuple(sorted(groups(old) & groups(new))))


def set_access(conn: Connection, source: str, source_id: str, access: Access) -> None:
    """Write who may see one indexed document, ahead of its content."""
    conn.execute(
        "UPDATE documents SET audience = %s, allowed = %s WHERE source = %s AND source_id = %s",
        (access.audience, list(access.allowed), source, source_id),
    )


def full_sync_pending(conn: Connection, source: str) -> bool:
    """Whether a full sync of `source` started and has not finished: its withdrawals are still to be made."""
    row = conn.execute("SELECT full_sync FROM syncs WHERE source = %s", (source,)).fetchone()
    return bool(row and row[0])


def begin_full_sync(conn: Connection, source: str) -> None:
    """Record that a full sync of `source` starts, before its first page, so that one that stops part way is started
    again from the beginning by the next sync, and its withdrawals are never lost. A store never synced gets a row
    with no cursor and no time."""
    conn.execute(
        "INSERT INTO syncs (source, full_sync) VALUES (%s, true) ON CONFLICT (source) DO UPDATE SET full_sync = true",
        (source,),
    )


def indexed_access(conn: Connection, source: str, source_id: str) -> Access | None:
    """Who may see the document that `source` knows as `source_id`, as the index holds it; None when it has none.
    Given."""
    row = conn.execute(
        "SELECT audience, allowed FROM documents WHERE source = %s AND source_id = %s", (source, source_id)
    ).fetchone()
    return None if row is None else Access(audience=row[0], allowed=tuple(row[1]))


def to_document(item: SourceDocument, content: bytes) -> Document:
    """The library's Document from a connector's item and its content (JSON: version, published_on, paragraphs).
    Given."""
    body = json.loads(content)
    return Document(
        id=item.document_id,
        title=item.title,
        system=SYSTEMS[item.source],
        audience=item.access.audience,
        allowed=item.access.allowed,
        version=body["version"],
        published_on=body["published_on"],
        source=item.source,
        source_id=item.source_id,
        revision=item.revision,
        paragraphs=tuple(body["paragraphs"]),
    )


def stored_cursor(conn: Connection, source: str) -> str | None:
    """The cursor saved with the last page applied from `source`; None before its first sync. Given."""
    row = conn.execute("SELECT cursor FROM syncs WHERE source = %s", (source,)).fetchone()
    return None if row is None else row[0]


def indexed_ids(conn: Connection, source: str) -> set[str]:
    """The store's ids of every document the index holds from `source`. Given."""
    rows = conn.execute("SELECT source_id FROM documents WHERE source = %s", (source,)).fetchall()
    return {str(r) for (r,) in rows}


def apply_page(conn: Connection, connector: Connector, batch: Batch, now: datetime) -> None:
    """Apply one page of changes from `connector`, in this order:

    1. Keep only the last change for each item (`source_id`): a store may report one item twice in a page, and the
       last one is how it is now.
    2. In one transaction of its own, everything that takes access away: `withdraw` each deleted item, and for each
       upsert of an item the index holds whose access differs and takes anyone away (`narrows(new, old)` is False:
       not everyone who could see it can still see it), `set_access` to `common_access` of the old and the new. For a
       change that only narrows, that is the new access; for one that also adds people, such as team:alpha to
       team:beta, it lets in only those both allow, until the content arrives. A change that only widens waits for
       its content. These go first because nothing they do waits on a store's content.
    3. Fetch the content of every upsert with `connector.content(source_id)`, outside any transaction. If one fails, let
       the error out: step 2 stays applied, and nothing else of the page is.
    4. In one transaction: `store_document` each upsert (with `to_document`), and save the page's cursor and `now` in
       the syncs row of `connector.name` (insert or update). The page and its cursor are saved together or not at
       all, so a page whose content failed comes again at the next sync.
    """
    last: dict[str, Change] = {}
    for change in batch.changes:
        last.pop(change.source_id, None)
        last[change.source_id] = change
    changes = list(last.values())
    with conn.transaction():
        for change in changes:
            if change.kind == "delete":
                withdraw(conn, connector.name, change.source_id)
            elif change.document is not None:
                old = indexed_access(conn, connector.name, change.source_id)
                new = change.document.access
                if old is None or old == new:
                    continue
                if not narrows(new, old):
                    set_access(conn, connector.name, change.source_id, common_access(old, new))
    documents = [
        to_document(change.document, connector.content(change.source_id))
        for change in changes
        if change.document is not None
    ]
    with conn.transaction():
        for document in documents:
            store_document(conn, document)
        conn.execute(
            "INSERT INTO syncs (source, cursor, synced_at) VALUES (%s, %s, %s) ON CONFLICT (source) DO UPDATE SET "
            "cursor = EXCLUDED.cursor, synced_at = EXCLUDED.synced_at",
            (connector.name, batch.cursor, now),
        )


def sync(conn: Connection, connector: Connector, now: datetime) -> int:
    """Bring the index up to date with one store; return how many pages were applied.

    - A full sync, from no cursor, when `stored_cursor` is None (the first time, or an index loaded by hand), when
      `full_sync_pending` says one stopped part way, or when the store raises ResyncRequired, in which case the
      pages applied before it count too, though what they listed does not. A full sync calls `begin_full_sync`
      before its first page.
    - Otherwise apply page after page with apply_page from the stored cursor, each from the cursor of the one
      before, until a page says there are no more.
    - When the last page of a full sync is applied, in one transaction: withdraw every document the index holds from
      this store that no page of the full sync listed (the store no longer has it), and set the store's `full_sync`
      back to false.
    """
    cursor = stored_cursor(conn, connector.name)
    full = cursor is None or full_sync_pending(conn, connector.name)
    if full:
        cursor = None
        begin_full_sync(conn, connector.name)
    pages = 0
    listed: set[str] = set()
    while True:
        try:
            batch = connector.changes(cursor)
        except ResyncRequired:
            if full:
                raise
            full, cursor, listed = True, None, set()
            begin_full_sync(conn, connector.name)
            continue
        apply_page(conn, connector, batch, now)
        pages += 1
        listed |= {change.source_id for change in batch.changes if change.kind == "upsert"}
        cursor = batch.cursor
        if not batch.more:
            break
    if full:
        with conn.transaction():
            for source_id in sorted(indexed_ids(conn, connector.name) - listed):
                withdraw(conn, connector.name, source_id)
            conn.execute("UPDATE syncs SET full_sync = false WHERE source = %s", (connector.name,))
    return pages


def freshness_alerts(conn: Connection, now: datetime, limit_minutes: int) -> list[str]:
    """The freshness job: one line per store in SOURCES order that is behind, and nothing for one that is not.

    - A store with no syncs row, or one with no time yet (a full sync started and no page applied): "<store>: never
      synced".
    - A store last synced more than `limit_minutes` before `now`, counted exactly, never rounded first, so that this
      alert and step 8.5's sign-off agree: "<store>: last synced <minutes> minutes ago, the agreed limit is
      <limit_minutes>", with the minutes written by `number(minutes, "at_most")`, rounded up, away from the pass:
      95, 60.0167 for 60 minutes and 1 second, and 60.0001 for 60 minutes and 1 microsecond, never 60.
      Exactly the limit is in time.
    """
    rows: dict[str, datetime | None] = dict(conn.execute("SELECT source, synced_at FROM syncs").fetchall())
    alerts = []
    for source in SOURCES:
        synced = rows.get(source)
        if synced is None:
            alerts.append(f"{source}: never synced")
            continue
        minutes = (now - synced) / timedelta(minutes=1)
        if minutes > limit_minutes:
            alerts.append(
                f"{source}: last synced {number(minutes, 'at_most')} minutes ago, the agreed limit is {limit_minutes}"
            )
    return alerts


if __name__ == "__main__":
    start = datetime(2027, 1, 11, 9, 0, tzinfo=UTC)
    with pglite() as url, fresh_schema(url) as conn:
        create_schema(conn)
        print("Before any sync:", freshness_alerts(conn, start, 60))
        for name in SOURCES:
            print(f"{name}, pages applied:", sync(conn, RecordedConnector(name), start))
        later = start + timedelta(minutes=90)
        print("90 minutes later:", freshness_alerts(conn, later, 60))
        sync(conn, RecordedConnector("policy-library"), later)
        print("After the policy library's next page:", freshness_alerts(conn, later, 60))
        print(conn.execute("SELECT id, audience, version FROM documents ORDER BY id").fetchall())
