"""Given: the council's documents in PostgreSQL, as Module 1 left them, with step 2.1's access rule. Nothing to write.

Acme Vale District Council is invented, and so is every document, person and figure here. The tests embed every
paragraph with the course's stand-in embedding model, `acme-hash-384`, which knows shared words and nothing about
meaning (step 1.4 explains it).
"""

import hashlib
import re

import numpy as np
from database import Connection

DIMENSIONS = 384
MODEL = "acme-hash-384"
INDEX = "passage_embeddings_hnsw"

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
CREATE TABLE passage_embeddings (
    document_id text NOT NULL,
    version integer NOT NULL,
    anchor text NOT NULL,
    model text NOT NULL,
    embedding vector(384) NOT NULL,
    PRIMARY KEY (document_id, version, anchor, model),
    FOREIGN KEY (document_id, version, anchor) REFERENCES passages (document_id, version, anchor) ON DELETE CASCADE
);
"""

# Step 2.1's rule in SQL: public for everyone, officers for the group "officers", restricted for at least one of the
# document's allowed groups, and nobody for anything else. A person with no groups (NULL) is a resident.
MAY_SEE_SQL = """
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

# The people the examples follow, by their groups.
RESIDENT: list[str] = []
HOUSING = ["officers", "service:housing"]
PROPERTY = ["officers", "service:property"]
CABINET = ["committee:cabinet", "members"]
POLICY = ["officers", "team:policy"]

Document = tuple[str, str, str, list[str], list[str]]


def documents() -> list[Document]:
    """The council's documents: (id, title, audience, allowed, paragraphs), all at version 1, all current.

    A few named documents, then many exempt Cabinet papers about the Mill Lane depot sale, a few public notices about
    the depot, and some staff procedures, so that a search about the depot finds far more papers a resident may not see
    than papers they may.
    """
    docs: list[Document] = [
        (
            "POL-WST-002",
            "Garden waste collection policy",
            "public",
            [],
            [
                "Garden waste is collected every two weeks from March to November.",
                "If we miss your garden waste collection, report it within two working days.",
            ],
        ),
        (
            "POL-HSG-014",
            "Housing allocations policy",
            "public",
            [],
            [
                "To join the housing register you must have lived in Acme Vale for at least three years.",
            ],
        ),
        (
            "HR-POL-021",
            "Lone working procedure",
            "officers",
            [],
            [
                "Log every lone visit in the visits diary before you leave the office.",
            ],
        ),
        (
            "DRAFT-PKG-001",
            "Draft parking enforcement policy",
            "restricted",
            ["team:policy"],
            [
                "The new parking zone covers Station Road, Mill Lane and Church Street.",
            ],
        ),
        (
            "CAB-2026-11-07-AGENDA",
            "Cabinet agenda, 7 November 2026",
            "public",
            [],
            [
                "Item 6, on the Mill Lane depot, is exempt from publication.",
            ],
        ),
    ]
    for i in range(1, 61):
        docs.append(
            (
                f"CAB-2026-PROP-{i:03d}",
                f"Property paper {i}",
                "restricted",
                ["committee:cabinet", "service:property"],
                [
                    f"The Mill Lane depot is to be sold: offer {i} for the depot site is under review.",
                    f"Cabinet is asked whether the Mill Lane depot should be sold at the price in offer {i}.",
                    f"The valuation of the depot site for offer {i} is confidential.",
                ],
            )
        )
    for i in range(1, 16):
        docs.append(
            (
                f"PUB-DEPOT-{i:02d}",
                f"Depot notice {i}",
                "public",
                [],
                [
                    f"Recycling lorries leave the Mill Lane depot at seven on route {i}.",
                    f"The Mill Lane depot yard is closed to visitors on bank holidays, notice {i}.",
                ],
            )
        )
    for i in range(1, 11):
        docs.append(
            (
                f"HR-POL-1{i:02d}",
                f"Staff procedure {i}",
                "officers",
                [],
                [
                    f"Officers book pool cars for site visits through the depot office, procedure {i}.",
                ],
            )
        )
    return docs


def hash_embed(text: str) -> list[float]:
    """The stand-in's vector for `text` (step 1.4): each word adds +1 or -1 at a hashed place, scaled to length 1."""
    vector = np.zeros(DIMENSIONS)
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        digest = hashlib.blake2b(word.encode("utf-8"), digest_size=8).digest()
        place = int.from_bytes(digest[:4], "little") % DIMENSIONS
        vector[place] += 1.0 if digest[4] % 2 == 0 else -1.0
    norm = float(np.linalg.norm(vector))
    return [float(x) for x in (vector / norm if norm else vector)]


def create_council(conn: Connection) -> None:
    """Create the schema and the may_see function, load every document with its embeddings, and build the index."""
    conn.execute(SCHEMA_SQL)
    conn.execute(MAY_SEE_SQL)
    with conn.transaction(), conn.cursor() as cursor:
        docs = documents()
        cursor.executemany(
            "INSERT INTO documents (id, title, audience, allowed, current_version) VALUES (%s, %s, %s, %s, 1)",
            [(d, title, audience, allowed) for d, title, audience, allowed, _ in docs],
        )
        cursor.executemany(
            "INSERT INTO document_versions VALUES (%s, 1, '2026-11-01')",
            [(d,) for d, *_ in docs],
        )
        rows = [(d, f"p{n}", text) for d, *_, paragraphs in docs for n, text in enumerate(paragraphs, start=1)]
        cursor.executemany("INSERT INTO passages VALUES (%s, 1, %s, %s)", rows)
        cursor.executemany(
            "INSERT INTO passage_embeddings VALUES (%s, 1, %s, %s, %s)",
            [(d, anchor, MODEL, np.array(hash_embed(text), dtype=np.float32)) for d, anchor, text in rows],
        )
    conn.execute(f"CREATE INDEX {INDEX} ON passage_embeddings USING hnsw (embedding vector_cosine_ops)")


def vector_of(text: str) -> np.ndarray:
    """A query's stand-in vector as a numpy array, ready to pass to psycopg."""
    return np.array(hash_embed(text), dtype=np.float32)
