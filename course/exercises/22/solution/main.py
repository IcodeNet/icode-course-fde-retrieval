"""Step 2.2: the filter inside the query. A search that returns only what the person asking may see, and stays full.

Run it with `python main.py`: it asks the same question as a resident and as a property officer, three ways.
"""

from collections.abc import Callable, Mapping

from council import CABINET, HOUSING, MODEL, PROPERTY, RESIDENT, create_council, vector_of
from database import Connection, fresh_schema, pglite
from pydantic import BaseModel, ConfigDict

ITERATIVE_MODES = ("off", "relaxed_order", "strict_order")


class Hit(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    document: str
    anchor: str
    similarity: float


Search = Callable[[Connection, list[str], str, int], list[Hit]]


def search_unfiltered(conn: Connection, groups: list[str], query: str, k: int = 5) -> list[Hit]:
    """The demo's search, given: the nearest current paragraphs, for anyone. `groups` is ignored."""
    rows = conn.execute(
        "SELECT e.document_id, e.anchor, 1 - (e.embedding <=> %s) FROM passage_embeddings e "
        "JOIN documents d ON d.id = e.document_id AND d.current_version = e.version "
        "WHERE e.model = %s ORDER BY e.embedding <=> %s, e.document_id, e.anchor LIMIT %s",
        (vector_of(query), MODEL, vector_of(query), k),
    ).fetchall()
    return [Hit(document=str(d), anchor=str(a), similarity=round(float(s), 6)) for d, a, s in rows]


def search_then_filter(conn: Connection, groups: list[str], query: str, k: int = 5) -> list[Hit]:
    """The first fix most teams try, given: rank for anyone, then drop in Python what the person may not see.

    It shows nothing forbidden in the end, and it is still wrong: forbidden paragraphs have reached this code, where a
    log line or a cache can keep them, and the results come back short when most of the top k are forbidden.
    """
    hits = search_unfiltered(conn, groups, query, k)
    allowed = {
        str(d)
        for (d,) in conn.execute("SELECT id FROM documents WHERE may_see(audience, allowed, %s)", (groups,)).fetchall()
    }
    return [hit for hit in hits if hit.document in allowed]


def search(
    conn: Connection,
    groups: list[str],
    query: str,
    k: int = 5,
    ef_search: int = 40,
    iterative: str = "relaxed_order",
) -> list[Hit]:
    """The `k` paragraphs nearest to `query` that a person with `groups` may see, nearest first, ties by document then
    anchor, with similarity (1 minus cosine distance) rounded to 6 places.

    - The permission filter, `may_see(d.audience, d.allowed, <groups>)`, is in the same SQL query as the vector search,
      with the current-version and model filters, so no row the person may not see ever leaves the database.
    - In one transaction, set `hnsw.ef_search` and `hnsw.iterative_scan` with `set_config(..., true)`, and turn off
      `enable_sort`, so that PostgreSQL reads the rows in the HNSW index's order instead of reading them all and
      sorting them, which its planner prefers on a table this small (step 1.5 does the same with `enable_seqscan`).
      Check first: ef_search from 1 to 1000, iterative one of ITERATIVE_MODES, otherwise ValueError
      ("ef_search must be from 1 to 1000" or "iterative must be off, relaxed_order or strict_order").
    - Sort the rows the index returns again in an outer query (a MATERIALIZED common table expression), because
      relaxed_order can return them slightly out of order.
    - Every value is a parameter.
    """
    if not 1 <= ef_search <= 1000:
        raise ValueError("ef_search must be from 1 to 1000")
    if iterative not in ITERATIVE_MODES:
        raise ValueError("iterative must be off, relaxed_order or strict_order")
    vector = vector_of(query)
    with conn.transaction():
        for name, value in (
            ("hnsw.ef_search", str(ef_search)),
            ("hnsw.iterative_scan", iterative),
            ("enable_sort", "off"),
        ):
            conn.execute("SELECT set_config(%s, %s, true)", (name, value))
        rows = conn.execute(
            "WITH found AS MATERIALIZED ("
            "SELECT e.document_id, e.anchor, e.embedding <=> %(q)s AS distance FROM passage_embeddings e "
            "JOIN documents d ON d.id = e.document_id AND d.current_version = e.version "
            "WHERE e.model = %(model)s AND may_see(d.audience, d.allowed, %(groups)s) "
            "ORDER BY e.embedding <=> %(q)s LIMIT %(k)s"
            ") SELECT document_id, anchor, distance FROM found ORDER BY distance, document_id, anchor",
            {"q": vector, "model": MODEL, "groups": groups, "k": k},
        ).fetchall()
    return [Hit(document=str(d), anchor=str(a), similarity=round(1 - float(x), 6)) for d, a, x in rows]


def count_results(conn: Connection, groups: list[str], query: str, min_similarity: float) -> int:
    """How many current paragraphs a person with `groups` may see whose similarity to `query` is at least
    `min_similarity`. The count obeys the same permission filter as the results: "About 180 results" for a resident
    who is shown 31 tells them that about 149 exist that they may not see.
    """
    row = conn.execute(
        "SELECT count(*) FROM passage_embeddings e "
        "JOIN documents d ON d.id = e.document_id AND d.current_version = e.version "
        "WHERE e.model = %s AND may_see(d.audience, d.allowed, %s) AND 1 - (e.embedding <=> %s) >= %s",
        (MODEL, groups, vector_of(query), min_similarity),
    ).fetchone()
    assert row is not None
    return int(row[0])


def leaks(conn: Connection, people: Mapping[str, list[str]], queries: list[str], run: Search) -> list[str]:
    """The test a customer asks for: every person runs every query through `run`, and every result is checked against
    the documents table, apart from the search, with may_see.

    Return one line per result a person may not see, in the order found (people in order, then queries, then hits):
    "<person> got <document> for query <n>", where <n> is the query's position in `queries` from 1. The line names the
    document by id and the query by number, never by its words: this report goes to people who may see neither.
    """
    found: list[str] = []
    for person, groups in people.items():
        for number, query in enumerate(queries, start=1):
            for hit in run(conn, groups, query, 10):
                row = conn.execute(
                    "SELECT may_see(audience, allowed, %s) FROM documents WHERE id = %s", (groups, hit.document)
                ).fetchone()
                if row is None or row[0] is not True:
                    found.append(f"{person} got {hit.document} for query {number}")
    return found


if __name__ == "__main__":
    question = "Is the Mill Lane depot being sold"
    with pglite() as url, fresh_schema(url) as conn:
        create_council(conn)
        for name, groups in (("resident", RESIDENT), ("property officer", PROPERTY)):
            print(f"\nAs a {name}: {question}")
            print("  unfiltered:       ", [h.document for h in search_unfiltered(conn, groups, question)])
            print("  then filtered:    ", [h.document for h in search_then_filter(conn, groups, question)])
            print("  filter in query:  ", [h.document for h in search(conn, groups, question)])
            print("  count, similarity >= 0.3:", count_results(conn, groups, question, 0.3))
        people = {"resident": RESIDENT, "housing officer": HOUSING, "councillor": CABINET}
        print("\nLeaks of the unfiltered search:", len(leaks(conn, people, [question], search_unfiltered)))
        print("Leaks of the filtered search:  ", len(leaks(conn, people, [question], search)))
