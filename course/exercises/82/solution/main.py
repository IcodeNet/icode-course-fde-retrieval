"""Step 8.2: the service. One FastAPI app where residents, officers and councillors search the council's library:
the person's groups from a checked sign-in token, a connection borrowed from a pool for each request, and both locks,
the filter in the query and row-level security, on every search.

Run it with `python main.py`: it starts the service on PGlite and asks it the same question as three people.
"""

import time
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from typing import Annotated, Any

import jwt
from answers import Passage
from database import Connection, fresh_schema, pglite
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.testclient import TestClient
from library import GROUP_NAME, as_person, load_library, search
from pgvector.psycopg import register_vector
from psycopg import sql
from psycopg.pq import TransactionStatus
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict

# Who signs the tokens and who they are for: the council's identity provider, and this search service.
ISSUER = "https://login.acme-council.example"
AUDIENCE = "acme-council-search"
INVALID = "the sign-in token is not valid"
KEY_TOO_SHORT = "the signing key is shorter than 32 bytes, the least HS256 allows: fix the service's set-up"
MAX_TOKEN_SECONDS = 60 * 60
# The most results one request may ask for, and the longest question, so that one request cannot ask for everything.
MAX_K = 10
MAX_QUESTION = 200
Search = Callable[[Connection, Sequence[str], str, int], list[Passage]]


class Result(BaseModel):
    """One paragraph in the service's answer: which it is, from which version, and its words."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    document: str
    anchor: str
    title: str
    version: int
    published_on: date
    text: str


class Results(BaseModel):
    """What GET /search returns."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    results: list[Result]


def make_token(key: str, subject: str, groups: Any, minutes: float = 5, **claims: Any) -> str:
    """Step 2.4's test token, given: signed with `key` (HS256) as the council's identity provider signs one."""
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


def groups_from_token(token: str, key: str) -> list[str]:
    """Step 2.4's groups_from_token, given: the groups in a checked token, sorted, without repeats; PermissionError
    (INVALID) for any token that fails a check, without the token or PyJWT's message, which can quote it. Its dates,
    exp and iat, must be numbers: a date written as text is refused."""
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
    # PyJWT accepts a date written as a string of digits, such as "1700000000", and leaves it a string.
    if not all(isinstance(claims[c], int | float) and not isinstance(claims[c], bool) for c in ("exp", "iat")):
        raise PermissionError(INVALID)
    if claims["exp"] - claims["iat"] > MAX_TOKEN_SECONDS:
        raise PermissionError(INVALID)
    groups = claims.get("groups", [])
    if not isinstance(groups, list) or not all(isinstance(g, str) and GROUP_NAME.fullmatch(g) for g in groups):
        raise PermissionError(INVALID)
    return sorted(set(groups))


def reset_connection(conn: Connection) -> None:
    """Step 2.4's reset_connection, given: a connection goes back to the pool with no open transaction, its own role
    and no groups."""
    if conn.info.transaction_status != TransactionStatus.IDLE:
        conn.rollback()
    conn.execute("RESET SESSION AUTHORIZATION")
    conn.execute("RESET ROLE")
    conn.execute("SELECT set_config('app.groups', '', false)")
    if not conn.autocommit:
        conn.commit()


def make_pool(url: str, schema: str, size: int = 1) -> ConnectionPool[Connection]:
    """Step 2.4's pool, given: `size` connections to `url` whose tables are in `schema`, each reset when it comes
    back."""

    def configure(conn: Connection) -> None:
        conn.autocommit = True
        conn.execute(sql.SQL("SET search_path TO {}, public").format(sql.Identifier(schema)))
        register_vector(conn)

    return ConnectionPool(url, min_size=size, max_size=size, configure=configure, reset=reset_connection, open=True)


def bearer_token(header: str | None) -> str | None:
    """The token in an Authorization header, or None for a request that has none (a resident who has not signed in).

    - None, no header at all: None.
    - "Bearer <token>": the token. The word Bearer may be in any case (RFC 6750 names the scheme; HTTP's schemes are
      case-blind), then exactly one space, then a token with no spaces.
    - Anything else, such as "Basic ...", "Bearer" alone or an empty header: PermissionError(INVALID). A header that is
      there but wrong, empty included, is never read as no header: that would turn a broken sign-in into a resident's
      search without a word.
    """
    if header is None:
        return None
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token or " " in token:
        raise PermissionError(INVALID)
    return token


def search_as(
    pool: ConnectionPool[Connection], groups: Sequence[str], query: str, k: int, run: Search = search
) -> list[Passage]:
    """One search for one person: a connection from `pool` for this request only (`with pool.connection()`), and
    `run(conn, groups, query, k)` inside `as_person(conn, groups)`, for a resident too, so that row-level security
    stands behind the filter in `run` whatever the connection held before."""
    with pool.connection() as conn, as_person(conn, groups):
        return run(conn, groups, query, k)


def create_app(pool: ConnectionPool[Connection], key: str, run: Search = search) -> FastAPI:
    """The service. It has one route, GET /search, with:

    - `q`, the question: 1 to MAX_QUESTION characters; `k`, how many results: 1 to MAX_K, 5 when not given. Out of
      range is FastAPI's own 422 (`Query(min_length=..., max_length=...)` and `Query(ge=..., le=...)`);
    - an optional `Authorization` header (`Header()`), read by bearer_token, then groups_from_token;
    - any PermissionError from either: HTTPException 401 with detail INVALID and the header
      `WWW-Authenticate: Bearer`, which RFC 6750 asks for; never the token itself;
    - otherwise `search_as(pool, groups, q, k, run)`, returned as Results.
    """
    app = FastAPI(title="acme-council policy and committee paper search")

    @app.get("/search")
    def search_route(
        q: Annotated[str, Query(min_length=1, max_length=MAX_QUESTION)],
        k: Annotated[int, Query(ge=1, le=MAX_K)] = 5,
        authorization: Annotated[str | None, Header()] = None,
    ) -> Results:
        try:
            token = bearer_token(authorization)
            groups = [] if token is None else groups_from_token(token, key)
        except PermissionError:
            raise HTTPException(status_code=401, detail=INVALID, headers={"WWW-Authenticate": "Bearer"}) from None
        found = search_as(pool, groups, q, k, run)
        return Results(
            results=[
                Result(
                    document=p.document,
                    anchor=p.anchor,
                    title=p.title,
                    version=p.version,
                    published_on=p.published_on,
                    text=p.text,
                )
                for p in found
            ]
        )

    return app


if __name__ == "__main__":
    key = "acme-local-signing-key-not-a-secret"
    question = "is the Mill Lane depot being sold"
    with pglite() as url, fresh_schema(url) as conn:
        load_library(conn, datetime.now(UTC))
        schema = str(conn.execute("SELECT current_schema()").fetchone()[0])  # type: ignore[index]
        with make_pool(url, schema) as pool:
            client = TestClient(create_app(pool, key))
            for who, groups in (("Resident", None), ("Officer", ["officers"]), ("Councillor", ["committee:cabinet"])):
                headers = {} if groups is None else {"Authorization": f"Bearer {make_token(key, who.lower(), groups)}"}
                found = client.get("/search", params={"q": question, "k": 3}, headers=headers).json()["results"]
                print(f"{who}:", [f"{r['document']}#{r['anchor']}" for r in found])
            print(
                "A forged token:", client.get("/search", params={"q": question}, headers={"Authorization": "Bearer x"})
            )
