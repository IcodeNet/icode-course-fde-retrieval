# A database on your laptop

## Concept

Module 0 audited the demo search with a JSON file and Python, and found what a store of documents must keep: who may see each document, which version is in force, and the exact words of every paragraph. A JSON file cannot keep that for a council. It has no versions that change safely, no rule that refuses a bad row, no way for many people to read it while it changes, and no fast search. This module puts the council's documents into PostgreSQL, the database most production teams already run, with pgvector, the extension that stores and searches vectors in it.

The first question is practical: where does the database come from on your laptop, in a codespace, and in CI, with nothing to install and no account? And the second follows at once: when the tests pass on that database, what have they proved, and what have they not?

## Theory

**PostgreSQL and pgvector.** [PostgreSQL](https://www.postgresql.org/docs/current/) is an open-source relational database: tables, rows, SQL, transactions and constraints. Customers run it on their own servers and on every cloud. [pgvector](https://github.com/pgvector/pgvector) is an extension, an add-on the database loads with `CREATE EXTENSION vector`. It adds a `vector` column type, distance operators and two kinds of index for finding the nearest vectors. With it, the text of a paragraph, who may see it and its vector sit in one database, behind one set of rules, which is why this course uses it.

**PGlite: PostgreSQL inside Node.js.** [PGlite](https://github.com/electric-sql/pglite) is PostgreSQL compiled to WebAssembly, a form of program that runs inside Node.js or a browser, and it can load pgvector. `npm run setup` installs it in `course/node_modules`, so there is nothing else to install. Each test run starts its own database in memory with the course's `icode/pglite-server.mjs`, served on a free port of this computer only. It speaks PostgreSQL's own network protocol, so [psycopg](https://www.psycopg.org/psycopg3/docs/), the Python driver this course uses, connects to it as to any PostgreSQL server. `database.py` and `conftest.py`, given in every database step, do this for you: each test gets a connection, in a new, empty schema of its own.

**What PGlite is not.** The same SQL runs on PGlite and on a full server, and that is what the tests rely on. Four things differ, and a forward deployed engineer says so plainly:

- **One session.** PGlite serves every connection from one database session, one at a time. A setting made on one connection is seen on the others, and nothing runs at the same time. A pool of connections, two transactions waiting on each other's locks, or a queue that hands out work with `SKIP LOCKED` cannot be shown on it. The tests that need separate sessions run on a full server, and skip on PGlite with the reason.
- **No real performance.** PGlite runs as 32-bit WebAssembly. Its timings say nothing about how fast the customer's server is.
- **No operations.** Backups, replicas, upgrades, connection limits and monitoring belong to a full server.
- **Not every protocol feature.** In this course's tests, `COPY ... FROM STDIN` through PGlite's socket server drops the connection, so step 1.3 loads with `executemany`.

**A full server, when you want one.** `npm run database` starts PostgreSQL 17 with pgvector (the `pgvector/pgvector:0.8.1-pg17` image) in [Docker](https://docs.docker.com/get-started/get-docker/), on 127.0.0.1 only, with no password. It checks that Docker runs, and if Docker is missing it prints how to install it and installs nothing; it never deletes anything. It prints the line that sets `COURSE_DATABASE_URL`: with it set, the tests that need separate sessions run on that server. A GitHub codespace starts the same server beside the workshop and sets the variable for you. Nothing in this module needs it; one test below shows what it adds.

**A connection string is a secret.** psycopg takes a connection string in two forms: a URL, `postgresql://search:<password>@db.acme.example:5432/council`, or key and value pairs, `host=db.acme.example user=search password=<password> dbname=council`. Either can hold a password. Logs, error messages and support tickets are read by people who must not get it, so a program logs only who it connects as and where, never the password, and never repeats a string it cannot read, because the string may hold one. psycopg's [`conninfo_to_dict`](https://www.psycopg.org/psycopg3/docs/api/conninfo.html) reads both forms.

**Asking a server about itself.** Before a customer's team points the search at their database, the engineer checks it: `SHOW server_version_num` gives the version as a number (170006 is 17.6), `SELECT version()` names the build, and two catalogue views say whether pgvector is available on the server (`pg_available_extensions`) and installed in this database (`pg_extension`). The course needs PostgreSQL 16 or later and pgvector 0.8.0 or later, because 0.8.0 adds iterative index scans, which step 1.5 shows filtered searches need. Versions are compared as numbers: as text, "0.10.0" comes before "0.8.0".

## Check questions

```question
id: pglite-one-session
prompt: The course's tests pass on PGlite. Which of these have they shown?
options:
  - That the SQL is right, on a real PostgreSQL engine
  - That the search is fast enough for the council
  - That two officers searching at the same time never see each other's settings
answer: That the SQL is right, on a real PostgreSQL engine
explanation: >-
  PGlite is PostgreSQL itself, compiled to WebAssembly, so the SQL, constraints and pgvector behave as on a full
  server. It runs as 32-bit WebAssembly, so its timings mean nothing for production, and it serves every connection
  from one session, so it cannot show what separate sessions do. Those are tested on a full server.
```

```question
id: dsn-in-logs
prompt: A connection fails, and the code logs the connection string so that someone can see what went wrong. What should the log line hold?
options:
  - The whole string, so the problem can be reproduced
  - Who it connects as and where (user, host, port, database), and never the password
  - Nothing, because connection details are always secret
answer: Who it connects as and where (user, host, port, database), and never the password
explanation: >-
  User, host, port and database are what someone needs to see what went wrong. The password is not, and a log is read
  by more people, and kept longer, than the secret store it came from.
```

```question
id: version-as-numbers
prompt: A server reports pgvector 0.10.0. The course needs 0.8.0 or later. Compared as text, "0.10.0" < "0.8.0" is true. Is the server ready?
options:
  - No, because the text comparison says it is older
  - Yes, because as numbers 10 is more than 8, so 0.10.0 is newer
answer: Yes, because as numbers 10 is more than 8, so 0.10.0 is newer
explanation: >-
  Text compares one character at a time, and "1" comes before "8". A version is a list of numbers, compared part by
  part. Course 1 makes the same point with Python packages.
```

```question
id: why-skip
prompt: In your own words, why does a test of two separate sessions skip on PGlite instead of passing or failing?
answer: >-
  PGlite gives every connection the same session, so the test cannot set up what it needs to check. A pass would prove
  nothing and a failure would be PGlite's limit, not a bug. A skip with the reason says what was not tested and how to
  test it: on a full server, with COURSE_DATABASE_URL set.
explanation: >-
  A skipped test is honest about what the run did not cover. Every skip in this course names its reason, and CI shows
  the skips beside the passes.
```

## Hands-on

`main.py` holds `Report`, the facts a server gives about itself. `database.py` starts PGlite and gives each test a fresh schema; `SEPARATE_SESSIONS` in it is the reason a test of separate sessions skips. Write four functions, and read `test_main.py` first:

- `safe_dsn(url)` (DSN, data source name, is the usual name for a connection string) returns `"<user>@<host>:<port>/<dbname>"`, with `-` for a part that is not given, for either form of connection string. It never contains the password. A string psycopg cannot read raises `ValueError("the connection string cannot be read")` without repeating it (`raise ... from None` keeps the original error, which can quote it, out of the traceback).
- `server_report(conn)` asks the server the four questions above and returns a `Report`. It only reads.
- `readiness(report)` returns one line per problem, in the order its docstring gives, and an empty list when the server is ready. Compare pgvector's version as numbers.
- `skip_reason(report)` returns `SEPARATE_SESSIONS` on PGlite and `None` on a full server.

Press **Run tests**. Red at the start is normal; one test passes on the starter, because it only shows that PGlite's connections share one session. One test skips: it needs a full server.

**Optional: the full server.** If you have Docker, run `npm run database` in the `course` folder, set `COURSE_DATABASE_URL` as it says in the terminal that runs `npm start`, restart `npm start`, and run the tests again: the skipped test runs. In a codespace, it runs already.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/10   # this step's folder: 10 is step 1.1
python main.py
```

It starts PGlite, prints its address without a password, its version and pgvector's, says it is ready, and says that tests of separate sessions skip here. With `COURSE_DATABASE_URL` set, it reports on that server too.

## Recap and next

You have a real PostgreSQL with pgvector on your laptop, at no cost, you know what its tests prove and what they do not, and the code never logs a password. **Next:** step 1.2, the tables that keep every version and paragraph a citation needs.
