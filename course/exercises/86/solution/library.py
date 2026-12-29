"""Given: acme-council's library and the search that Modules 1 to 7 built, the same in every step of Module 8.
Nothing to write here.

Acme Vale District Council is invented, and so is every document in library.json. What is here, and the step that
teaches each part:

- the tables: documents with their version, store and access; paragraphs with their words, full-text column and
  vector (steps 1.2, 1.4 and 5.1); and one row per store for its last sync (step 4.5), with whether a full sync of
  it is still to finish (step 8.3);
- the council's access rule, `may_see`, in SQL (step 2.1), and row-level security on both tables for the search role
  (step 2.3), with `as_person`, which sets a person's groups for one transaction (steps 2.3 and 2.4);
- `store_document` and `withdraw`, which write or remove one document whole or not at all (steps 1.3 and 4.2);
- `search`: step 5.2's hybrid query, with the permission filter in both branches, then step 5.3's reranker, with the
  settings Module 7 measured.

One thing differs from Module 5: the full-text column holds each paragraph's document id beside its words, so a
resident who types `POL-PKG-010` finds that policy. Step 7.2 found that gap; the capstone closes it.

The stand-in embedding model and reranker are `embed` and `rerank_score` from search_store.py, step 5.3's given file.
Passages come back as `Passage` from answers.py, the shape Module 6's answers read.
"""

import json
import re
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Literal

import numpy as np
from answers import Passage
from database import Connection
from psycopg.pq import TransactionStatus
from pydantic import BaseModel, ConfigDict
from search_store import embed, rerank_score

HERE = Path(__file__).resolve().parent
ROLE = "council_search"
GROUP_NAME = re.compile(r"[a-z]+(:[a-z0-9-]+)?")
# The council's two stores: the policy library (SharePoint, step 3.2) and the committee system (step 3.3).
SOURCES = ("policy-library", "committee-system")
# The people the council's numbers are reported for, and the groups each signs in with.
AUDIENCES: dict[str, list[str]] = {
    "resident": [],
    "officer": ["officers"],
    "councillor": ["committee:cabinet", "councillors"],
}
# Module 5's settings, which Module 7 measured: the candidate pool of each branch, the fusion constant of reciprocal
# rank fusion, and how many candidates the reranker reorders.
POOL, RRF_K, DEPTH = 20, 60, 10

SCHEMA_SQL = """
CREATE TABLE documents (
    id text PRIMARY KEY,
    title text NOT NULL,
    system text NOT NULL CHECK (system IN ('policies', 'committee')),
    audience text NOT NULL CHECK (audience IN ('public', 'officers', 'restricted')),
    allowed text[] NOT NULL DEFAULT '{}',
    version integer NOT NULL CHECK (version > 0),
    published_on date NOT NULL,
    source text NOT NULL,
    source_id text NOT NULL,
    revision text NOT NULL,
    UNIQUE (source, source_id)
);
CREATE TABLE passages (
    document_id text NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    anchor text NOT NULL,
    version integer NOT NULL,
    body text NOT NULL,
    body_tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', document_id) || to_tsvector('english', body)) STORED,
    embedding vector(384) NOT NULL,
    PRIMARY KEY (document_id, anchor)
);
CREATE INDEX passages_body_tsv ON passages USING gin (body_tsv);
CREATE TABLE syncs (
    source text PRIMARY KEY,
    cursor text,
    synced_at timestamptz,
    full_sync boolean NOT NULL DEFAULT false
);
CREATE FUNCTION may_see(audience text, allowed text[], groups text[]) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE audience
        WHEN 'public' THEN true
        WHEN 'officers' THEN coalesce('officers' = ANY (groups), false)
        WHEN 'restricted' THEN coalesce(allowed && groups, false)
        ELSE false
    END
$$;
"""

# Step 2.3's lock: the search role, with no powers but reading, and row-level security on both tables.
RLS_SQL = f"""
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN
        CREATE ROLE {ROLE} NOLOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
    END IF;
END $$;
DO $$ BEGIN EXECUTE format('GRANT USAGE ON SCHEMA %I TO {ROLE}', current_schema()); END $$;
GRANT SELECT ON documents, passages TO {ROLE};
ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents FORCE ROW LEVEL SECURITY;
ALTER TABLE passages ENABLE ROW LEVEL SECURITY;
ALTER TABLE passages FORCE ROW LEVEL SECURITY;
CREATE POLICY documents_visible ON documents FOR SELECT TO {ROLE}
    USING (may_see(audience, allowed, string_to_array(nullif(current_setting('app.groups', true), ''), ',')));
CREATE POLICY passages_visible ON passages FOR SELECT TO {ROLE}
    USING (EXISTS (SELECT 1 FROM documents d WHERE d.id = document_id));
"""

SEARCH_SQL = """
WITH vector AS (
    SELECT p.document_id, p.anchor,
           row_number() OVER (ORDER BY p.embedding <=> %(q)s, p.document_id, p.anchor) AS rank
    FROM passages p JOIN documents d ON d.id = p.document_id
    WHERE %(q)s::vector IS NOT NULL AND may_see(d.audience, d.allowed, %(groups)s)
    ORDER BY p.embedding <=> %(q)s, p.document_id, p.anchor LIMIT %(pool)s
), text AS (
    SELECT p.document_id, p.anchor,
           row_number() OVER (ORDER BY ts_rank(p.body_tsv, t) DESC, p.document_id, p.anchor) AS rank
    FROM passages p JOIN documents d ON d.id = p.document_id, websearch_to_tsquery('english', %(text)s) AS t
    WHERE p.body_tsv @@ t AND may_see(d.audience, d.allowed, %(groups)s)
    ORDER BY ts_rank(p.body_tsv, t) DESC, p.document_id, p.anchor LIMIT %(pool)s
), fused AS (
    SELECT coalesce(v.document_id, t.document_id) AS document, coalesce(v.anchor, t.anchor) AS anchor,
           coalesce(1.0 / (%(rrf)s + v.rank), 0) + coalesce(1.0 / (%(rrf)s + t.rank), 0) AS score
    FROM vector v FULL OUTER JOIN text t ON (v.document_id, v.anchor) = (t.document_id, t.anchor)
)
SELECT d.id, p.anchor, d.title, d.audience, d.allowed, d.system, p.version, d.published_on, p.body
FROM fused f
JOIN passages p ON (p.document_id, p.anchor) = (f.document, f.anchor)
JOIN documents d ON d.id = p.document_id
ORDER BY f.score DESC, f.document, f.anchor
"""


class Document(BaseModel):
    """One document as its store holds it now: who may see it, which version it is, and its paragraphs in order. The
    paragraphs' anchors are p1, p2 and so on."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    title: str
    system: Literal["policies", "committee"]
    audience: Literal["public", "officers", "restricted"]
    allowed: tuple[str, ...] = ()
    version: int
    published_on: date
    source: str
    source_id: str
    revision: str
    paragraphs: tuple[str, ...]


def load_documents(path: Path = HERE / "library.json") -> list[Document]:
    """The documents of library.json: the council's library as its stores hold it now."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return [Document.model_validate(document) for document in data["documents"]]


def create_schema(conn: Connection) -> None:
    """The tables, the access rule and row-level security, with no documents yet."""
    conn.execute(SCHEMA_SQL)
    conn.execute(RLS_SQL)


def store_document(conn: Connection, document: Document) -> None:
    """Write one document and all its paragraphs, with a vector each, replacing what the index held for it: whole or
    not at all. Inside a transaction that is already open, it becomes part of that one."""
    with conn.transaction(), conn.cursor() as cursor:
        cursor.execute(
            "INSERT INTO documents VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (id) DO UPDATE SET "
            "title = EXCLUDED.title, system = EXCLUDED.system, audience = EXCLUDED.audience, "
            "allowed = EXCLUDED.allowed, version = EXCLUDED.version, published_on = EXCLUDED.published_on, "
            "source = EXCLUDED.source, source_id = EXCLUDED.source_id, revision = EXCLUDED.revision",
            (
                document.id,
                document.title,
                document.system,
                document.audience,
                list(document.allowed),
                document.version,
                document.published_on,
                document.source,
                document.source_id,
                document.revision,
            ),
        )
        cursor.execute("DELETE FROM passages WHERE document_id = %s", (document.id,))
        cursor.executemany(
            "INSERT INTO passages (document_id, anchor, version, body, embedding) VALUES (%s, %s, %s, %s, %s)",
            [
                (document.id, f"p{n}", document.version, text, embed(text))
                for n, text in enumerate(document.paragraphs, start=1)
            ],
        )


def withdraw(conn: Connection, source: str, source_id: str) -> bool:
    """Remove the document that `source` knows as `source_id`, with its paragraphs; False when the index has none."""
    row = conn.execute(
        "DELETE FROM documents WHERE source = %s AND source_id = %s RETURNING id", (source, source_id)
    ).fetchone()
    return row is not None


def load_library(conn: Connection, synced_at: datetime) -> None:
    """The schema, every document of library.json, and a sync of each store recorded at `synced_at`."""
    create_schema(conn)
    with conn.transaction():
        for document in load_documents():
            store_document(conn, document)
        for source in SOURCES:
            conn.execute("INSERT INTO syncs (source, synced_at) VALUES (%s, %s)", (source, synced_at))


@contextmanager
def as_person(conn: Connection, groups: Sequence[str]) -> Iterator[Connection]:
    """Step 2.3's as_person: the search role and the person's groups, for one transaction only. A group name is checked
    first, because it goes into a setting; a connection with a transaction open is refused, because SET LOCAL would
    last until that one ends."""
    for group in groups:
        if not GROUP_NAME.fullmatch(group):
            raise ValueError("a group name is lower-case letters, then optionally ':' and letters, digits or hyphens")
    if conn.info.transaction_status != TransactionStatus.IDLE:
        raise RuntimeError("as_person needs a connection with no open transaction")
    with conn.transaction():
        conn.execute(f"SET LOCAL ROLE {ROLE}")
        conn.execute("SELECT set_config('app.groups', %s, true)", (",".join(groups),))
        yield conn


def query_vector(query: str) -> np.ndarray | None:
    """The query's vector, or None when the stand-in model reads no word of it."""
    vector = embed(query)
    return vector if bool(np.any(vector)) else None


def search(
    conn: Connection,
    groups: Sequence[str],
    query: str,
    k: int = 5,
    pool: int = POOL,
    rrf_k: int = RRF_K,
    depth: int = DEPTH,
) -> list[Passage]:
    """The k best paragraphs a person with `groups` may see: the hybrid query, with the filter in both branches, then
    the first `depth` candidates reordered by the stand-in reranker (equal scores keep the fused order), the rest
    after them in fused order. Run it inside as_person, so that row-level security stands behind the filter."""
    rows = conn.execute(
        SEARCH_SQL,
        {"q": query_vector(query), "groups": list(groups), "pool": pool, "text": query, "rrf": rrf_k},
    ).fetchall()
    fused = [
        Passage(
            document=d,
            anchor=a,
            title=t,
            audience=au,
            allowed=tuple(al),
            system=s,
            version=v,
            published_on=p,
            text=body,
        )
        for d, a, t, au, al, s, v, p, body in rows
    ]
    head = fused[:depth]
    order = sorted(range(len(head)), key=lambda i: (-rerank_score(query, head[i].text), i))
    return ([head[i] for i in order] + fused[depth:])[:k]
