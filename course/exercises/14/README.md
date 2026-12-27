# Loading in transactions

## Concept

Step 1.2 built tables that refuse a bad row. It did not say how the council's documents get into them. They arrive in batches from the council's systems, a version at a time: a new housing policy, a corrected fees table, a Cabinet paper. Each version is several rows: the document, the version, and every paragraph. If the load stops half way, because one paragraph breaks a rule or the connection drops, the search can find a version with half its paragraphs, and answer from what is there. A resident asks about the housing register and gets the paragraph that says who can apply, without the one that says for how long.

This step loads each version whole or not at all, makes loading the same delivery twice harmless, and keeps the current version from moving back.

## Theory

**One version, one transaction.** Everything that makes one version visible goes inside one `with conn.transaction():` block: the document row, the version row, every paragraph, and the move of `current_version`. If anything inside raises, psycopg rolls the whole block back, and the error comes out of the block for the caller to handle. Other sessions never see the rows of an unfinished transaction, so a reader on a full server sees the version complete or not at all. On PGlite there is one session, and the test checks the result instead: after a failed load, no row of that version is left.

**Upsert: insert, or update what may change.** A document's title, audience and allowed groups can change between versions; its id cannot. PostgreSQL's [`INSERT ... ON CONFLICT (id) DO UPDATE`](https://www.postgresql.org/docs/current/sql-insert.html#SQL-ON-CONFLICT) inserts the row, or updates those columns if the id is there already, in one statement. `excluded` names the row that was about to be inserted. The update has a `WHERE` clause of its own: it runs only when this version is not older than the document's current version. Without it, a late or retried old version would quietly hand the document back to the audience it had before, a permission leak reported as "unchanged". An old version never changes who may see the document.

**A published version never changes.** Connectors deliver the same version again: after a retry, after a restart, or because the source sends everything every night. Loading it again must change nothing, and say so ("unchanged"), so that a retry is always safe. That property has a name, idempotent: doing it twice has the same effect as doing it once. But a version that comes back with other words, or another publication date, is not a retry. It means the source changed a published version in place, and the council's citations to it would silently point at new words. That is a conflict, and the loader refuses it rather than choosing a winner.

**The current version only moves forward.** Deliveries do not always arrive in order. If version 2 arrives after version 3, marked current by a source that sends its history, the pointer must stay at 3. The update says so in its `WHERE` clause: set `current_version` only where it is `NULL` or lower.

**Many rows at once.** psycopg's [`executemany`](https://www.psycopg.org/psycopg3/docs/api/cursors.html#psycopg.Cursor.executemany) sends one statement with many sets of values, pipelined, which is far quicker than a loop of `execute`. For very large loads on a full server, [`COPY`](https://www.psycopg.org/psycopg3/docs/basic/copy.html) is faster still; through PGlite's socket server it drops the connection, so the course uses `executemany`.

**A batch that goes on, and a report that does not leak.** One bad version must not stop the other twenty: each has its own transaction, and the batch records the failure and moves on. The failure is reported by the error's class name, such as `CheckViolation` or `VersionConflict`. PostgreSQL's own message can quote the row it refused, and a paragraph of an exempt paper must not reach a load report that the whole team reads, any more than Module 0's audit could quote it.

## Check questions

```question
id: half-a-version
prompt: A version has eight paragraphs, and the fifth breaks the anchor rule. What should the database hold afterwards?
options:
  - The first four paragraphs, so the search has something
  - None of that version's rows, and the document as it was before
  - All eight, with the fifth repaired
answer: None of that version's rows, and the document as it was before
explanation: >-
  Half a version answers questions wrongly: the paragraphs it has are true, and the ones it lacks change their meaning.
  The whole version is one transaction, so a failure anywhere in it undoes all of it, the document row included.
```

```question
id: retry-safe
prompt: The connector loads version 3 of the housing policy, the connection drops before it hears back, and it sends version 3 again. What should happen?
options:
  - A conflict, because version 3 is there already
  - Nothing changes, and the loader says "unchanged", because it is the same version with the same words
  - A second copy of version 3
answer: Nothing changes, and the loader says "unchanged", because it is the same version with the same words
explanation: >-
  The sender cannot know whether the first load worked, so it must be able to send again safely. An identical version
  changes nothing. Only different contents under the same version number are a conflict.
```

```question
id: pointer-back
prompt: Version 3 is current. Version 2 arrives late, marked current by the source. Where does current_version point?
options:
  - To 2, because it was loaded last
  - To 3, because the current version only moves forward
answer: To 3, because the current version only moves forward
explanation: >-
  The order of arrival is not the order of publication. Moving the pointer back would make the search answer from a
  superseded policy, the stale finding of Module 0. Module 4 handles a version that is really withdrawn.
```

```question
id: why-class-name
prompt: In your own words, why does a failed load report only the error's class name?
answer: >-
  The database's message can quote the value it refused, which can be a paragraph of a document that the people
  reading the load report may not see. The class name, such as CheckViolation, says what kind of problem it was
  without repeating any of the document.
explanation: >-
  The engineer who needs the detail can find the version by its id and look at it with the right access. The report,
  the log and the dashboard name the document and the kind of error only.
```

## Hands-on

`main.py` holds the schema of step 1.2 (`SCHEMA_SQL`), `DocumentVersion`, a version as a connector delivers it, and `load_delivery()`, which reads `council.json`: six invented versions, one of them with an anchor the schema refuses. Write two functions, and read `test_main.py` first:

- `load_version(conn, doc)` stores one version in one transaction, following the four numbered rules of its docstring, and returns `"loaded"` or `"unchanged"`. A different version under the same number raises `VersionConflict`.
- `load_batch(conn, docs)` loads each version in turn and returns one `Outcome` each, with `"failed: <class name>"` for a version that fails. One failure never stops the batch.

Press **Run tests**. Red at the start is normal; one test passes on the starter, because it only checks the data file.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/14   # this step's folder: 14 is step 1.3
python main.py
```

The first load stores five versions and refuses `LIC-FEES-2026`; the second finds nothing new. **Experiment:** in your playground's `council.json`, change the anchor `p02` to `p2` and run it again: the fees table loads.

## Recap and next

The council's documents load whole or not at all, a retry is always safe, a published version never changes in place, and the current version only moves forward. **Next:** step 1.4 gives every paragraph a vector, beside its text, and finds the nearest paragraphs in SQL.
