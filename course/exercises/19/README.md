# Recap: what we learned

Module 1 moves the council's documents out of a JSON file and into PostgreSQL with pgvector: a database you can run on a laptop at no cost, a schema built for citations, loads that are whole or nothing, vectors beside the paragraphs they came from, and an index whose losses you can measure. This recap goes back over each step: the problem, our approach, and what a team does at work.

There is no hands-on in this step. `notes.md` is yours to fill in.

## What each step solved

### 1.1 · A database on your laptop

- **The problem.** The course needs a real PostgreSQL with pgvector on every laptop, in every codespace and in CI, with nothing to install, and its tests must not claim more than they show.
- **Our approach.** PGlite, PostgreSQL compiled to WebAssembly, started by each test run; a report of the server's version and pgvector's, compared as numbers; connection strings logged without their passwords; and a skip, with the reason, for the tests that need separate sessions, which PGlite cannot give.
- **In production?** The customer runs a full PostgreSQL server, and the readiness check runs against it on the first day of the engagement. PGlite stays the test database. The skipped tests run where a full server is available: `npm run database`, a codespace, or a CI job with a database service.

### 1.2 · A schema for passages you can cite

- **The problem.** A citation must name one paragraph of one version, and still find the same words after the document changes; the schema must reach every database by the same steps.
- **Our approach.** Documents, versions and passages, with a primary key of (document, version, anchor), one spelling per anchor, no blank paragraphs and cascading deletes; numbered migrations, each in its own transaction, recorded in a ledger with a checksum, never edited after they run.
- **In production?** Yes, usually through a tool such as Alembic, which keeps the same rules. Migrations run before the new code starts, and a migration that would lock a big table for long is split into steps.

### 1.3 · Loading in transactions

- **The problem.** A load that stops half way leaves half a version for the search to answer from; a retry must be safe; a published version must never change in place; deliveries arrive out of order.
- **Our approach.** One transaction per version; an upsert for the document; "unchanged" for an identical version and a conflict for a different one; a current version that only moves forward; a batch that reports failures by class name and goes on.
- **In production?** Yes. Big first loads use `COPY` on the full server, and every load writes an outcome per version that operations can read. Module 3's connectors deliver the versions; Module 4 adds withdrawals and permission changes.

### 1.4 · Vectors in pgvector

- **The problem.** Vectors in a separate store drift from the paragraphs, versions and rules they belong to, and vectors from two models get compared by mistake.
- **Our approach.** A `vector(384)` column beside each paragraph, with the model's name in the key; every vector checked before a transaction stores them all; a nearest search by cosine distance over current versions only, with a fixed order for ties; a list of paragraphs that still need a vector.
- **In production?** Yes. Embedding runs as a job, in batches, for what `missing_embeddings` lists; the model's version is pinned and recorded; a second model gets its own vectors beside the first before the search switches (step 4.4).

### 1.5 · Exact or approximate

- **The problem.** Comparing with every vector is too slow at scale, an index misses some results, and a filter can leave an index search with too few.
- **Our approach.** An HNSW index for cosine distance; recall@k against an exact search as `ef_search` changes; settings for one transaction only, passed as parameters; iterative index scans for filtered searches, sorted again in an outer query.
- **In production?** Yes, with the settings chosen on the customer's own data and timed on their server, not on PGlite. Module 2 uses the filtered search for permissions, and step 7.3 tunes `ef_search` against a recall target agreed with the customer.

## Check questions

```question
id: recap-two-databases
prompt: A test that needs two separate sessions skips in CI. Is that a gap the team should accept?
options:
  - Yes, because PGlite runs the same SQL, so the test adds nothing
  - Only if the test runs somewhere else that the team checks, such as a CI job with a full PostgreSQL service or a codespace
answer: Only if the test runs somewhere else that the team checks, such as a CI job with a full PostgreSQL service or a codespace
explanation: >-
  The skip is honest about what the run did not test. Something still has to test it before release: a job with a real
  server, or a person running it in a codespace with the result recorded.
```

```question
id: recap-where-versions
prompt: Why does the search keep superseded versions in the database instead of deleting them when a new version loads?
options:
  - Because deleting rows in PostgreSQL is slow
  - So that a citation made last month to version 2 can still be checked, while the search answers only from the current version
answer: So that a citation made last month to version 2 can still be checked, while the search answers only from the current version
explanation: >-
  Answers and the evidence behind them outlive a version. The search filters on current_version; the old rows stay for
  checking. Module 4 decides what a withdrawal removes.
```

```question
id: recap-filter-index
prompt: Module 2 filters every search by what the person may see. Which Module 1 setting makes sure a resident still gets enough results?
options:
  - A higher ef_construction
  - hnsw.iterative_scan, so the index fetches more candidates when the filter removes most of them
  - An exact scan for every search
answer: hnsw.iterative_scan, so the index fetches more candidates when the filter removes most of them
explanation: >-
  Without it, a filter that keeps a small share of rows leaves the results short. An exact scan also works, and is too
  slow at scale; ef_construction changes the build, not how many candidates a filtered search can get.
```

## Further reading

- [PGlite](https://github.com/electric-sql/pglite), PostgreSQL compiled to WebAssembly, and its socket server
- [pgvector](https://github.com/pgvector/pgvector): the `vector` type, the distance operators, HNSW, and iterative index scans
- [pgvector-python](https://github.com/pgvector/pgvector-python), the psycopg adapter the course registers
- [PostgreSQL: constraints](https://www.postgresql.org/docs/current/ddl-constraints.html) and [INSERT ... ON CONFLICT](https://www.postgresql.org/docs/current/sql-insert.html#SQL-ON-CONFLICT)
- [psycopg 3: transactions](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)

**Next:** Module 2, who may see what, puts the council's access rule into every search query, and adds PostgreSQL's row-level security behind it as a second lock.
