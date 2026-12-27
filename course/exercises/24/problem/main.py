"""Step 2.3: row-level security, the second lock. The database keeps the rule even when a query forgets it.

Run it with `python main.py`: it runs a search with no permission filter, as a resident and as a property officer,
with and without row-level security.
"""

import re
from collections.abc import Iterator
from contextlib import contextmanager

from council import MODEL, PROPERTY, RESIDENT, create_council, vector_of
from database import Connection, fresh_schema, pglite
from psycopg.pq import TransactionStatus

ROLE = "council_search"
SEARCH_TABLES = ("documents", "document_versions", "passages", "passage_embeddings")
GROUP_NAME = re.compile(r"[a-z]+(:[a-z0-9-]+)?")
ROLE_REFUSED = (
    "the role council_search exists with powers the search must not have; "
    "remove them, or drop the role, and run this again"
)
IN_TRANSACTION = (
    "as_person needs a connection with no open transaction: inside one, SET LOCAL would last until that one ends"
)
VIEW_PROBLEM = "a view reads as its owner, not through row-level security"
# Privileges that let a role change a table, or bypass its policies, beside reading it. TRUNCATE ignores row-level
# security. MAINTAIN exists from PostgreSQL 17.
CHANGES = ("INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
POWERS = {"rolsuper": "SUPERUSER", "rolbypassrls": "BYPASSRLS", "rolcanlogin": "LOGIN", "rolinherit": "INHERIT"}


def forgetful_search(conn: Connection, query: str, k: int = 10) -> list[str]:
    """A search whose author forgot the permission filter, given: the documents of the nearest current paragraphs."""
    rows = conn.execute(
        "SELECT e.document_id FROM passage_embeddings e "
        "JOIN documents d ON d.id = e.document_id AND d.current_version = e.version "
        "WHERE e.model = %s ORDER BY e.embedding <=> %s, e.document_id, e.anchor LIMIT %s",
        (MODEL, vector_of(query), k),
    ).fetchall()
    return [str(d) for (d,) in rows]


def rls_migration() -> str:
    """The SQL that adds the second lock. It can run again on the same server: roles belong to the whole server.

    1. In a DO block: create the role ROLE ("council_search") if pg_roles has no such role, as
       NOLOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE. If it exists already, adopt it only when it
       has none of those powers (rolsuper, rolbypassrls, rolcanlogin, rolinherit, rolcreatedb, rolcreaterole are all
       false), is a member of no other role, and no role is a member of it (pg_auth_members, both ways); otherwise
       RAISE EXCEPTION with ROLE_REFUSED. A role found by its name alone could bypass every policy, and a login that
       is a member of it could read as it.
    2. Let it use the current schema (`GRANT USAGE ON SCHEMA`, built with format('%I', current_schema()) in a DO
       block) and read the four SEARCH_TABLES (`GRANT SELECT`). Nothing else: it cannot insert, update or delete.
    3. On each of the four tables, `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY`.
    4. A policy on `documents`, FOR SELECT TO council_search: a row is visible when current_version is not NULL and
       `may_see(audience, allowed, <groups>)` is true, where <groups> is the setting `app.groups` read with
       `current_setting('app.groups', true)` (true: NULL when it is not set), split on commas with string_to_array;
       an empty or missing setting is no groups, a resident.
    5. A policy on each of the other three tables, FOR SELECT TO council_search: a row is visible when its document is
       (`EXISTS (SELECT 1 FROM documents d WHERE d.id = document_id)`; the documents policy applies inside it).
    """
    raise NotImplementedError("Not implemented: rls_migration")


@contextmanager
def as_person(conn: Connection, groups: list[str]) -> Iterator[Connection]:
    """Run the block as the search role, for a person with `groups`, in one transaction.

    - Check every group name against GROUP_NAME first, the whole name (`fullmatch`: `$` in a pattern also matches
      before a final line break, so "officers\n" would pass a `match` with `$`). A name that does not match raises
      ValueError("a group name is lower-case letters, then optionally ':' and letters, digits or hyphens"). A comma
      in a name would add a group to the setting.
    - The connection must have no open transaction (`conn.info.transaction_status` is IDLE); otherwise raise
      RuntimeError(IN_TRANSACTION). Inside an outer transaction, psycopg's `transaction()` is only a savepoint, and
      SET LOCAL lasts until the outer transaction ends, after the block.
    - Inside one transaction: `SET LOCAL ROLE council_search`, then set `app.groups` to the names joined with commas,
      with `set_config('app.groups', %s, true)`. Both end with the transaction, so the connection is itself again
      afterwards, whatever happened inside.
    """
    raise NotImplementedError("Not implemented: as_person")


def rls_problems(conn: Connection) -> list[str]:
    """Every way round the second lock that the catalogue shows, as sorted lines; [] means none was found.

    For each relation in the current schema that council_search can read (`has_table_privilege(..., 'SELECT')`):
    - a table or partitioned table (pg_class.relkind 'r' or 'p'):
      "<name>: row-level security is not enabled" and "<name>: row-level security is not forced";
    - a view (relkind 'v') without the option security_invoker set to true, or any materialised view (relkind 'm'):
      "<name>: " + VIEW_PROBLEM, because it reads its tables as its owner;
    - any of them, when the role has any privilege in CHANGES, or MAINTAIN on PostgreSQL 17 or later
      (server_version_num 170000): "<name>: council_search can change it".
    For the role itself, from pg_roles and pg_auth_members:
    - "council_search: the role has <POWER>" for each of rolsuper, rolbypassrls, rolcanlogin, rolinherit that is true,
      named as in POWERS;
    - "council_search: <role> can act as it" for each role that is a member of it;
    - "council_search: it is a member of <role>" for each role it is a member of.
    """
    raise NotImplementedError("Not implemented: rls_problems")


if __name__ == "__main__":
    question = "Is the Mill Lane depot being sold"
    with pglite() as url, fresh_schema(url) as conn:
        create_council(conn)
        print("Without the second lock, the forgetful search gives anyone:", forgetful_search(conn, question, 3))
        conn.execute(rls_migration())
        for name, groups in (("a resident", RESIDENT), ("a property officer", PROPERTY)):
            with as_person(conn, groups):
                print(f"With row-level security, as {name}:", forgetful_search(conn, question, 3))
        print("Problems:", rls_problems(conn) or "none")
