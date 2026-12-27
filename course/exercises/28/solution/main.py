"""Step 2.5: leaks around the passage. Titles, counts, "nothing found", caches and logs that give away what the search
withholds.

Run it with `python main.py`: it shows what a resident and a policy officer see for the same requests.
"""

import hashlib
import hmac
import json
import os

from council import MODEL, POLICY, RESIDENT, create_council, vector_of
from database import Connection, fresh_schema, pglite
from pydantic import BaseModel, ConfigDict

# Below this similarity a paragraph is not evidence for an answer. The course chooses it from the golden set in
# Module 7; this step takes it as given.
MIN_SIMILARITY = 0.3
NOTHING_FOUND = "No document you can see answers this."
# The key for the log's fingerprints comes from the environment in production; the run below uses a demonstration key.
LOG_KEY_VARIABLE = "COURSE_LOG_KEY"


class Hit(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    document: str
    title: str
    anchor: str
    text: str
    similarity: float


class Results(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    hits: list[Hit]
    notice: str | None


def search_hits(conn: Connection, groups: list[str], query: str, k: int = 5) -> list[Hit]:
    """Step 2.2's search with the filter in the query, given, with each paragraph's title and text."""
    rows = conn.execute(
        "SELECT d.id, d.title, p.anchor, p.body, 1 - (e.embedding <=> %(q)s) FROM passage_embeddings e "
        "JOIN documents d ON d.id = e.document_id AND d.current_version = e.version "
        "JOIN passages p ON (p.document_id, p.version, p.anchor) = (e.document_id, e.version, e.anchor) "
        "WHERE e.model = %(model)s AND may_see(d.audience, d.allowed, %(groups)s) "
        "ORDER BY e.embedding <=> %(q)s, d.id, p.anchor LIMIT %(k)s",
        {"q": vector_of(query), "model": MODEL, "groups": groups, "k": k},
    ).fetchall()
    return [
        Hit(document=str(d), title=str(t), anchor=str(a), text=str(b), similarity=round(float(s), 6))
        for d, t, a, b, s in rows
    ]


def normalise(query: str) -> str:
    """The query with spaces at the ends removed and every run of white space made one space, in lower case. Given."""
    return " ".join(query.split()).lower()


def cache_key(groups: list[str], query: str, k: int) -> str:
    """The key under which a search's results are cached: the SHA-256, in hex, of the JSON text of
    {"groups": <groups, sorted, without repeats>, "query": normalise(query), "k": k}, written with sort_keys=True.

    The groups are part of the key, so two people who may see different things never share a cached answer; their
    order and repeats are not, so the same groups always share one.
    """
    payload = {"groups": sorted(set(groups)), "query": normalise(query), "k": k}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def suggest_titles(conn: Connection, groups: list[str], prefix: str, limit: int = 5) -> list[str]:
    """Titles that start with `prefix`, ignoring case, for the search box's suggestions: only titles of documents the
    council publishes now and the person may see (may_see in the same query), sorted, at most `limit`.

    The prefix is the person's own text: `%`, `_` and `\\` in it are matched as themselves, not as LIKE's wildcards.
    An empty or blank prefix suggests nothing.
    """
    if not prefix.strip():
        return []
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    rows = conn.execute(
        "SELECT title FROM documents WHERE current_version IS NOT NULL AND may_see(audience, allowed, %s) "
        "AND title ILIKE %s ESCAPE '\\' ORDER BY title LIMIT %s",
        (groups, escaped + "%", limit),
    ).fetchall()
    return [str(t) for (t,) in rows]


def results_for(conn: Connection, groups: list[str], query: str, k: int = 5) -> Results:
    """What the person asking is shown: the hits from search_hits whose similarity is at least MIN_SIMILARITY, and a
    notice.

    When no hit is good enough, the notice is NOTHING_FOUND and hits is empty, whether nothing matched at all or
    everything that matched is withheld: the person cannot tell the two apart. Otherwise the notice is None. Never a
    count of what was withheld.
    """
    hits = [hit for hit in search_hits(conn, groups, query, k) if hit.similarity >= MIN_SIMILARITY]
    return Results(hits=hits, notice=None if hits else NOTHING_FOUND)


def log_record(person: str, groups: list[str], query: str, results: Results, key: bytes) -> dict[str, object]:
    """One log record for a search, for the people who run the service, who may not see what the person saw.

    {"person": person, "groups": <sorted, without repeats>,
     "query_hmac": <HMAC-SHA256 of normalise(query), with `key`, in hex>,
     "query_words": <how many words in normalise(query)>,
     "results": ["<document>#<anchor>", ...], "nothing_found": <True or False>}

    The query's words are not logged: a resident's question can hold their own personal details. A plain SHA-256 of a
    short question can be reversed by guessing it, so the fingerprint is an HMAC (`hmac.new(key, ..., "sha256")`)
    with a key the service keeps, and the log's readers do not have. An empty key raises ValueError("the log key is
    empty"). Titles and text are not logged either: ids are enough for someone with access to look them up.
    """
    if not key:
        raise ValueError("the log key is empty")
    words = normalise(query)
    return {
        "person": person,
        "groups": sorted(set(groups)),
        "query_hmac": hmac.new(key, words.encode("utf-8"), "sha256").hexdigest(),
        "query_words": len(words.split()),
        "results": [f"{hit.document}#{hit.anchor}" for hit in results.hits],
        "nothing_found": results.notice is not None,
    }


if __name__ == "__main__":
    with pglite() as url, fresh_schema(url) as conn:
        create_council(conn)
        for name, groups in (("resident", RESIDENT), ("policy officer", POLICY)):
            print(f"\nAs a {name}")
            print("  Suggestions for 'dr':", suggest_titles(conn, groups, "dr"))
            results = results_for(conn, groups, "which roads are in the new parking zone")
            print("  Parking zone:", results.notice or [h.document for h in results.hits])
            key = os.environ.get(LOG_KEY_VARIABLE, "acme-demonstration-log-key-not-a-secret").encode("utf-8")
            print("  Log:", log_record(name, groups, "which roads are in the new parking zone", results, key))
            print("  Cache key:", cache_key(groups, "which roads are in the new parking zone", 5)[:16], "...")
