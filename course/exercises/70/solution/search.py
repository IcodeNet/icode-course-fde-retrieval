"""Given: the search that Module 7 measures, the same in every step of Module 7. Nothing to write here.

It is Module 5's search, put together: step 5.2's hybrid search in one SQL query, with the permission filter in both
branches, then step 5.3's reranker over the first `depth` candidates. The reranker is the stand-in of search_store.py,
`acme-overlap-reranker`, scored live: it is plain code, so its scores are the same every time. Module 7 measures this
search as it is, and step 7.3 tunes its settings.
"""

from collections.abc import Sequence

import numpy as np
from database import Connection
from search_store import COUNCIL, create_council, embed, rerank_score

# The people the council's numbers are reported for, and the groups each signs in with.
AUDIENCES: dict[str, list[str]] = {
    "resident": [],
    "officer": ["officers"],
    "policy": ["officers", "team:policy"],
}
# The settings Module 5 chose by hand: the candidate pool of each branch, the fusion constant and the rerank depth.
POOL, RRF_K, DEPTH = 20, 60, 10
TEXT_SEARCH_SQL = (
    "ALTER TABLE passages ADD COLUMN body_tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', body)) STORED; "
    "CREATE INDEX passages_body_tsv ON passages USING gin (body_tsv);"
)
# What the council's stores say each paragraph is now, by "<document>#<anchor>". An indexed paragraph whose words
# differ from these is stale: the store changed it and the index has not caught up (Module 4).
SOURCE = {f"{d}#p{n}": text for d, *_, texts in COUNCIL for n, text in enumerate(texts, start=1)}


def create_index(conn: Connection) -> None:
    """The council's documents with step 5.1's full-text column."""
    create_council(conn)
    conn.execute(TEXT_SEARCH_SQL)


def query_vector(query: str) -> np.ndarray | None:
    """Step 5.2's query vector, or None when the stand-in model reads no word of the query."""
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
) -> list[str]:
    """The k best paragraphs a person with `groups` may see, as "<document>#<anchor>": the hybrid query of step 5.2,
    then the first `depth` candidates reordered by the stand-in reranker (equal scores keep the fused order), the rest
    after them in fused order."""
    rows = conn.execute(
        """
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
        SELECT f.document, f.anchor, p.body FROM fused f
        JOIN passages p ON (p.document_id, p.anchor) = (f.document, f.anchor)
        ORDER BY f.score DESC, f.document, f.anchor
        """,
        {"q": query_vector(query), "groups": list(groups), "pool": pool, "text": query, "rrf": rrf_k},
    ).fetchall()
    fused = [(f"{d}#{a}", str(body)) for d, a, body in rows]
    head = fused[:depth]
    order = sorted(range(len(head)), key=lambda i: (-rerank_score(query, head[i][1]), i))
    return ([head[i][0] for i in order] + [name for name, _ in fused[depth:]])[:k]


def visible(conn: Connection, groups: Sequence[str]) -> set[str]:
    """Every indexed paragraph a person with `groups` may see, as "<document>#<anchor>"."""
    rows = conn.execute(
        "SELECT p.document_id || '#' || p.anchor FROM passages p JOIN documents d ON d.id = p.document_id "
        "WHERE may_see(d.audience, d.allowed, %s)",
        (list(groups),),
    ).fetchall()
    return {str(r) for (r,) in rows}


def indexed_text(conn: Connection) -> dict[str, str]:
    """The words the index holds for each paragraph, by "<document>#<anchor>"."""
    rows = conn.execute("SELECT document_id || '#' || anchor, body FROM passages").fetchall()
    return {str(name): str(body) for name, body in rows}
