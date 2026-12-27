"""Step 1.5: exact or approximate. An HNSW index, what it gives up, and filtered searches that come back short.

Run it with `python main.py`: it fills a table with 2,000 synthetic vectors, builds the index, and prints recall at a
few settings, with and without a filter.
"""

import numpy as np
from database import Connection, fresh_schema, pglite
from psycopg import sql
from pydantic import BaseModel, ConfigDict

# Synthetic vectors, to measure the index, not the council's text: 2,000 rows of 32 random numbers, each tenth row
# public and the rest for officers. 32 numbers keep the build fast; HNSW works the same way at 384.
ROWS = 2000
DIMENSIONS = 32
SEED = 7
INDEX = "bench_embedding_hnsw"
ITERATIVE_MODES = ("off", "relaxed_order", "strict_order")

BENCH_SQL = f"""
CREATE TABLE bench (
    id integer PRIMARY KEY,
    audience text NOT NULL,
    embedding vector({DIMENSIONS}) NOT NULL
)
"""


class Setting(BaseModel):
    """How one search runs: the HNSW index or an exact scan, and the index's two query-time settings."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    exact: bool = False
    ef_search: int = 40
    iterative: str = "off"


def fill_bench(conn: Connection, rows: int = ROWS, seed: int = SEED) -> None:
    """Create the bench table and fill it with synthetic vectors, the same on every computer. Given."""
    rng = np.random.default_rng(seed)
    conn.execute(BENCH_SQL)
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO bench (id, audience, embedding) VALUES (%s, %s, %s)",
            [
                (i, "public" if i % 10 == 0 else "officers", rng.standard_normal(DIMENSIONS).astype(np.float32))
                for i in range(rows)
            ],
        )


def queries(count: int, seed: int = SEED + 1) -> list[list[float]]:
    """Synthetic query vectors. Given."""
    rng = np.random.default_rng(seed)
    return [[float(x) for x in rng.standard_normal(DIMENSIONS)] for _ in range(count)]


def create_hnsw_index(conn: Connection, m: int = 16, ef_construction: int = 64) -> str:
    """Build the HNSW index on bench.embedding for cosine distance, and return its name, INDEX.

    `m` is how many neighbours each point keeps in the graph, from 2 to 100; `ef_construction` is how many candidates
    the build considers for each point, and must be at least 2 * m. Check both before building, and raise ValueError
    ("m must be from 2 to 100" or "ef_construction must be at least 2 * m") otherwise. The index is named INDEX, uses
    `vector_cosine_ops`, and takes m and ef_construction in its WITH clause.
    """
    if not 2 <= m <= 100:
        raise ValueError("m must be from 2 to 100")
    if ef_construction < 2 * m:
        raise ValueError("ef_construction must be at least 2 * m")
    conn.execute(
        sql.SQL(
            "CREATE INDEX {} ON bench USING hnsw (embedding vector_cosine_ops) WITH (m = {}, ef_construction = {})"
        ).format(sql.Identifier(INDEX), sql.Literal(m), sql.Literal(ef_construction))
    )
    return INDEX


def apply_setting(conn: Connection, setting: Setting) -> None:
    """Apply `setting` for the current transaction only, with `SELECT set_config(name, value, true)`.

    - Check first: ef_search from 1 to 1000, iterative one of ITERATIVE_MODES; otherwise ValueError
      ("ef_search must be from 1 to 1000" or "iterative must be off, relaxed_order or strict_order").
    - hnsw.ef_search and hnsw.iterative_scan take the setting's values.
    - exact: enable_indexscan off, so PostgreSQL compares the query with every row.
    - not exact: enable_seqscan off, so PostgreSQL uses the index even on a table this small. On a table of millions of
      rows the planner chooses the index by itself.
    Values are passed as parameters, never written into the SQL.
    """
    if not 1 <= setting.ef_search <= 1000:
        raise ValueError("ef_search must be from 1 to 1000")
    if setting.iterative not in ITERATIVE_MODES:
        raise ValueError("iterative must be off, relaxed_order or strict_order")
    values = {"hnsw.ef_search": str(setting.ef_search), "hnsw.iterative_scan": setting.iterative}
    values["enable_indexscan" if setting.exact else "enable_seqscan"] = "off"
    for name, value in values.items():
        conn.execute("SELECT set_config(%s, %s, true)", (name, value))


def uses_index(conn: Connection, setting: Setting) -> bool:
    """True when the plan of a search with `setting` uses the HNSW index. Given: it reads EXPLAIN."""
    with conn.transaction():
        apply_setting(conn, setting)
        plan = conn.execute(
            "EXPLAIN SELECT id FROM bench ORDER BY embedding <=> %s LIMIT 10", (np.zeros(DIMENSIONS, np.float32),)
        ).fetchall()
    return any(INDEX in str(line) for (line,) in plan)


def search(conn: Connection, query: list[float], k: int, setting: Setting, audience: str | None = None) -> list[int]:
    """The ids of the `k` rows nearest to `query` by cosine distance, nearest first, ties by id.

    Inside one transaction, apply_setting, then search. With `audience`, keep only rows of that audience, in the same
    query, passed as a parameter. An iterative scan in relaxed_order can return rows slightly out of order, so sort the
    rows the index returns by distance (then id) in an outer query: a MATERIALIZED common table expression keeps
    PostgreSQL from folding the two together.
    """
    vector = np.array(query, dtype=np.float32)
    # The audience is a parameter, like every value: never written into the SQL.
    where = "WHERE audience = %(audience)s" if audience is not None else ""
    statement = sql.SQL(
        "WITH found AS MATERIALIZED ("
        "SELECT id, embedding <=> %(query)s AS distance FROM bench " + where + " ORDER BY embedding <=> %(query)s "
        "LIMIT %(k)s) SELECT id FROM found ORDER BY distance, id"
    )
    with conn.transaction():
        apply_setting(conn, setting)
        rows = conn.execute(statement, {"query": vector, "audience": audience, "k": k}).fetchall()
    return [int(row[0]) for row in rows]


def recall(conn: Connection, probes: list[list[float]], k: int, setting: Setting, audience: str | None = None) -> float:
    """The share of the exact top `k` that a search with `setting` also finds, averaged over `probes`.

    For each probe: the exact answer is search(..., Setting(exact=True), audience); the probe's recall is how many of
    those ids the search with `setting` returns, divided by how many ids the exact answer has. A probe whose exact
    answer is empty counts as 1.0. No probes raises ValueError("recall needs at least one probe"). Rounded to 4 places.
    """
    if not probes:
        raise ValueError("recall needs at least one probe")
    shares: list[float] = []
    for probe in probes:
        exact = search(conn, probe, k, Setting(exact=True), audience)
        found = set(search(conn, probe, k, setting, audience))
        shares.append(len(found & set(exact)) / len(exact) if exact else 1.0)
    return round(sum(shares) / len(shares), 4)


if __name__ == "__main__":
    probes = queries(20)
    with pglite() as url, fresh_schema(url) as conn:
        fill_bench(conn)
        create_hnsw_index(conn)
        indexed, exact = uses_index(conn, Setting()), uses_index(conn, Setting(exact=True))
        print(f"The index is used: {indexed}; by an exact scan: {exact}")
        for ef in (10, 40, 100):
            print(f"ef_search {ef:>3}: recall@10 {recall(conn, probes, 10, Setting(ef_search=ef)):.2f}")
        for mode in ITERATIVE_MODES:
            setting = Setting(ef_search=10, iterative=mode)
            counts = [len(search(conn, p, 10, setting, "public")) for p in probes]
            print(f"public only, ef_search 10, iterative {mode}: on average {sum(counts) / len(counts):.1f} of 10 rows")
