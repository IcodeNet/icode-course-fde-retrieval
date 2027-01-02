# The service: sign-in, row-level security, pooled connections

## Concept

Step 8.1 wrote down what the council signs. Nothing yet answers a request. Every part the service needs already exists: Module 2 checked a sign-in token, set a person's groups for one transaction and put row-level security behind the filter, and Module 5 built the search. This step joins them into one web service, and the joins are where the leaks happen. A header read wrongly turns a broken sign-in into a resident's search. A connection taken from the pool without the person's groups runs as the database's own user. A search function that forgets its filter is caught only when row-level security is on for that request.

## Theory

**One route.** The service is a [FastAPI](https://fastapi.tiangolo.com/) app, as in course 1's Module 5, [Production Python for AI engineers](https://github.com/IcodeNet/icode-course-fde-python). It has one route, `GET /search?q=...&k=...`. FastAPI checks the question and the number of results before any code of ours runs: a question of 1 to 200 characters, and 1 to 10 results, 5 when none is asked for. A request outside those limits gets FastAPI's own status 422, "the request is not valid". The limits are there so that one request can never ask for the whole library.

**Who is asking: the Authorization header.** A person who has signed in sends `Authorization: Bearer <token>`. The token is the signed sign-in token of step 2.4, and the word `Bearer` is the scheme that [RFC 6750](https://www.rfc-editor.org/info/rfc6750/), the standard for such tokens, names. HTTP treats scheme names without regard to case, so `bearer` is fine too. `bearer_token` reads the header in three ways:

| The header | What it means |
|---|---|
| none | a resident who has not signed in: no groups |
| `Bearer <token>` | someone who signed in: step 2.4's `groups_from_token` checks the token and gives the groups. Its dates must be numbers: PyJWT accepts a date written as text, such as `"1700000000"`, and leaves it text, so the check refuses it rather than fail with an error |
| anything else, such as `Basic ...`, or an empty header | a sign-in that went wrong: refused |

The last row matters. Reading a wrong header as "no header" would quietly serve an officer whose sign-in broke as a resident. The officer would see less and never learn why, and nobody would see the broken sign-in in the logs. A refusal is status 401, "not signed in", with the header `WWW-Authenticate: Bearer`, which RFC 6750 asks for, so that the person's app knows to sign in again. The reply never repeats the token.

**One request, one connection, both locks.** Each request borrows a connection from the pool of step 2.4 and runs its search inside `as_person`, for a resident too. `as_person` sets the search role and the person's groups for that transaction only, so row-level security (step 2.3) applies to that request's groups, whatever the connection held before. When the request ends, the pool's reset gives the connection back with no groups. That gives two locks: the filter in the search's SQL, and row-level security behind it. The tests check the second lock alone. They give the app a search with a bug that filters for every group, and residents still see public papers only.

**What PGlite cannot show.** PGlite serves every connection from one session, one at a time (step 1.1), so on PGlite the pool has one connection, and the tests check what one request leaves for the next. The test of two people searching at the same moment, each in a transaction of their own, runs on a full PostgreSQL server (`npm run database`) and skips, with the reason, on PGlite.

**What this service leaves out.** It has no rate limit, no audit log of who searched for what, and no health check. The council needs all three before it goes live, and each is a few lines in front of this route. [Course 7, Ship it in the customer's environment](https://github.com/IcodeNet/icode-course-fde-ship) runs the service where the council runs things.

## Check questions

```question
id: wrong-header
prompt: 'A request arrives with the header "Authorization: Basic dXNlcjpwYXNz". What does the service do?'
options:
  - Refuses it with 401, because a header that is there but wrong is a sign-in that went wrong
  - Serves it as a resident, because there is no Bearer token
answer: Refuses it with 401, because a header that is there but wrong is a sign-in that went wrong
explanation: >-
  Serving it as a resident hides the broken sign-in from the person and from the team.
```

```question
id: second-lock
prompt: The search's filter has a bug and filters for every group. What still stops a resident seeing a cabinet paper?
options:
  - Row-level security, because the search runs inside as_person with the resident's groups
  - The 422 check on the question
answer: Row-level security, because the search runs inside as_person with the resident's groups
explanation: >-
  That is why as_person runs for a resident too: without it, the search runs as the database's own user, and row-level
  security does not apply to that user.
```

```question
id: pool-reset
prompt: A cabinet member's request finishes, and the same pooled connection serves a resident next. Why does the resident see nothing private?
options:
  - Because the groups are set for one transaction only, and the pool resets the connection when it comes back
  - Because the resident's token has no groups claim
answer: Because the groups are set for one transaction only, and the pool resets the connection when it comes back
explanation: >-
  The resident has no token at all. What protects them is that nothing of the last request outlives its transaction.
```

## Hands-on

`main.py` holds step 2.4's `make_token`, `groups_from_token`, `reset_connection` and `make_pool`, and the shape of a result. `library.py` holds the council's tables, `as_person` and `search`. Write three functions, and read `test_main.py` first:

- `bearer_token(header)` reads the Authorization header.
- `search_as(pool, groups, query, k, run)` runs one search as one person on a pooled connection.
- `create_app(pool, key, run)` builds the service with its one route.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/82   # this step's folder: 82 is step 8.2
python main.py
```

It asks the service the same question as a resident, an officer and a cabinet member, then with a forged token.

## Recap and next

One route, a sign-in read strictly, a pooled connection per request, and both locks on every search, for residents too. **Next:** step 8.3 fills the index from the council's two stores and keeps it fresh.
