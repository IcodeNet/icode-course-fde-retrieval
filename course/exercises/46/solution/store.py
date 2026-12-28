"""Given: the index as Module 4 keeps it in PostgreSQL, the same in every step of Module 4. Nothing to write here.

Module 1's tables, with what keeping the index fresh needs beside them: where each document comes from, the store's
revision last applied, when it was withdrawn, and, for each paragraph, its place in the reading order and a hash of its
words. Acme Vale District Council is invented, and so is every document here. Vectors come from the course's stand-in
embedding model, `acme-hash-384`, which knows shared words and nothing about meaning (step 1.4 explains it).
"""

import hashlib
import re
from collections.abc import Sequence

import numpy as np
from database import Connection
from pydantic import BaseModel, ConfigDict

DIMENSIONS = 384
MODEL = "acme-hash-384"

SCHEMA_SQL = """
CREATE TABLE documents (
    id text PRIMARY KEY CHECK (id ~ '^[A-Z0-9]+(-[A-Z0-9]+)*$'),
    title text NOT NULL CHECK (length(trim(title)) > 0),
    audience text NOT NULL CHECK (audience IN ('public', 'officers', 'restricted')),
    allowed text[] NOT NULL DEFAULT '{}',
    current_version integer CHECK (current_version > 0),
    source text NOT NULL,
    source_id text NOT NULL,
    revision text,
    withdrawn_at timestamptz,
    UNIQUE (source, source_id)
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
    position integer NOT NULL CHECK (position > 0),
    body text NOT NULL CHECK (body ~ '[^[:space:]]'),
    body_hash text NOT NULL,
    PRIMARY KEY (document_id, version, anchor),
    UNIQUE (document_id, version, position),
    FOREIGN KEY (document_id, version) REFERENCES document_versions (document_id, version) ON DELETE CASCADE
);
CREATE TABLE passage_embeddings (
    document_id text NOT NULL,
    version integer NOT NULL,
    anchor text NOT NULL,
    model text NOT NULL,
    embedding vector(384) NOT NULL,
    PRIMARY KEY (document_id, version, anchor, model),
    FOREIGN KEY (document_id, version, anchor) REFERENCES passages (document_id, version, anchor) ON DELETE CASCADE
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


class Passage(BaseModel):
    """One paragraph of a version, as step 3.4 makes it: its anchor and its words, in reading order."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    anchor: str
    text: str


def create_store(conn: Connection) -> None:
    """Create the tables and the may_see function."""
    conn.execute(SCHEMA_SQL)


def hash_embed(text: str, salt: str = "") -> list[float]:
    """The stand-in's vector for `text` (step 1.4): each word adds +1 or -1 at a hashed place, scaled to length 1.
    A different `salt` gives a different stand-in model, as a new model gives different vectors."""
    vector = np.zeros(DIMENSIONS)
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        digest = hashlib.blake2b((salt + word).encode("utf-8"), digest_size=8).digest()
        place = int.from_bytes(digest[:4], "little") % DIMENSIONS
        vector[place] += 1.0 if digest[4] % 2 == 0 else -1.0
    norm = float(np.linalg.norm(vector))
    return [float(x) for x in (vector / norm if norm else vector)]


class Embedder:
    """The stand-in embedding model, with a record of every text it was asked to embed, so that a test can see what
    was embedded and how often. `salt` makes it a different model."""

    def __init__(self, salt: str = "") -> None:
        self.salt = salt
        self.calls: list[list[str]] = []

    def __call__(self, texts: Sequence[str]) -> list[np.ndarray]:
        self.calls.append(list(texts))
        return [np.array(hash_embed(text, self.salt), dtype=np.float32) for text in texts]

    @property
    def texts(self) -> list[str]:
        return [text for call in self.calls for text in call]


def add_document(
    conn: Connection,
    document_id: str,
    title: str,
    audience: str = "public",
    allowed: Sequence[str] = (),
    source: str = "folder",
    source_id: str | None = None,
) -> None:
    """A document row with no version yet, from the given source."""
    conn.execute(
        "INSERT INTO documents (id, title, audience, allowed, source, source_id) VALUES (%s, %s, %s, %s, %s, %s)",
        (document_id, title, audience, list(allowed), source, source_id or document_id),
    )


def search(
    conn: Connection, groups: list[str], query: str, k: int = 5, model: str = MODEL, salt: str = ""
) -> list[str]:
    """Step 2.2's search, exact: "<document>#<anchor>" of the k nearest current paragraphs the person may see, with
    the vectors of `model`, the query embedded by the stand-in with `salt`."""
    rows = conn.execute(
        "SELECT d.id || '#' || e.anchor FROM passage_embeddings e "
        "JOIN documents d ON d.id = e.document_id AND d.current_version = e.version "
        "WHERE e.model = %(model)s AND may_see(d.audience, d.allowed, %(groups)s) "
        "ORDER BY e.embedding <=> %(q)s, d.id, e.anchor LIMIT %(k)s",
        {"q": np.array(hash_embed(query, salt), dtype=np.float32), "model": model, "groups": groups, "k": k},
    ).fetchall()
    return [str(r) for (r,) in rows]
