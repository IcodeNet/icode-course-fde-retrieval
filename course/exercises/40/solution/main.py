"""Step 4.1: what changed. A hash of every paragraph, so that a new version re-embeds only the paragraphs whose words
changed.

Run it with `python main.py`: it stores two versions of the housing allocations policy and shows what each one
embedded.
"""

import hashlib
from collections.abc import Callable, Sequence
from datetime import date

import numpy as np
from database import Connection, fresh_schema, pglite
from pydantic import BaseModel, ConfigDict
from store import MODEL, Embedder, Passage, add_document, create_store, search

Embed = Callable[[Sequence[str]], list[np.ndarray]]


class Plan(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    reuse: tuple[str, ...]
    embed: tuple[str, ...]


class Stored(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int
    reused: int
    embedded: int


def normalise(text: str) -> str:
    """The text with every run of white space made one space, and none at the ends. Given."""
    return " ".join(text.split())


def body_hash(text: str) -> str:
    """The SHA-256, in hex, of the paragraph's normalised text in UTF-8: the same words give the same hash, whatever
    the spacing."""
    return hashlib.sha256(normalise(text).encode("utf-8")).hexdigest()


def plan_version(conn: Connection, document_id: str, passages: Sequence[Passage]) -> Plan:
    """Which paragraphs of a new version can keep the vectors of the current version, and which need new ones.

    A paragraph can reuse its vector when the document's current version has a passage with the same anchor and the
    same body_hash, and that passage has a vector for MODEL. Every other paragraph is to embed. Both lists keep the
    order of `passages`. A document with no current version embeds everything.
    """
    rows = conn.execute(
        "SELECT p.anchor, p.body_hash FROM passages p JOIN documents d "
        "ON d.id = p.document_id AND d.current_version = p.version "
        "JOIN passage_embeddings e ON (e.document_id, e.version, e.anchor) = (p.document_id, p.version, p.anchor) "
        "AND e.model = %s WHERE d.id = %s",
        (MODEL, document_id),
    ).fetchall()
    current = {str(anchor): str(digest) for anchor, digest in rows}
    reuse = [p.anchor for p in passages if current.get(p.anchor) == body_hash(p.text)]
    embed = [p.anchor for p in passages if current.get(p.anchor) != body_hash(p.text)]
    return Plan(reuse=tuple(reuse), embed=tuple(embed))


def store_version(
    conn: Connection, document_id: str, published_on: date, passages: Sequence[Passage], embed: Embed
) -> Stored:
    """Store a new version of a document, re-embedding only what changed, in one transaction.

    All of it inside one transaction (`with conn.transaction():`), the plan included, so that the version the plan
    compares with is the one the copy reads. Its first statement locks the document's row
    (`SELECT 1 FROM documents WHERE id = ... FOR UPDATE`), so that two writers of one document take turns:
    1. The new version number is the highest stored version plus one (1 for the first).
    2. The plan comes from plan_version, before anything is written.
    3. Insert the version, then every passage with its position (1, 2, ... in the order given), normalised text and
       body_hash.
    4. Copy the vectors of the paragraphs to reuse from the current version, in SQL (`INSERT ... SELECT`), without
       calling the model.
    5. Call `embed` once, with the normalised texts of the paragraphs to embed, in order, and store their vectors.
       With nothing to embed, `embed` is not called.
    6. Make the new version current.

    Any error, from the database or from the model, undoes all of it: the current version stays as it was.
    """
    texts = {p.anchor: normalise(p.text) for p in passages}
    with conn.transaction():
        conn.execute("SELECT 1 FROM documents WHERE id = %s FOR UPDATE", (document_id,))
        plan = plan_version(conn, document_id, passages)
        row = conn.execute(
            "SELECT coalesce(max(version), 0), (SELECT current_version FROM documents WHERE id = %s) "
            "FROM document_versions WHERE document_id = %s",
            (document_id, document_id),
        ).fetchone()
        assert row is not None
        version, current = int(row[0]) + 1, row[1]
        conn.execute("INSERT INTO document_versions VALUES (%s, %s, %s)", (document_id, version, published_on))
        with conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO passages VALUES (%s, %s, %s, %s, %s, %s)",
                [
                    (document_id, version, p.anchor, position, texts[p.anchor], body_hash(p.text))
                    for position, p in enumerate(passages, start=1)
                ],
            )
        if plan.reuse:
            conn.execute(
                "INSERT INTO passage_embeddings SELECT document_id, %s, anchor, model, embedding "
                "FROM passage_embeddings WHERE document_id = %s AND version = %s AND model = %s AND anchor = ANY(%s)",
                (version, document_id, current, MODEL, list(plan.reuse)),
            )
        if plan.embed:
            vectors = embed([texts[anchor] for anchor in plan.embed])
            with conn.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO passage_embeddings VALUES (%s, %s, %s, %s, %s)",
                    [(document_id, version, a, MODEL, v) for a, v in zip(plan.embed, vectors, strict=True)],
                )
        conn.execute("UPDATE documents SET current_version = %s WHERE id = %s", (version, document_id))
    return Stored(version=version, reused=len(plan.reuse), embedded=len(plan.embed))


VERSION_1 = [
    Passage(
        anchor="p1", text="To join the housing register you must have lived in Acme Vale for at least three years."
    ),
    Passage(anchor="p2", text="Applications are made online. We help anyone who cannot apply online."),
    Passage(anchor="p3", text="We place each applicant in one of four bands, from band A to band D."),
    Passage(anchor="p4", text="We review every band each year."),
]
# Version 2, as step 3.4 anchors it: a new paragraph p5, p4 changed into p6, everything else word for word the same.
VERSION_2 = [
    VERSION_1[0],
    VERSION_1[1],
    Passage(anchor="p5", text="You can ask us to review a decision within 21 days."),
    VERSION_1[2],
    Passage(anchor="p6", text="We review every band twice a year."),
]


if __name__ == "__main__":
    with pglite() as url, fresh_schema(url) as conn:
        create_store(conn)
        add_document(conn, "POL-HSG-014", "Housing allocations policy")
        model = Embedder()
        for published_on, passages in ((date(2026, 4, 1), VERSION_1), (date(2027, 4, 1), VERSION_2)):
            stored = store_version(conn, "POL-HSG-014", published_on, passages, model)
            print(f"Version {stored.version}: {stored.reused} vectors reused, {stored.embedded} embedded")
        print("Texts sent to the model:", len(model.texts), "of", len(VERSION_1) + len(VERSION_2), "paragraphs")
        print("A resident asks how often bands are reviewed:", search(conn, [], "how often is every band reviewed", 2))
