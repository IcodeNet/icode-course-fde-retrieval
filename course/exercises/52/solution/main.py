"""Step 5.2: hybrid search in one query. The vector search and the full-text search side by side in one SQL query,
the permission filter in both, fused by reciprocal rank.

Run it with `python main.py`: it compares the vector, full-text and hybrid results for a resident's questions.
"""

import numpy as np
from database import Connection, fresh_schema, pglite
from pydantic import BaseModel, ConfigDict
from search_store import MODEL, create_council, embed

# Step 5.1's column and index, given.
TEXT_SEARCH_SQL = (
    "ALTER TABLE passages ADD COLUMN body_tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', body)) STORED; "
    "CREATE INDEX passages_body_tsv ON passages USING gin (body_tsv);"
)
# The constant of reciprocal rank fusion, from Cormack, Clarke and Buettcher (SIGIR 2009), who set it at 60 in a pilot
# and kept it; Azure AI Search's page on RRF gives the same value. It is not the k of "the k best results".
RRF_K = 60
# How many candidates each branch brings to the fusion. Module 7 chooses it from the golden set.
POOL = 20


class Fused(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    document: str
    anchor: str
    score: float
    vector_rank: int | None
    text_rank: int | None


def create_index(conn: Connection) -> None:
    """The council's documents with step 5.1's full-text column. Given."""
    create_council(conn)
    conn.execute(TEXT_SEARCH_SQL)


def query_vector(query: str) -> np.ndarray | None:
    """The query's vector from the stand-in model, or None when it has no words the model reads, such as a bare
    reference number: a vector of zeros has no direction, and its distance to every paragraph means nothing. Given."""
    vector = embed(query)
    return vector if bool(np.any(vector)) else None


def vector_ids(conn: Connection, groups: list[str], query: str, n: int = POOL) -> list[str]:
    """The vector branch alone: "<document>#<anchor>" of the n nearest paragraphs the person may see. Given."""
    rows = conn.execute(
        "SELECT p.document_id || '#' || p.anchor FROM passages p JOIN documents d ON d.id = p.document_id "
        "WHERE %s::vector IS NOT NULL AND may_see(d.audience, d.allowed, %s) "
        "ORDER BY p.embedding <=> %s, p.document_id, p.anchor LIMIT %s",
        (query_vector(query), groups, query_vector(query), n),
    ).fetchall()
    return [str(r) for (r,) in rows]


def text_ids(conn: Connection, groups: list[str], query: str, n: int = POOL) -> list[str]:
    """The full-text branch alone: "<document>#<anchor>" of the n best matches the person may see (step 5.1). Given."""
    rows = conn.execute(
        "SELECT p.document_id || '#' || p.anchor FROM passages p JOIN documents d ON d.id = p.document_id, "
        "websearch_to_tsquery('english', %s) AS q WHERE p.body_tsv @@ q AND may_see(d.audience, d.allowed, %s) "
        "ORDER BY ts_rank(p.body_tsv, q) DESC, p.document_id, p.anchor LIMIT %s",
        (query, groups, n),
    ).fetchall()
    return [str(r) for (r,) in rows]


def fuse(ranked: list[list[str]], rrf_k: int = RRF_K) -> list[tuple[str, float]]:
    """Reciprocal rank fusion in Python, to check the SQL against: every id scores the sum, over the lists it is in,
    of 1 / (rrf_k + its rank in that list), counting ranks from 1. Sorted by score from high to low, then by id, as
    the SQL does, before the scores are rounded to 9 decimal places, so two scores that round alike keep their
    order."""
    scores: dict[str, float] = {}
    for ids in ranked:
        for rank, item in enumerate(ids, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (rrf_k + rank)
    order = sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))
    return [(item, round(score, 9)) for item, score in order]


def hybrid_search(
    conn: Connection, groups: list[str], query: str, k: int = 5, pool: int = POOL, rrf_k: int = RRF_K
) -> list[Fused]:
    """Both searches and their fusion in one SQL query, with the permission filter in both branches.

    - The vector branch: the `pool` nearest paragraphs the person may see, by `embedding <=> <query_vector(query)>`,
      numbered 1, 2, ... with row_number() in that order (ties by document and anchor). When query_vector gives None,
      the branch brings nothing (`WHERE %(q)s::vector IS NOT NULL`).
    - The full-text branch: the `pool` best paragraphs the person may see that match websearch_to_tsquery('english',
      query), numbered by ts_rank from high to low (ties by document and anchor).
    - Fusion: a FULL OUTER JOIN of the two on (document, anchor); the score is the sum of 1 / (rrf_k + rank) over the
      branches the paragraph is in. The k best by score from high to low, then by document and anchor, each with its
      rank in each branch (None where it is not in that branch) and its score rounded to 9 decimal places.

    may_see is in both branches: a branch without it would bring a forbidden paragraph into the fusion.
    """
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
        )
        SELECT coalesce(v.document_id, t.document_id) AS document, coalesce(v.anchor, t.anchor) AS anchor,
               coalesce(1.0 / (%(rrf)s + v.rank), 0) + coalesce(1.0 / (%(rrf)s + t.rank), 0) AS score,
               v.rank, t.rank
        FROM vector v FULL OUTER JOIN text t ON (v.document_id, v.anchor) = (t.document_id, t.anchor)
        ORDER BY score DESC, document, anchor LIMIT %(k)s
        """,
        {"q": query_vector(query), "groups": groups, "pool": pool, "text": query, "rrf": rrf_k, "k": k},
    ).fetchall()
    return [
        Fused(
            document=str(d),
            anchor=str(a),
            score=round(float(s), 9),
            vector_rank=None if v is None else int(v),
            text_rank=None if t is None else int(t),
        )
        for d, a, s, v, t in rows
    ]


def explain(hit: Fused) -> str:
    """One line on why a paragraph is where it is: "<document>#<anchor>: vector rank <n or "none">, text rank <n or
    "none">, score <score with 6 decimal places>"."""
    vector = "none" if hit.vector_rank is None else str(hit.vector_rank)
    text = "none" if hit.text_rank is None else str(hit.text_rank)
    return f"{hit.document}#{hit.anchor}: vector rank {vector}, text rank {text}, score {hit.score:.6f}"


if __name__ == "__main__":
    print("Model:", MODEL)
    with pglite() as url, fresh_schema(url) as conn:
        create_index(conn)
        for query in ("bin not emptied", "POL-WST-002", "how much is a residents permit"):
            print(f"\n{query!r}")
            print("  vector:", vector_ids(conn, [], query, 3))
            print("  text:  ", text_ids(conn, [], query, 3))
            for hit in hybrid_search(conn, [], query, k=3):
                print("  hybrid:", explain(hit))
