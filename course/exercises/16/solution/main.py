"""Step 1.4: vectors in pgvector. Each paragraph's embedding stored beside it, and the nearest paragraphs found in SQL.

Run it with `python main.py "how long must I live here to join the housing register"`. The tests and the plain run use
the course's stand-in embedding model, built in numpy and named as such. `python main.py --live "..."` uses a real
embedding model, all-minilm:22m, free on your own computer through Ollama (`npm run local-model` prepares it).
"""

import hashlib
import json
import math
import re
import sys
import urllib.request
from collections.abc import Callable, Mapping, Sequence

import numpy as np
from database import Connection, fresh_schema, pglite
from pydantic import BaseModel, ConfigDict

# Every embedding in the course has 384 numbers: the size all-minilm:22m makes, so the stand-in fits the same column.
DIMENSIONS = 384
OLLAMA_URL = "http://127.0.0.1:11434"

# The schema of steps 1.2 and 1.3, and the embeddings beside the passages. One row per passage and model: the model's
# name is part of the key, so vectors from two models are never compared with each other.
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

# The council's passages, given: (document, title, audience, current version, [(version, anchor, text)]).
COUNCIL: list[tuple[str, str, str, int | None, list[tuple[int, str, str]]]] = [
    (
        "POL-HSG-014",
        "Housing allocations policy",
        "public",
        3,
        [
            (2, "p4", "To join the housing register you must have lived in Acme Vale for at least two years."),
            (
                3,
                "p4",
                "To join the housing register you must have lived in Acme Vale for at least three years, "
                "or have a close family member who has.",
            ),
            (3, "p1", "This policy sets out who can join the housing register and how homes are offered."),
        ],
    ),
    (
        "POL-WST-002",
        "Garden waste collection policy",
        "public",
        1,
        [
            (1, "p2", "Garden waste is collected every two weeks from March to November."),
            (1, "p5", "If we miss your garden waste collection, report it within two working days."),
        ],
    ),
    ("HR-POL-021", "Lone working procedure", "officers", 2, [(2, "p7", "Log every lone visit in the visits diary.")]),
    ("LIC-FEES-2025", "Taxi licensing fees 2025/26", "public", None, [(1, "p2", "A taxi driver licence costs £210.")]),
]

Key = tuple[str, int, str]


class EmbeddingModel(BaseModel):
    """An embedding model, by the name stored beside its vectors and the number of values it makes."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    dimensions: int


# The course's stand-in: feature hashing in numpy, named as a stand-in so nobody mistakes it for a real model. It puts
# texts that share words close together and knows nothing about meaning.
STAND_IN = EmbeddingModel(name="acme-hash-384", dimensions=DIMENSIONS)
# A real model, free on this computer through Ollama: all-minilm:22m makes 384 values.
LIVE = EmbeddingModel(name="all-minilm:22m", dimensions=DIMENSIONS)


class Hit(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    document: str
    version: int
    anchor: str
    similarity: float


def hash_embed(text: str) -> list[float]:
    """The stand-in's vector for `text`: each word adds +1 or -1 at a place chosen by its hash, then the vector is
    scaled to length 1. The same text gives the same vector on every computer. Given."""
    vector = np.zeros(DIMENSIONS)
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        digest = hashlib.blake2b(word.encode("utf-8"), digest_size=8).digest()
        place = int.from_bytes(digest[:4], "little") % DIMENSIONS
        vector[place] += 1.0 if digest[4] % 2 == 0 else -1.0
    norm = float(np.linalg.norm(vector))
    return [float(x) for x in (vector / norm if norm else vector)]


def ollama_embed(text: str) -> list[float]:
    """A real embedding from all-minilm:22m through Ollama on this computer. Given; used only by `--live`."""
    request = urllib.request.Request(
        f"{OLLAMA_URL}/api/embed",
        data=json.dumps({"model": LIVE.name, "input": text}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        embeddings: list[list[float]] = json.loads(response.read())["embeddings"]
    return embeddings[0]


def create_council(conn: Connection) -> None:
    """Create the schema and load the council's passages. Given."""
    conn.execute(SCHEMA_SQL)
    for document, title, audience, current, rows in COUNCIL:
        conn.execute(
            "INSERT INTO documents (id, title, audience, current_version) VALUES (%s, %s, %s, %s)",
            (document, title, audience, current),
        )
        for version in sorted({row[0] for row in rows}):
            conn.execute(
                "INSERT INTO document_versions VALUES (%s, %s, '2026-01-01') ON CONFLICT DO NOTHING",
                (document, version),
            )
        for version, anchor, text in rows:
            conn.execute("INSERT INTO passages VALUES (%s, %s, %s, %s)", (document, version, anchor, text))


def all_passages(conn: Connection) -> dict[Key, str]:
    """Every passage's text, by (document, version, anchor). Given."""
    rows = conn.execute("SELECT document_id, version, anchor, body FROM passages").fetchall()
    return {(str(d), int(v), str(a)): str(b) for d, v, a, b in rows}


def check_vector(model: EmbeddingModel, vector: Sequence[float], label: str) -> None:
    """Raise ValueError unless `vector` has the model's size and only finite numbers. Given.

    "<label>: 12 numbers, and acme-hash-384 makes 384", "<label>: not every value is a finite number", or
    "<label>: every value is zero, so it has no direction". A vector of zeros has no cosine distance to anything: the
    stand-in makes one for a text with no words.
    """
    if len(vector) != model.dimensions:
        raise ValueError(f"{label}: {len(vector)} numbers, and {model.name} makes {model.dimensions}")
    if not all(math.isfinite(x) for x in vector):
        raise ValueError(f"{label}: not every value is a finite number")
    if not any(vector):
        raise ValueError(f"{label}: every value is zero, so it has no direction")


def store_embeddings(conn: Connection, model: EmbeddingModel, vectors: Mapping[Key, Sequence[float]]) -> int:
    """Store one vector per passage for `model`, all in one transaction, and return how many were stored.

    - Check every vector with check_vector first, labelled "<document> version <v> <anchor>", so a bad one stores
      nothing at all.
    - Insert into passage_embeddings with the model's name; a passage that has a vector for this model already gets
      the new one (an upsert on the primary key).
    - Pass each vector as a numpy array: pgvector's psycopg adapter (registered by conftest.py) sends it as a vector.
    """
    for (document, version, anchor), vector in vectors.items():
        check_vector(model, vector, f"{document} version {version} {anchor}")
    with conn.transaction(), conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO passage_embeddings (document_id, version, anchor, model, embedding) "
            "VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (document_id, version, anchor, model) DO UPDATE SET embedding = excluded.embedding",
            [(d, v, a, model.name, np.array(vector, dtype=np.float32)) for (d, v, a), vector in vectors.items()],
        )
    return len(vectors)


def nearest(conn: Connection, model: EmbeddingModel, query: Sequence[float], k: int = 5) -> list[Hit]:
    """The `k` passages nearest to `query`, among the current versions of documents, by cosine distance.

    - Check `query` with check_vector, labelled "the query".
    - Compare only with vectors of the same model.
    - Only passages of the version each document publishes now (documents.current_version); a withdrawn document
      (current_version NULL) has none.
    - Order by cosine distance (pgvector's `<=>`), then document, then anchor, so ties come out the same every time.
    - similarity is 1 minus the distance, rounded to 6 decimal places.
    """
    check_vector(model, query, "the query")
    rows = conn.execute(
        "SELECT e.document_id, e.version, e.anchor, e.embedding <=> %s AS distance "
        "FROM passage_embeddings e JOIN documents d ON d.id = e.document_id AND d.current_version = e.version "
        "WHERE e.model = %s "
        "ORDER BY distance, e.document_id, e.anchor LIMIT %s",
        (np.array(query, dtype=np.float32), model.name, k),
    ).fetchall()
    return [
        Hit(document=str(d), version=int(v), anchor=str(a), similarity=round(1 - float(distance), 6))
        for d, v, a, distance in rows
    ]


def missing_embeddings(conn: Connection, model: EmbeddingModel) -> list[Key]:
    """The passages of current versions that have no vector for `model` yet, sorted by document, version and anchor.

    Module 4 uses it to embed only what is new. Superseded versions and withdrawn documents are not listed.
    """
    rows = conn.execute(
        "SELECT p.document_id, p.version, p.anchor FROM passages p "
        "JOIN documents d ON d.id = p.document_id AND d.current_version = p.version "
        "WHERE NOT EXISTS (SELECT 1 FROM passage_embeddings e WHERE e.document_id = p.document_id "
        "AND e.version = p.version AND e.anchor = p.anchor AND e.model = %s) "
        "ORDER BY p.document_id, p.version, p.anchor",
        (model.name,),
    ).fetchall()
    return [(str(d), int(v), str(a)) for d, v, a in rows]


def run(question: str, model: EmbeddingModel, embed: Callable[[str], list[float]]) -> None:
    """Embed the council, then show the nearest passages to `question`. Given."""
    with pglite() as url, fresh_schema(url) as conn:
        create_council(conn)
        texts = all_passages(conn)
        store_embeddings(conn, model, {key: embed(texts[key]) for key in missing_embeddings(conn, model)})
        print(f"Model: {model.name}. Nearest to: {question}")
        for hit in nearest(conn, model, embed(question)):
            print(f"  {hit.similarity:.3f}  {hit.document} version {hit.version} {hit.anchor}")


if __name__ == "__main__":
    live = "--live" in sys.argv
    words = [arg for arg in sys.argv[1:] if arg != "--live"]
    question = " ".join(words) or "how long must I live here to join the housing register"
    run(question, LIVE if live else STAND_IN, ollama_embed if live else hash_embed)
