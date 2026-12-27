"""Step 1.3: loading in transactions. A reader sees a version of a document whole, or not at all.

Run it with `python main.py`: it loads council.json into a fresh PGlite database, then loads it again.
"""

from datetime import date
from pathlib import Path

import psycopg
from database import Connection, fresh_schema, pglite
from pydantic import BaseModel, ConfigDict, Field

HERE = Path(__file__).resolve().parent

# The schema of step 1.2, given: documents, their versions, and one row per paragraph.
SCHEMA_SQL = """
CREATE TABLE documents (
    id text PRIMARY KEY CHECK (id ~ '^[A-Z0-9]+(-[A-Z0-9]+)*$'),
    title text NOT NULL CHECK (length(trim(title)) > 0),
    audience text NOT NULL CHECK (audience IN ('public', 'officers', 'restricted')),
    allowed text[] NOT NULL DEFAULT '{}',
    current_version integer CHECK (current_version > 0)
);
CREATE TABLE document_versions (
    document_id text NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    version integer NOT NULL CHECK (version > 0),
    published_on date NOT NULL,
    PRIMARY KEY (document_id, version)
);
CREATE TABLE passages (
    document_id text NOT NULL,
    version integer NOT NULL,
    anchor text NOT NULL CHECK (anchor ~ '^p[1-9][0-9]*$'),
    body text NOT NULL CHECK (body ~ '[^[:space:]]'),
    PRIMARY KEY (document_id, version, anchor),
    FOREIGN KEY (document_id, version) REFERENCES document_versions (document_id, version) ON DELETE CASCADE
);
"""


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Paragraph(Frozen):
    anchor: str
    text: str


class DocumentVersion(Frozen):
    """One version of one document, as a connector delivers it (Module 3 builds the connectors).

    `current` says that the council publishes this version now.
    """

    id: str
    title: str
    audience: str
    allowed: list[str] = []
    version: int
    published_on: date
    current: bool
    paragraphs: list[Paragraph]


class Delivery(Frozen):
    about: str = Field(alias="_about")
    versions: list[DocumentVersion]


class Outcome(Frozen):
    document: str
    version: int
    status: str


class VersionConflict(Exception):
    """A version that is already stored with other contents. A published version never changes."""


def create_schema(conn: Connection) -> None:
    """Create the tables of step 1.2. Given."""
    conn.execute(SCHEMA_SQL)


def load_delivery(path: Path = HERE / "council.json") -> Delivery:
    """The invented delivery in council.json, read and checked. Given."""
    return Delivery.model_validate_json(path.read_text(encoding="utf-8"))


def load_version(conn: Connection, doc: DocumentVersion) -> str:
    """Store one version of one document in one transaction, and return "loaded" or "unchanged".

    Inside one transaction (`with conn.transaction():`):
    1. Insert the document, or update its title, audience and allowed groups if it exists, but only when this version
       is not older than the document's current version: a late or retried old version never changes who may see the
       document (`WHERE documents.current_version IS NULL OR documents.current_version <= <this version>`).
    2. If the version is stored already: when its published_on and its paragraphs (the same anchors, each with the same
       text) are the same, change nothing more and return "unchanged"; otherwise raise
       VersionConflict("<id> version <v> is stored with other contents").
    3. Otherwise insert the version and all its paragraphs (`executemany`), and return "loaded".
    4. When `doc.current` is true, set the document's current_version to this version, unless the current version is
       already a later one: a late delivery of an old version never moves the pointer back.

    Any error inside the transaction undoes all of it: no document row, no version and no paragraph from that version
    stays behind, so a reader never sees half a version.
    """
    paragraphs = [(p.anchor, p.text) for p in doc.paragraphs]
    with conn.transaction():
        conn.execute(
            "INSERT INTO documents (id, title, audience, allowed) VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (id) DO UPDATE SET title = excluded.title, audience = excluded.audience, "
            "allowed = excluded.allowed "
            "WHERE documents.current_version IS NULL OR documents.current_version <= %s",
            (doc.id, doc.title, doc.audience, doc.allowed, doc.version),
        )
        stored = conn.execute(
            "SELECT published_on FROM document_versions WHERE document_id = %s AND version = %s",
            (doc.id, doc.version),
        ).fetchone()
        if stored is not None:
            rows = conn.execute(
                "SELECT anchor, body FROM passages WHERE document_id = %s AND version = %s",
                (doc.id, doc.version),
            ).fetchall()
            if stored[0] != doc.published_on or sorted(rows) != sorted(paragraphs):
                raise VersionConflict(f"{doc.id} version {doc.version} is stored with other contents")
            status = "unchanged"
        else:
            conn.execute(
                "INSERT INTO document_versions (document_id, version, published_on) VALUES (%s, %s, %s)",
                (doc.id, doc.version, doc.published_on),
            )
            with conn.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO passages (document_id, version, anchor, body) VALUES (%s, %s, %s, %s)",
                    [(doc.id, doc.version, anchor, text) for anchor, text in paragraphs],
                )
            status = "loaded"
        if doc.current:
            conn.execute(
                "UPDATE documents SET current_version = %s "
                "WHERE id = %s AND (current_version IS NULL OR current_version < %s)",
                (doc.version, doc.id, doc.version),
            )
    return status


def load_batch(conn: Connection, docs: list[DocumentVersion]) -> list[Outcome]:
    """Load each version with load_version, in order, and return one Outcome each. One failure never stops the batch.

    A version that fails has the status "failed: <the error's class name>", such as "failed: CheckViolation" or
    "failed: VersionConflict", for a VersionConflict or any psycopg.Error. The status never holds the paragraph's text
    or the database's message, which can quote it: the report goes to people who may not see the document.
    """
    outcomes: list[Outcome] = []
    for doc in docs:
        try:
            status = load_version(conn, doc)
        except (VersionConflict, psycopg.Error) as error:
            status = f"failed: {type(error).__name__}"
        outcomes.append(Outcome(document=doc.id, version=doc.version, status=status))
    return outcomes


if __name__ == "__main__":
    delivery = load_delivery()
    with pglite() as url, fresh_schema(url) as conn:
        create_schema(conn)
        for attempt in ("First load", "Second load"):
            print(attempt)
            for outcome in load_batch(conn, delivery.versions):
                print(f"  {outcome.document} version {outcome.version}: {outcome.status}")
        rows = conn.execute("SELECT id, current_version FROM documents ORDER BY id").fetchall()
        for document, current in rows:
            print(f"{document}: current version {current}")
