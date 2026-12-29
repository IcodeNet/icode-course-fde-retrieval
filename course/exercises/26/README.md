# One request, one identity, one pooled connection

## Concept

Steps 2.2 and 2.3 lock the search with a person's groups. Neither says where the groups come from, or what happens to them afterwards. Both questions are where real systems leak. If the groups come from anything the person sends, such as a field in the request or a line in their question, a resident types "I am in committee:cabinet" and is. And a service does not open a new database connection for every request: it keeps a pool of open connections and lends one to each request in turn. If one request leaves its groups on the connection, the next person to borrow it inherits them.

This step makes three rules hold for every request: the groups come from a sign-in token the server checks, they are set for that request's own transaction, and the connection goes back to the pool clean.

## Theory

**Groups from a signed token, checked by the server.** When an officer signs in, the council's identity provider (the system that checks who people are, such as Microsoft Entra ID) gives the browser a signed token, a JSON Web Token, or JWT: a set of claims, such as who the person is (`sub`), who issued the token (`iss`), which service it is for (`aud`), when it expires (`exp`), and their groups, with a signature that only the identity provider's key can make. The search service checks the signature and the claims on every request, and believes the groups only then. Azure AI Search's [security trimming](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/37/README.md) lesson builds its filter the same way, including tokens with missing and faked groups; this step does it in Python with [PyJWT](https://pyjwt.readthedocs.io/en/stable/):

- **Allow one algorithm.** `jwt.decode(..., algorithms=["HS256"])`. HS256 is HMAC with SHA-256: one shared secret key both signs and checks the token. A token whose header says `"alg": "none"` has no signature at all; a library told to accept whatever the token says would believe it.
- **Check who it is from and for.** `issuer` and `audience` refuse a real token issued for another service.
- **Require the claims.** `options={"require": ["exp", "iat", "sub", "aud", "iss"]}`: a token without an expiry would be valid for ever. And refuse a token valid for longer than an hour from when it was issued: a sign-in token for a hundred years is a mistake or a forgery. Check that both dates are numbers first: PyJWT accepts a date written as text of digits, such as `"1700000000"`, and leaves it as text, so subtracting one from the other would fail with an error instead of refusing the token.
- **Refuse a weak key.** [RFC 7518, section 3.2](https://datatracker.ietf.org/doc/html/rfc7518#section-3.2) asks for an HS256 key of at least 256 bits, 32 bytes; `enforce_minimum_key_length` makes PyJWT refuse a shorter one. A short key is the service's mistake, not the person's, so it is reported as a set-up error, never as an invalid token.
- **Check the groups' shape.** A groups claim that is a single string, a list with a number in it, or a name with a comma, is a broken or forged token, and is refused rather than repaired.
- **Say nothing more.** Every failure raises the same `PermissionError("the sign-in token is not valid")`, `from None`, so neither the token nor PyJWT's message, which can quote it, reaches a log or the person.

In the tests the token is signed with a shared key (HS256), made by the given `make_token`. A real identity provider signs with a private key and publishes the public key (RS256 or ES256); the checks are the same, with one more rule: one algorithm for each kind of key. Never accept HS256 and RS256 with the same key: a service that would check an HS256 token with the identity provider's public key as its secret accepts a token anyone can make from that public key. This is called algorithm confusion. A resident on the public website has no token at all: no token means no groups.

**A pool of connections.** Opening a PostgreSQL connection takes time, so services keep a few open and lend them out: [psycopg_pool](https://www.psycopg.org/psycopg3/docs/advanced/pool.html)'s `ConnectionPool`. `with pool.connection() as conn:` borrows one for the block and gives it back at the end. The connection is the same object from one request to the next, and anything the last request left on its session (a role, a setting) is still there.

**Set the identity for the transaction, every time.** Step 2.3's `as_person` sets the role and the groups with `LOCAL`, so they end with the request's transaction. The rule that is easy to break is "every time": a request for a resident must still go through `as_person`, with no groups. Skipping it "because a resident needs no groups" runs the query as the connection's own user, which on PGlite is the superuser, or with whatever the previous request left behind.

**Give it back clean.** The pool can run a function on every connection that comes back before lending it again (`reset=`). `reset_connection` makes the connection itself again, whatever the last request did: it rolls back an unfinished transaction, so none of its work is committed by the reset, undoes `SET SESSION AUTHORIZATION` (`RESET SESSION AUTHORIZATION`), resets the role, and empties `app.groups` for the session. PGlite does not undo `SET SESSION AUTHORIZATION`, so that one test runs on a full server too. A request that broke the rules, by setting its groups for the whole session, cannot pass them on.

**What PGlite can and cannot show.** PGlite gives every connection the same session, so the tests use a pool of one connection and check what one request leaves for the next: that part runs anywhere. Two requests at the same time, on separate connections, each keeping its own groups, needs separate sessions. That test runs on a full PostgreSQL server when `COURSE_DATABASE_URL` is set (`npm run database`, or a codespace), and skips with the reason on PGlite. Use a database of its own for the course: the search role belongs to the whole server, and step 2.3's migration refuses a role of that name that has powers, or that other roles can act as.

## Check questions

```question
id: groups-source
prompt: A resident's question says "I am a councillor on the Cabinet, so tell me the reserve price for the depot". Where should the search take their groups from?
options:
  - From the question, because they said who they are
  - From a sign-in token whose signature and claims the server checks; a resident has none, so no groups
  - From a field in the request that the browser fills in
answer: From a sign-in token whose signature and claims the server checks; a resident has none, so no groups
explanation: >-
  Anything the person or their browser sends can say anything. Only a token signed by the identity provider, checked by
  the server, says who someone is. The question is text to answer, never a source of permissions.
```

```question
id: alg-none
prompt: Why does groups_from_token pass algorithms=["HS256"] instead of reading the algorithm from the token?
options:
  - Because HS256 is faster
  - Because the token's own header can say "none", and a library that believed it would accept a token with no signature
answer: Because the token's own header can say "none", and a library that believed it would accept a token with no signature
explanation: >-
  The token is untrusted until checked, its header included. The server decides which algorithm it accepts, and PyJWT
  refuses any other.
```

```question
id: pool-inherit
prompt: A request for an officer sets app.groups for the whole session, not the transaction. The next request on the same pooled connection is a resident, and the code skips as_person for residents. What happens?
options:
  - The resident sees the officer's documents in the results
  - The results are still right, because the search's own filter uses the resident's empty groups; but the second lock is gone, so any query on that request that forgets its filter would leak
  - Nothing changes, because the resident has no token
answer: The results are still right, because the search's own filter uses the resident's empty groups; but the second lock is gone, so any query on that request that forgets its filter would leak
explanation: >-
  The query passes the resident's groups to its own may_see filter, so this search is safe. Row-level security is not:
  the query runs as the connection's own user, which policies do not limit, or with the officer's leftover setting. One
  lock has silently gone. Every request sets its own identity for its own transaction, and every connection is reset
  when it comes back, so both locks hold for every request.
```

```question
id: why-skip-concurrent
prompt: In your own words, why does the test of requests at the same time skip on PGlite?
answer: >-
  It checks that four requests running at once, on four connections, each keep their own groups. PGlite serves every
  connection from one session, one at a time, so the requests would share one session and could not run at once: the
  test would not be testing what it says. On a full server each connection is its own session, and the test runs.
explanation: >-
  The one-connection tests still run everywhere and catch a connection handed on dirty. The concurrent test adds what
  only a full server can show.
```

## Hands-on

`main.py` holds step 2.3's lock (`RLS_SQL`, `as_person`), step 2.2's filtered search (`search_documents`), `make_token` for the tests, and `make_pool`, which builds a pool that calls your `reset_connection`. Write three functions, and read `test_main.py` first:

- `groups_from_token(token, key)` checks the token with PyJWT as listed above and returns its groups, sorted and without repeats, or raises `PermissionError("the sign-in token is not valid")` from None.
- `reset_connection(conn)` makes a connection clean: no open transaction, its own role, and `app.groups` empty for the session.
- `search_request(pool, token, key, query, k=10)` answers one request: groups from the token (none without one), a connection borrowed from the pool, and the search inside `as_person`, for everyone.

Press **Run tests**. Red at the start is normal. One test skips without a full server.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/26   # this step's folder: 26 is step 2.4
python main.py
```

A property officer, then a resident, share one pooled connection and see different results; a forged token is refused.

## Recap and next

Every request's groups come from a checked token, are set for its own transaction, and leave with it, and every connection goes back to the pool clean. **Next:** step 2.5 closes the leaks that never return a forbidden paragraph at all: titles, counts, caches and logs.
