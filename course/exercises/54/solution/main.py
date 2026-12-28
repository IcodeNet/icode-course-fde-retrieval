"""Step 5.3: reranking with a cross-encoder. Step 5.2's fused candidates, read again with the question by a reranker,
and put in a better order. The reranker is a stand-in, acme-overlap-reranker (search_store.py), and the tests and this
demo play its recorded scores from scores.json.

Run it with `python main.py`: it shows the fused order and the reranked order for a resident's questions.
"""

import json
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
from database import Connection, fresh_schema, pglite
from pydantic import BaseModel, ConfigDict
from search_store import RERANKER, create_council, embed

HERE = Path(__file__).resolve().parent
# Step 5.1's column and index, given.
TEXT_SEARCH_SQL = (
    "ALTER TABLE passages ADD COLUMN body_tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', body)) STORED; "
    "CREATE INDEX passages_body_tsv ON passages USING gin (body_tsv);"
)
RRF_K = 60
POOL = 20
# How many fused candidates the reranker reads. Each costs one pass of the model; Module 7 chooses it.
DEPTH = 10

# A scorer reads one question with many paragraphs and returns one score for each, higher is more relevant.
Scorer = Callable[[str, Sequence[str]], list[float]]


class Candidate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    document: str
    anchor: str
    text: str


class Reranked(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    document: str
    anchor: str
    fused_rank: int
    score: float | None


def create_index(conn: Connection) -> None:
    """The council's documents with step 5.1's full-text column. Given."""
    create_council(conn)
    conn.execute(TEXT_SEARCH_SQL)


def fused_candidates(conn: Connection, groups: list[str], query: str, n: int = POOL) -> list[Candidate]:
    """Step 5.2's hybrid search, given: the n best paragraphs the person may see, in fused order, with their text."""
    vector = embed(query)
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
        ORDER BY f.score DESC, f.document, f.anchor LIMIT %(n)s
        """,
        {
            "q": vector if bool(np.any(vector)) else None,
            "groups": groups,
            "pool": POOL,
            "text": query,
            "rrf": RRF_K,
            "n": n,
        },
    ).fetchall()
    return [Candidate(document=str(d), anchor=str(a), text=str(t)) for d, a, t in rows]


def rerank(question: str, candidates: Sequence[Candidate], scorer: Scorer, depth: int = DEPTH) -> list[Reranked]:
    """The candidates in a better order: the first `depth` read again by the reranker, the rest as they were.

    - Call `scorer` once, with the question and the texts of the first `depth` candidates, in their fused order.
    - Those candidates come first, by score from high to low; equal scores keep their fused order.
    - The candidates after `depth` follow in their fused order, with no score (None).
    Each carries its place in the fused order, counting from 1 (fused_rank). With no candidates, the scorer is not
    called. A scorer that returns a different number of scores than it was given texts raises ValueError("the
    reranker returned <n> scores for <m> paragraphs").
    """
    if not candidates:
        return []
    head = list(candidates[:depth])
    scores = scorer(question, [c.text for c in head])
    if len(scores) != len(head):
        raise ValueError(f"the reranker returned {len(scores)} scores for {len(head)} paragraphs")
    ranked = sorted(range(len(head)), key=lambda i: (-scores[i], i))
    result = [
        Reranked(document=head[i].document, anchor=head[i].anchor, fused_rank=i + 1, score=scores[i]) for i in ranked
    ]
    result += [
        Reranked(document=c.document, anchor=c.anchor, fused_rank=n, score=None)
        for n, c in enumerate(candidates[depth:], start=depth + 1)
    ]
    return result


def recorded_scorer(path: Path = HERE / "scores.json") -> Scorer:
    """A scorer that plays scores recorded by record_scores.py, and never makes one up: a question and paragraph that
    were not recorded raise KeyError("no recorded score for <question> and <first 40 characters of the paragraph>").

    The file holds {"_about": ..., "model": ..., "scores": [{"question": ..., "paragraph": ..., "score": ...}, ...]}.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    table = {(row["question"], row["paragraph"]): float(row["score"]) for row in data["scores"]}

    def score(question: str, paragraphs: Sequence[str]) -> list[float]:
        found: list[float] = []
        for paragraph in paragraphs:
            if (question, paragraph) not in table:
                raise KeyError(f"no recorded score for {question!r} and {paragraph[:40]!r}")
            found.append(table[(question, paragraph)])
        return found

    return score


def search_and_rerank(
    conn: Connection, groups: list[str], question: str, scorer: Scorer, k: int = 5, depth: int = DEPTH
) -> list[Reranked]:
    """The k best paragraphs the person may see: fused_candidates, then rerank, then the first k.

    The reranker reads only what fused_candidates returned, which the permission filter has already passed: it never
    sees a paragraph the person may not see.
    """
    return rerank(question, fused_candidates(conn, groups, question), scorer, depth)[:k]


if __name__ == "__main__":
    print("Reranker:", RERANKER, "(a stand-in for a cross-encoder; its scores played from scores.json)")
    scorer = recorded_scorer()
    with pglite() as url, fresh_schema(url) as conn:
        create_index(conn)
        for question in ("my wheelie bin was not emptied", "what does a residents parking permit cost"):
            print(f"\n{question!r}")
            print("  fused:   ", [f"{c.document}#{c.anchor}" for c in fused_candidates(conn, [], question, 4)])
            print("  reranked:", [f"{r.document}#{r.anchor}" for r in search_and_rerank(conn, [], question, scorer, 4)])
