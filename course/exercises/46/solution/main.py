"""Step 4.4: a new embedding model without downtime. Vectors of a second model beside the first, a backfill that can
stop and carry on, a switch by a setting once every paragraph has its vector, and a switch back.

Run it with `python main.py`: it loads the council's documents, backfills a second model in two runs, switches to it,
and switches back.
"""

import hashlib
from collections.abc import Callable, Sequence

import numpy as np
from database import Connection, fresh_schema, pglite
from store import MODEL, Embedder, add_document, create_store, search

Embed = Callable[[Sequence[str]], list[np.ndarray]]
# The second stand-in model. A real new model would have a new name, such as a newer release of the same family.
NEW_MODEL = "acme-hash-384-v2"
# Which stand-in each model is: the salt that hash_embed uses (store.py).
SALTS = {MODEL: "", NEW_MODEL: "v2"}

SETTINGS_SQL = """
CREATE TABLE index_settings (
    key text PRIMARY KEY,
    value text NOT NULL
);
-- The models with a backfill that has started and not finished: running now, or stopped part way.
CREATE TABLE backfills (
    model text PRIMARY KEY
);
"""


def create_settings(conn: Connection) -> None:
    """Create the settings table. Given."""
    conn.execute(SETTINGS_SQL)


def cancel_backfill(conn: Connection, model: str) -> None:
    """Record that the operator has cancelled the model's backfill and stopped its workers. Given."""
    conn.execute("DELETE FROM backfills WHERE model = %s", (model,))


def kept_models(conn: Connection) -> list[str]:
    """The models whose vectors the index keeps, sorted: the active model, the model it replaced (the setting
    "previous_model", written by switch_model), and every model that has vectors. Given. While two are kept, a new
    paragraph needs a vector of each: of the new model so that the switch can happen, and of the old one so that the
    switch back still finds it. The setting counts even when the index holds no vectors at all: after a switch on an
    empty index, the first document still gets a vector of the old model, and the switch back still finds it."""
    rows = conn.execute("SELECT DISTINCT model FROM passage_embeddings").fetchall()
    previous = conn.execute("SELECT value FROM index_settings WHERE key = 'previous_model'").fetchone()
    models = {active_model(conn), *(str(m) for (m,) in rows)}
    if previous is not None:
        models.add(str(previous[0]))
    return sorted(models)


def load_paragraphs(conn: Connection, document_id: str, title: str, paragraphs: Sequence[str]) -> None:
    """Store a document's first version, in one transaction, with a vector of every kept model (kept_models), before it
    is made current, so that it is found whichever model is active, and after a switch back. Given. Its first
    statement locks passages in ROW EXCLUSIVE mode, before it reads kept_models: loaders do not block each other,
    but a switch or a retirement (SHARE ROW EXCLUSIVE mode) waits for them, and they wait for the switch, so no
    loader writes for a set of models that a switch has changed meanwhile."""
    with conn.transaction():
        conn.execute("LOCK TABLE passages IN ROW EXCLUSIVE MODE")
        models = kept_models(conn)
        add_document(conn, document_id, title)
        conn.execute("INSERT INTO document_versions VALUES (%s, 1, '2026-12-01')", (document_id,))
        for n, text in enumerate(paragraphs, start=1):
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            conn.execute("INSERT INTO passages VALUES (%s, 1, %s, %s, %s, %s)", (document_id, f"p{n}", n, text, digest))
        for model in models:
            for n, vector in enumerate(Embedder(SALTS[model])(paragraphs), start=1):
                conn.execute(
                    "INSERT INTO passage_embeddings VALUES (%s, 1, %s, %s, %s)", (document_id, f"p{n}", model, vector)
                )
        conn.execute("UPDATE documents SET current_version = 1 WHERE id = %s", (document_id,))


def active_model(conn: Connection) -> str:
    """The model search uses: the setting "active_model", or MODEL when it is not set."""
    row = conn.execute("SELECT value FROM index_settings WHERE key = 'active_model'").fetchone()
    return MODEL if row is None else str(row[0])


def coverage(conn: Connection, model: str) -> float:
    """The share of the paragraphs of current versions that have a vector of `model`, from 0.0 to 1.0, from
    coverage_counts. With no paragraphs at all, 1.0. Given."""
    covered, total = coverage_counts(conn, model)
    return 1.0 if total == 0 else covered / total


def coverage_counts(conn: Connection, model: str) -> tuple[int, int]:
    """(covered, total): how many paragraphs of current versions have a vector of `model`, and how many paragraphs
    current versions have, in one query."""
    row = conn.execute(
        "SELECT count(*), count(e.anchor) FROM passages p JOIN documents d "
        "ON d.id = p.document_id AND d.current_version = p.version "
        "LEFT JOIN passage_embeddings e ON (e.document_id, e.version, e.anchor) = (p.document_id, p.version, p.anchor) "
        "AND e.model = %s",
        (model,),
    ).fetchone()
    assert row is not None
    return int(row[1]), int(row[0])


def backfill(conn: Connection, model: str, embed: Embed, batch_size: int = 50, max_batches: int | None = None) -> int:
    """Embed, with `model`, the paragraphs of current versions that have no vector of `model` yet, and return how
    many were embedded.

    A batch at a time: the next `batch_size` such paragraphs in order of document id and anchor, one call to `embed`
    with their texts, and their vectors stored, in one transaction per batch. It stops when nothing is left, or after
    `max_batches` batches. Each batch commits on its own, so a backfill that stops part way keeps what it did, and the
    next run carries on from there without embedding anything twice. Search goes on using the active model all along.
    It records `model` in the backfills table when it starts (`ON CONFLICT DO NOTHING`), and deletes that row in the
    transaction that finds nothing left, so a backfill stopped part way still counts as unfinished.
    """
    conn.execute("INSERT INTO backfills VALUES (%s) ON CONFLICT DO NOTHING", (model,))
    done = batches = 0
    while max_batches is None or batches < max_batches:
        with conn.transaction():
            rows = conn.execute(
                "SELECT p.document_id, p.version, p.anchor, p.body FROM passages p JOIN documents d "
                "ON d.id = p.document_id AND d.current_version = p.version "
                "WHERE NOT EXISTS (SELECT 1 FROM passage_embeddings e WHERE (e.document_id, e.version, e.anchor) "
                "= (p.document_id, p.version, p.anchor) AND e.model = %s) "
                "ORDER BY p.document_id, p.anchor LIMIT %s",
                (model, batch_size),
            ).fetchall()
            if not rows:
                conn.execute("DELETE FROM backfills WHERE model = %s", (model,))
                break
            vectors = embed([str(body) for *_, body in rows])
            with conn.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO passage_embeddings VALUES (%s, %s, %s, %s, %s)",
                    [(d, v, a, model, vec) for (d, v, a, _), vec in zip(rows, vectors, strict=True)],
                )
        done += len(rows)
        batches += 1
    return done


def switch_model(conn: Connection, model: str) -> None:
    """Make `model` the one search uses, by the setting "active_model", only when every paragraph of every current
    version has a vector of it (coverage_counts: covered == total). Otherwise raise ValueError("<model> covers
    <covered * 100 // total>% of current paragraphs"), a whole percentage rounded down from the counts, and change
    nothing.

    The transaction's first statement locks passages in SHARE ROW EXCLUSIVE mode (`LOCK TABLE passages IN SHARE ROW
    EXCLUSIVE MODE`), so that no loader can add a paragraph between the coverage check and the switch. In the same
    transaction, when `model` is not already active, the model it replaces becomes the setting "previous_model", so
    that kept_models keeps giving new paragraphs a vector of it, even on an index that held no vectors at the
    switch. Switching back is the same call with the old model, and is instant, because its vectors are still there.
    """
    with conn.transaction():
        conn.execute("LOCK TABLE passages IN SHARE ROW EXCLUSIVE MODE")
        covered, total = coverage_counts(conn, model)
        if covered < total:
            raise ValueError(f"{model} covers {covered * 100 // total}% of current paragraphs")
        old = active_model(conn)
        if old == model:
            return
        for key, value in (("active_model", model), ("previous_model", old)):
            conn.execute(
                "INSERT INTO index_settings VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (key, value),
            )


def retire_model(conn: Connection, model: str) -> int:
    """Delete every vector of `model`, and return how many were deleted. The active model cannot be retired:
    ValueError("<model> is the active model"). Retire the old model only when nobody will switch back. When `model`
    is the setting "previous_model", the setting is deleted too, in the same transaction, so that new paragraphs
    stop getting vectors of it. A model with an unfinished backfill (a row in backfills) is refused too, so that no
    backfill writes its vectors back: ValueError("<model> has a backfill that has not finished: cancel it first").
    Like switch_model, its transaction starts with `LOCK TABLE passages IN SHARE ROW EXCLUSIVE MODE`. A loader that
    read the kept models before the retirement commits first, and its vectors of the old model are deleted with the
    rest; a loader that starts during it waits, and reads the kept models without the old one; and a switch never
    runs at the same time, because SHARE ROW EXCLUSIVE conflicts with itself."""
    with conn.transaction():
        conn.execute("LOCK TABLE passages IN SHARE ROW EXCLUSIVE MODE")
        if model == active_model(conn):
            raise ValueError(f"{model} is the active model")
        if conn.execute("SELECT 1 FROM backfills WHERE model = %s", (model,)).fetchone() is not None:
            raise ValueError(f"{model} has a backfill that has not finished: cancel it first")
        conn.execute("DELETE FROM index_settings WHERE key = 'previous_model' AND value = %s", (model,))
        return conn.execute("DELETE FROM passage_embeddings WHERE model = %s", (model,)).rowcount


def search_active(conn: Connection, groups: list[str], query: str, k: int = 5) -> list[str]:
    """Search with the active model's vectors, the question embedded by the same model. Given."""
    model = active_model(conn)
    return search(conn, groups, query, k, model=model, salt=SALTS[model])


COUNCIL = {
    "POL-WST-002": (
        "Garden waste collection policy",
        [
            "Garden waste is collected every two weeks from March to November.",
            "If we miss your garden waste collection, report it within two working days.",
        ],
    ),
    "POL-HSG-014": (
        "Housing allocations policy",
        [
            "To join the housing register you must have lived in Acme Vale for at least three years.",
            "We review every band twice a year.",
        ],
    ),
    "NOT-PARK-001": (
        "Parking notice",
        [
            "The new parking zone covers Station Road, Mill Lane and Church Street.",
        ],
    ),
}


def create_council(conn: Connection) -> None:
    """The store, the settings and three public documents with vectors of MODEL. Given."""
    create_store(conn)
    create_settings(conn)
    for document_id, (title, paragraphs) in COUNCIL.items():
        load_paragraphs(conn, document_id, title, paragraphs)


if __name__ == "__main__":
    with pglite() as url, fresh_schema(url) as conn:
        create_council(conn)
        new = Embedder(SALTS[NEW_MODEL])
        print("Backfilled in the first run:", backfill(conn, NEW_MODEL, new, batch_size=2, max_batches=1))
        try:
            switch_model(conn, NEW_MODEL)
        except ValueError as error:
            print("Switch refused:", error)
        print("Search meanwhile:", search_active(conn, [], "missed garden waste collection", 1))
        print("Backfilled in the second run:", backfill(conn, NEW_MODEL, new, batch_size=2))
        switch_model(conn, NEW_MODEL)
        print("Active:", active_model(conn), search_active(conn, [], "missed garden waste collection", 1))
        switch_model(conn, MODEL)
        print("Switched back:", active_model(conn), search_active(conn, [], "missed garden waste collection", 1))
