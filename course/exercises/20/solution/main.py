"""Step 2.1: the access model as tables. Who is in which group, and the council's rule as a function in SQL.

Run it with `python main.py`: it loads the council's documents and people into PGlite, and prints what each person
may see, and any allowed group that does not exist.
"""

from database import Connection, fresh_schema, pglite

# Documents as in Module 1 (one row each here: this step is about who may see them, not their text), the council's
# groups, and who is in each. A group's name is lower case: a kind, a colon and a name ("service:housing"), or a single
# word ("officers", "members").
SCHEMA_SQL = """
CREATE TABLE documents (
    id text PRIMARY KEY CHECK (id ~ '^[A-Z0-9]+(-[A-Z0-9]+)*$'),
    title text NOT NULL CHECK (length(trim(title)) > 0),
    audience text NOT NULL CHECK (audience IN ('public', 'officers', 'restricted')),
    allowed text[] NOT NULL DEFAULT '{}' CHECK (array_position(allowed, NULL) IS NULL),
    current_version integer CHECK (current_version > 0)
);
CREATE TABLE groups (
    name text PRIMARY KEY CHECK (name ~ '^[a-z]+(:[a-z0-9-]+)?$')
);
CREATE TABLE memberships (
    person text NOT NULL,
    group_name text NOT NULL REFERENCES groups (name) ON DELETE CASCADE,
    PRIMARY KEY (person, group_name)
);
"""

GROUPS = ["officers", "members", "service:housing", "service:property", "committee:cabinet", "team:policy"]
MEMBERSHIPS = {
    "officer-housing-1": ["officers", "service:housing"],
    "officer-property-1": ["officers", "service:property"],
    "councillor-cabinet-1": ["members", "committee:cabinet"],
    "officer-policy-1": ["officers", "team:policy"],
}
# (id, title, audience, allowed, current version). LIC-FEES-2025 is withdrawn. CAB-2026-12-01-04 names a group,
# "committee:cabnet", that does not exist: a typing mistake in the source system.
DOCUMENTS: list[tuple[str, str, str, list[str], int | None]] = [
    ("POL-WST-002", "Garden waste collection policy", "public", [], 1),
    ("HR-POL-021", "Lone working procedure", "officers", [], 2),
    (
        "CAB-2026-11-07-06",
        "Disposal of land at Mill Lane depot",
        "restricted",
        ["committee:cabinet", "service:property"],
        1,
    ),
    ("DRAFT-PKG-001", "Draft parking enforcement policy", "restricted", ["team:policy"], 1),
    ("CAB-2026-12-01-04", "Station Yard lease", "restricted", ["committee:cabnet"], 1),
    ("LIC-FEES-2025", "Taxi licensing fees 2025/26", "public", [], None),
]


def create_council(conn: Connection) -> None:
    """Create the tables and load the groups, memberships and documents. Given."""
    conn.execute(SCHEMA_SQL)
    with conn.cursor() as cursor:
        cursor.executemany("INSERT INTO groups VALUES (%s)", [(g,) for g in GROUPS])
        cursor.executemany(
            "INSERT INTO memberships VALUES (%s, %s)",
            [(person, group) for person, groups in MEMBERSHIPS.items() for group in groups],
        )
        cursor.executemany("INSERT INTO documents VALUES (%s, %s, %s, %s, %s)", DOCUMENTS)


def may_see_function() -> str:
    """The SQL that creates `may_see(audience text, allowed text[], groups text[]) RETURNS boolean`.

    Step 0.1's rule, kept by the database: "public" is true for everyone; "officers" is true when "officers" is one of
    `groups`; "restricted" is true when `allowed` and `groups` share a group (`&&`, array overlap); any other audience
    is false. It never returns NULL: a person with no groups (an empty array or NULL) is a resident, and gets false for
    anything that is not public. `= ANY` gives NULL, not false, when nothing matches and the array holds a NULL element
    (`&&` skips NULL elements and gives false); both give NULL when an array is NULL. So coalesce each comparison's
    result to false. Mark it IMMUTABLE: the same arguments always give the same answer.
    """
    return """
CREATE FUNCTION may_see(audience text, allowed text[], groups text[]) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE audience
        WHEN 'public' THEN true
        WHEN 'officers' THEN coalesce('officers' = ANY (groups), false)
        WHEN 'restricted' THEN coalesce(allowed && groups, false)
        ELSE false
    END
$$;
"""


def groups_of(conn: Connection, person: str) -> list[str]:
    """The groups `person` is in, sorted. A person with no memberships, such as any resident, has none: []."""
    rows = conn.execute(
        "SELECT group_name FROM memberships WHERE person = %s ORDER BY group_name", (person,)
    ).fetchall()
    return [str(name) for (name,) in rows]


def visible_documents(conn: Connection, groups: list[str]) -> list[str]:
    """The ids of the documents a person with `groups` may see, sorted, decided by may_see in SQL.

    Only documents the council publishes now: a withdrawn document (current_version NULL) is not listed.
    """
    rows = conn.execute(
        "SELECT id FROM documents WHERE current_version IS NOT NULL AND may_see(audience, allowed, %s) ORDER BY id",
        (groups,),
    ).fetchall()
    return [str(d) for (d,) in rows]


def unknown_groups(conn: Connection) -> list[tuple[str, str]]:
    """Every (document id, group) where a document allows a group that the groups table does not have, sorted.

    Deny by default keeps such a document safe, because nobody is in a group that does not exist; but nobody can see
    it either, and nobody notices. This report goes to the records manager, who fixes the source.
    """
    rows = conn.execute(
        "SELECT d.id, g.name FROM documents d CROSS JOIN LATERAL unnest(d.allowed) AS g(name) "
        "WHERE NOT EXISTS (SELECT 1 FROM groups WHERE groups.name = g.name) ORDER BY d.id, g.name"
    ).fetchall()
    return [(str(d), str(g)) for d, g in rows]


if __name__ == "__main__":
    with pglite() as url, fresh_schema(url) as conn:
        create_council(conn)
        conn.execute(may_see_function())
        for person in ["resident-1", *MEMBERSHIPS]:
            groups = groups_of(conn, person)
            print(f"{person} {groups}: {', '.join(visible_documents(conn, groups))}")
        for document, group in unknown_groups(conn):
            print(f"Unknown group: {document} allows {group}")
