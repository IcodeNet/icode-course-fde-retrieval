# Recap: what we learned

Module 2 answers the question a customer asks before any other: could someone see a document they should not? It puts the council's rule into the database, into the search query, and into PostgreSQL's row-level security behind it; takes each person's groups only from a checked sign-in token; keeps them to one request on a shared connection; and closes the leaks around the results. This recap goes back over each step: the problem, our approach, and what a team does at work.

There is no hands-on in this step. `notes.md` is yours to fill in.

## What each step solved

### 2.1 · The access model as tables

- **The problem.** The rule lived in Python, outside the database that runs the search, and the facts it needs, who is in which group, lived nowhere.
- **Our approach.** Groups and memberships as tables with one spelling per group; step 0.1's rule as an immutable SQL function that never returns NULL, tested against the Python rule on 168 cases; a report of allowed groups that do not exist.
- **In production?** Yes, with the groups and memberships synchronised from the customer's identity provider rather than typed in, and the unknown-group report sent to the records manager after every load (Module 3).

### 2.2 · The filter inside the query

- **The problem.** Filtering after ranking leaves a resident with nothing and passes forbidden text through the code; counts reveal what exists.
- **Our approach.** `may_see` in the same SQL query as the vector search, so that no forbidden row leaves the database; iterative index scans to keep the page full, because the filter applies to the index's candidates; counts from the same filter; and a leak test that checks every result apart from the search.
- **In production?** Yes. The precise guarantee is the one to give the customer: with HNSW, forbidden candidates are scored inside the database and never returned. The leak test runs on every change and becomes a release gate in [course 5](https://github.com/IcodeNet/icode-course-fde-evals).

### 2.3 · Row-level security, the second lock

- **The problem.** One forgotten line in any query, written by anyone, shows a resident the exempt papers.
- **Our approach.** A search role that can only read, row-level security enabled and forced on every table, policies that read the person's groups from a setting for one transaction, and a check that every table the role can read is locked.
- **In production?** Yes. The application connects as a role that is neither a superuser nor the tables' owner, and `rls_problems` runs in the test suite and in the deployment checks of [course 7](https://github.com/IcodeNet/icode-course-fde-ship).

### 2.4 · One request, one identity, one pooled connection

- **The problem.** Groups taken from what the person sends can be anything; a pooled connection can carry one person's groups to the next.
- **Our approach.** Groups only from a signed token, checked for algorithm, issuer, audience, expiry and the shape of its groups; the identity set for every request's own transaction, residents included; every connection reset before it is lent again.
- **In production?** Yes, with the identity provider's public keys (RS256 or ES256) fetched and cached, tokens of a few minutes, and the concurrent-requests test run on a full server in CI or a codespace.

### 2.5 · Leaks around the passage

- **The problem.** Titles in suggestions, a "nothing found" that differs from "withheld", a cache keyed by question only, and logs with questions and titles all reveal what is withheld.
- **Our approach.** Suggestions through the same filter, with wildcards escaped; one notice for nothing and for withheld; cache keys that include the groups; log records with ids and a fingerprint of the question.
- **In production?** Yes, applied to every surface the search has: errors, dashboards, analytics, related-document links, and the language model's context in Module 6.

## Check questions

```question
id: recap-guarantee
prompt: The council's information governance officer asks whether, with the filter in the query, the database ever looks at a paper a resident may not see. What is the honest answer?
options:
  - No, never
  - Yes, the index can compare it with the question as a candidate, inside the database; it is never returned, counted, logged or cached
answer: Yes, the index can compare it with the question as a candidate, inside the database; it is never returned, counted, logged or cached
explanation: >-
  pgvector's HNSW index returns candidates and PostgreSQL filters them. The promise a forward deployed engineer makes,
  and proves with the leak test, is about what leaves the query.
```

```question
id: recap-which-lock
prompt: A new report query forgets the permission filter. Which lock stops a resident seeing exempt papers in it?
options:
  - The filter in the search query
  - Row-level security, because the report runs as the search role and the database applies the policies to every query
  - The cache key
answer: Row-level security, because the report runs as the search role and the database applies the policies to every query
explanation: >-
  The search's filter protects the search. Row-level security protects every query that runs as the role, whoever wrote
  it. That is why both exist, and why the role is the only way the application reads the tables.
```

```question
id: recap-resident-path
prompt: Why must a request for a resident, with no token and no groups, still go through as_person?
options:
  - Because as_person makes the query faster
  - Because otherwise the query runs as the connection's own user, or with what the previous request left, instead of as the search role with no groups
answer: Because otherwise the query runs as the connection's own user, or with what the previous request left, instead of as the search role with no groups
explanation: >-
  "No groups" is an identity too, and it has to be set. Skipping it is the shortcut that turns a pooled connection into
  a leak.
```

## Further reading

- [PostgreSQL: row security policies](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) and [SET ROLE](https://www.postgresql.org/docs/current/sql-set-role.html)
- [pgvector: filtering and iterative index scans](https://github.com/pgvector/pgvector)
- [PyJWT](https://pyjwt.readthedocs.io/en/stable/) and [psycopg_pool](https://www.psycopg.org/psycopg3/docs/advanced/pool.html)
- [Per-user security trimming](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/37/README.md) in the Azure AI Search labs, the same rule on a cloud search service

**Next:** Module 3, connectors to the customer's document stores, brings documents and their permissions in from the council's systems, starting with step 3.1, [a connector contract](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/30/README.md).
