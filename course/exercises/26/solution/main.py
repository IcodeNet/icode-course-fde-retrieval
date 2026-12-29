"""Step 2.4: one request, one identity, one pooled connection.

The person's groups come from a signed sign-in token that the server checks, never from the request's own words; every
request sets them for its own transaction; and a connection goes back to the pool clean. Run it with
`python main.py`: three requests share one pooled connection, and none sees the one before.
"""

import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import jwt
from council import MODEL, PROPERTY, create_council, vector_of
from database import Connection, fresh_schema, pglite
from pgvector.psycopg import register_vector
from psycopg import sql
from psycopg.pq import TransactionStatus
from psycopg_pool import ConnectionPool

ROLE = "council_search"
GROUP_NAME = re.compile(r"[a-z]+(:[a-z0-9-]+)?")
# Who signs the tokens and who they are for: the council's identity provider, and this search service.
ISSUER = "https://login.acme-council.example"
AUDIENCE = "acme-council-search"
INVALID = "the sign-in token is not valid"
# A set-up mistake, not a bad token: RFC 7518, section 3.2, asks for an HS256 key of at least 256 bits, 32 bytes.
KEY_TOO_SHORT = "the signing key is shorter than 32 bytes, the least HS256 allows: fix the service's set-up"
# The longest a token may be valid for, from when it was issued: a token for a hundred years is a forged one, or a
# mistake, either way not a sign-in.
MAX_TOKEN_SECONDS = 60 * 60
IN_TRANSACTION = (
    "as_person needs a connection with no open transaction: inside one, SET LOCAL would last until that one ends"
)

# Step 2.3's lock, given: the search role, and row-level security on the four tables.
RLS_SQL = f"""
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN
        CREATE ROLE {ROLE} NOLOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
    ELSIF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}' AND (rolsuper OR rolbypassrls OR rolcanlogin
            OR rolinherit OR rolcreatedb OR rolcreaterole))
        OR EXISTS (SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.member WHERE r.rolname = '{ROLE}')
        OR EXISTS (SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.roleid WHERE r.rolname = '{ROLE}') THEN
        RAISE EXCEPTION 'the role {ROLE} exists with powers the search must not have; remove them, or drop the role';
    END IF;
END $$;
DO $$ BEGIN EXECUTE format('GRANT USAGE ON SCHEMA %I TO {ROLE}', current_schema()); END $$;
GRANT SELECT ON documents, document_versions, passages, passage_embeddings TO {ROLE};
ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents FORCE ROW LEVEL SECURITY;
ALTER TABLE document_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_versions FORCE ROW LEVEL SECURITY;
ALTER TABLE passages ENABLE ROW LEVEL SECURITY;
ALTER TABLE passages FORCE ROW LEVEL SECURITY;
ALTER TABLE passage_embeddings ENABLE ROW LEVEL SECURITY;
ALTER TABLE passage_embeddings FORCE ROW LEVEL SECURITY;
CREATE POLICY documents_visible ON documents FOR SELECT TO {ROLE} USING (current_version IS NOT NULL
    AND may_see(audience, allowed, string_to_array(nullif(current_setting('app.groups', true), ''), ',')));
CREATE POLICY document_versions_visible ON document_versions FOR SELECT TO {ROLE}
    USING (EXISTS (SELECT 1 FROM documents d WHERE d.id = document_id));
CREATE POLICY passages_visible ON passages FOR SELECT TO {ROLE}
    USING (EXISTS (SELECT 1 FROM documents d WHERE d.id = document_id));
CREATE POLICY passage_embeddings_visible ON passage_embeddings FOR SELECT TO {ROLE}
    USING (EXISTS (SELECT 1 FROM documents d WHERE d.id = document_id));
"""


def create_locked_council(conn: Connection) -> None:
    """The council of council.py, with step 2.3's row-level security. Given."""
    create_council(conn)
    conn.execute(RLS_SQL)


@contextmanager
def as_person(conn: Connection, groups: list[str]) -> Iterator[Connection]:
    """Step 2.3's as_person, given: the search role and the person's groups, for one transaction only."""
    for group in groups:
        if not GROUP_NAME.fullmatch(group):
            raise ValueError("a group name is lower-case letters, then optionally ':' and letters, digits or hyphens")
    if conn.info.transaction_status != TransactionStatus.IDLE:
        raise RuntimeError(IN_TRANSACTION)
    with conn.transaction():
        conn.execute(f"SET LOCAL ROLE {ROLE}")
        conn.execute("SELECT set_config('app.groups', %s, true)", (",".join(groups),))
        yield conn


def search_documents(conn: Connection, groups: list[str], query: str, k: int = 10) -> list[str]:
    """Step 2.2's filter in the query, given: the documents of the nearest paragraphs a person with `groups` may see."""
    rows = conn.execute(
        "SELECT e.document_id FROM passage_embeddings e "
        "JOIN documents d ON d.id = e.document_id AND d.current_version = e.version "
        "WHERE e.model = %s AND may_see(d.audience, d.allowed, %s) "
        "ORDER BY e.embedding <=> %s, e.document_id, e.anchor LIMIT %s",
        (MODEL, groups, vector_of(query), k),
    ).fetchall()
    return [str(d) for (d,) in rows]


def make_token(key: str, subject: str, groups: Any, minutes: float = 5, **claims: Any) -> str:
    """A sign-in token as the council's identity provider issues one, signed with `key` (HS256). Given, for tests.

    `claims` replaces or adds claims; a claim set to None is left out.
    """
    now = int(time.time())
    payload: dict[str, Any] = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": subject,
        "iat": now,
        "exp": now + int(minutes * 60),
        "groups": groups,
    }
    payload.update(claims)
    return jwt.encode({k: v for k, v in payload.items() if v is not None}, key, algorithm="HS256")


def make_pool(url: str, schema: str, size: int = 1) -> ConnectionPool[Connection]:
    """A pool of `size` connections to `url` whose tables are in `schema`, with reset_connection run on every connection
    that comes back. Given."""

    def configure(conn: Connection) -> None:
        conn.autocommit = True
        conn.execute(sql.SQL("SET search_path TO {}, public").format(sql.Identifier(schema)))
        register_vector(conn)

    return ConnectionPool(
        url,
        min_size=size,
        max_size=size,
        configure=configure,
        reset=reset_connection,
        open=True,
    )


def groups_from_token(token: str, key: str) -> list[str]:
    """The groups in a sign-in token, after checking it; PermissionError(INVALID) for any token that fails a check.

    - Decode with PyJWT's `jwt.decode`, allowing only the algorithm HS256, with `audience=AUDIENCE`,
      `issuer=ISSUER`, and `options` that require the claims exp, iat, sub, aud and iss, and set
      `enforce_minimum_key_length` to True.
    - A key shorter than HS256 allows makes PyJWT raise `jwt.InvalidKeyError`: that is the service's mistake, not the
      person's, so raise RuntimeError(KEY_TOO_SHORT) from None.
    - A token PyJWT refuses (`jwt.InvalidTokenError`): raise PermissionError(INVALID) from None, so that neither the
      token nor PyJWT's message, which can quote it, reaches a log.
    - Its dates, exp and iat, must be numbers (int or float, not bool): PyJWT accepts a date written as text of digits,
      such as "1700000000", and leaves it text, so the next check would fail with TypeError instead of a refusal.
    - A token valid for longer than MAX_TOKEN_SECONDS from its iat to its exp is invalid too.
    - The "groups" claim: missing means no groups, []; otherwise it must be a list of strings that each match
      GROUP_NAME as a whole (`fullmatch`), or the token is invalid. Return the groups sorted, without repeats.
    """
    try:
        claims = jwt.decode(
            token,
            key,
            algorithms=["HS256"],
            audience=AUDIENCE,
            issuer=ISSUER,
            options={"require": ["exp", "iat", "sub", "aud", "iss"], "enforce_minimum_key_length": True},
        )
    except jwt.InvalidKeyError:
        raise RuntimeError(KEY_TOO_SHORT) from None
    except jwt.InvalidTokenError:
        raise PermissionError(INVALID) from None
    if not all(isinstance(claims[c], int | float) and not isinstance(claims[c], bool) for c in ("exp", "iat")):
        raise PermissionError(INVALID)
    if claims["exp"] - claims["iat"] > MAX_TOKEN_SECONDS:
        raise PermissionError(INVALID)
    groups = claims.get("groups", [])
    if not isinstance(groups, list) or not all(isinstance(g, str) and GROUP_NAME.fullmatch(g) for g in groups):
        raise PermissionError(INVALID)
    return sorted(set(groups))


def reset_connection(conn: Connection) -> None:
    """Make a connection clean before the pool gives it to the next request.

    Whatever the last request did, afterwards: the session's user is the one that logged in
    (`RESET SESSION AUTHORIZATION`, which undoes `SET SESSION AUTHORIZATION`), the role is the connection's own
    (`RESET ROLE`), `app.groups` is empty
    for the session (`set_config('app.groups', '', false)`), and no transaction is open (roll back one that is
    before, and commit the reset itself on a connection that is not in autocommit mode). The
    pool calls it every time a connection comes back.
    """
    if conn.info.transaction_status != TransactionStatus.IDLE:
        conn.rollback()
    conn.execute("RESET SESSION AUTHORIZATION")
    conn.execute("RESET ROLE")
    conn.execute("SELECT set_config('app.groups', '', false)")
    if not conn.autocommit:
        conn.commit()


def search_request(pool: ConnectionPool[Connection], token: str | None, key: str, query: str, k: int = 10) -> list[str]:
    """Answer one search request: the documents of the nearest paragraphs the person behind `token` may see.

    - No token (None) is a resident who has not signed in: no groups. Any other token goes through groups_from_token.
    - Take a connection from the pool for this request only (`with pool.connection() as conn:`).
    - Always run the search inside `as_person(conn, groups)`, for a resident too, so that both locks apply: the filter
      in search_documents, and row-level security for the groups this request set. Never rely on what the connection
      held before.
    """
    groups = [] if token is None else groups_from_token(token, key)
    with pool.connection() as conn, as_person(conn, groups):
        return search_documents(conn, groups, query, k)


if __name__ == "__main__":
    key = "acme-local-signing-key-not-a-secret"
    question = "Is the Mill Lane depot being sold"
    with pglite() as url, fresh_schema(url) as conn:
        create_locked_council(conn)
        schema = str(conn.execute("SELECT current_schema()").fetchone()[0])  # type: ignore[index]
        with make_pool(url, schema) as pool:
            officer = make_token(key, "officer-property-1", PROPERTY)
            print("Property officer:", search_request(pool, officer, key, question, 3))
            print("Resident, not signed in:", search_request(pool, None, key, question, 3))
            forged = make_token("someone-elses-signing-key-not-a-secret", "officer-property-1", PROPERTY)
            try:
                search_request(pool, forged, key, question, 3)
            except PermissionError as error:
                print("A forged token:", error)
