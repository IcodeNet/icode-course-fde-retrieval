"""Step 5.1: full-text search in PostgreSQL. A tsvector beside every paragraph, queries written the way people type
them, the permission filter in the same query, and reference numbers found by their number.

Run it with `python main.py`: it searches the council's paragraphs as a resident and as the policy team.
"""

from database import Connection, fresh_schema, pglite
from pydantic import BaseModel, ConfigDict
from search_store import create_council

# The text search configuration: "english" stems words (collected and collection become collect) and drops common
# words such as "not" and "the". "simple" only lowers the case. The generated column (text_search_migration) is fixed
# at "english" too: the column and the query must use the same configuration, so change both or neither.
CONFIG = "english"


class Hit(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    document: str
    anchor: str
    rank: float


def text_search_migration() -> str:
    """The SQL that adds full-text search to the passages table, as two statements:

    1. a column `body_tsv` of type tsvector, `GENERATED ALWAYS AS (to_tsvector('english', body)) STORED`, so that
       PostgreSQL keeps it in step with the paragraph's words on every insert and update, and no loader can forget it;
    2. a GIN index on it, named `passages_body_tsv`, so that a search does not read every paragraph.
    """
    return (
        "ALTER TABLE passages ADD COLUMN body_tsv tsvector "
        "GENERATED ALWAYS AS (to_tsvector('english', body)) STORED; "
        "CREATE INDEX passages_body_tsv ON passages USING gin (body_tsv);"
    )


def query_terms(conn: Connection, query: str) -> str:
    """What PostgreSQL searches for when someone types `query`: websearch_to_tsquery(CONFIG, query) as text. Quoted
    words become a phrase, "or" becomes |, a leading "-" becomes "not", words are stemmed and common words dropped."""
    row = conn.execute("SELECT websearch_to_tsquery(%s, %s)::text", (CONFIG, query)).fetchone()
    return "" if row is None else str(row[0])


def text_search(conn: Connection, groups: list[str], query: str, k: int = 5) -> list[Hit]:
    """The k paragraphs that best match `query` by their words, among the documents the person may see.

    One query: `body_tsv @@ websearch_to_tsquery(CONFIG, query)` and may_see(audience, allowed, groups) in the same
    WHERE clause, ranked by ts_rank(body_tsv, the same tsquery) from high to low, then by document and anchor so that
    equal ranks come in a fixed order. The rank is rounded to 6 decimal places. A query with no searchable words
    (only common words, or nothing) finds nothing.
    """
    rows = conn.execute(
        "SELECT p.document_id, p.anchor, ts_rank(p.body_tsv, q) AS rank "
        "FROM passages p JOIN documents d ON d.id = p.document_id, websearch_to_tsquery(%s, %s) AS q "
        "WHERE p.body_tsv @@ q AND may_see(d.audience, d.allowed, %s) "
        "ORDER BY rank DESC, p.document_id, p.anchor LIMIT %s",
        (CONFIG, query, groups, k),
    ).fetchall()
    return [Hit(document=str(d), anchor=str(a), rank=round(float(r), 6)) for d, a, r in rows]


if __name__ == "__main__":
    with pglite() as url, fresh_schema(url) as conn:
        create_council(conn)
        conn.execute(text_search_migration())
        for query in ("POL-WST-002", "bin not emptied", '"garden waste" -charge', "how much is a parking permit"):
            print(f"\n{query!r} is searched as {query_terms(conn, query)!r}")
            for name, groups in (("resident", []), ("policy team", ["officers", "team:policy"])):
                print(f"  {name}:", [f"{h.document}#{h.anchor}" for h in text_search(conn, groups, query)])
