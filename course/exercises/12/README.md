# A schema for passages you can cite

## Concept

Step 1.1 gave you a PostgreSQL with pgvector and a way to tell what it can do. It is empty. Module 0's audit needed four facts for every passage: which document, which version, which paragraph, and the exact words. A citation that says "the housing policy says three years" cannot be checked; one that says `POL-HSG-014`, version 3, paragraph `p4` can, as long as the database still holds that paragraph of that version, word for word, after version 4 is published.

So the schema comes first, and it is designed for citations. And because a schema changes over the life of a customer's system, the way it is created matters as much as what it says: the same steps, in the same order, on a laptop, in CI and on the council's server.

## Theory

**Three tables.** Migration 1, given, creates two of them:

- `documents`: one row per document, with its id, title, audience, allowed groups and `current_version`, the version the council publishes now. `NULL` means withdrawn.
- `document_versions`: one row per version of a document, with the date it was published. A version is never edited; a change is a new version.

You write the third, `passages`: one row per paragraph of one version. Its primary key is `(document_id, version, anchor)`, so a citation names exactly one row. The cutting of documents into paragraphs is the subject of [chunking compared](https://github.com/IcodeNet/icode-course-rag-search/blob/main/course/exercises/13/README.md) in the RAG course; here a chunk is one paragraph, because a person checking a citation looks for a paragraph, and step 3.4 keeps the council's own paragraph breaks when it reads a PDF or a Word file.

**Constraints: rules the database keeps.** A constraint is a rule written into the table, and PostgreSQL refuses any row that breaks it, whichever program writes the row. [PostgreSQL's constraints](https://www.postgresql.org/docs/current/ddl-constraints.html) used here:

- `NOT NULL`: the value is required.
- `CHECK (...)`: the row must pass a test. `anchor ~ '^p[1-9][0-9]*$'` uses `~`, PostgreSQL's regular-expression match: "p", a digit from 1 to 9, then any digits. So `p4` and `p12` pass; `p0`, `p04`, `P4` and `4` fail. One spelling per paragraph matters: if `p4` and `p04` could both exist, two citations to "paragraph 4" could point at different rows.
- `PRIMARY KEY`: no two rows share these values.
- `FOREIGN KEY ... REFERENCES ... ON DELETE CASCADE`: a passage must belong to a version that exists, and deleting the version deletes its passages, so no passage is left pointing at nothing.

A body must hold something to read. `length(trim(body)) > 0` is not enough, because `trim` removes spaces only, not tabs or line breaks; `body ~ '[^[:space:]]'` asks for one character that is not white space of any kind.

**Migrations: numbered changes that run once.** A migration is one change to the schema, kept in the code with a number. A ledger table, here `schema_migrations`, records which numbers a database has had. Applying the migrations means running, in order, the ones the ledger does not list. The same code then brings a new laptop, a CI run and the council's server to the same schema. Tools such as [Alembic](https://alembic.sqlalchemy.org/en/latest/) do this for larger projects; the rules below are theirs too, written out so that you see each one.

- **Numbered 1 to n.** A gap or a repeat means a migration is missing or two people chose the same number. Refuse before running anything.
- **Never edited after it runs.** The ledger keeps a checksum, a fingerprint of each migration's SQL (SHA-256 here). If the SQL in the code no longer matches, someone has edited a migration that some databases have already had, and those databases no longer match the code. The fix is a new migration, never an edit.
- **Nothing applied that the code does not know.** A database that has migration 3 while the code stops at 2 is running a newer version of the code than this one, or the code has lost a file. Refuse.
- **One transaction per migration.** PostgreSQL can run `CREATE TABLE` and most other schema changes inside a transaction, so a migration that fails part way leaves nothing behind, and its ledger row is written in the same transaction. The migrations before it stay.

**Transactions in psycopg.** The connection in the tests is in autocommit mode: each statement takes effect at once. `with conn.transaction():` groups statements so that they all take effect at the end of the block, or none do if an error leaves it. [psycopg's guide to transactions](https://www.psycopg.org/psycopg3/docs/basic/transactions.html) explains both.

## Check questions

```question
id: why-anchor-pattern
prompt: Why does the schema refuse the anchor "p04" when "p4" is allowed?
options:
  - Because leading zeros take more space
  - Because each paragraph must have one spelling, so that two citations to paragraph 4 can never point at different rows
  - Because PostgreSQL cannot store a zero in text
answer: Because each paragraph must have one spelling, so that two citations to paragraph 4 can never point at different rows
explanation: >-
  The primary key only stops two rows with the same anchor text. "p4" and "p04" are different text, so without the
  pattern both could exist in one version. The pattern leaves one way to write each paragraph's number.
```

```question
id: edit-or-new
prompt: Migration 2 has run on the council's server. Someone finds a mistake in it. What is the fix?
options:
  - Edit migration 2 and run the migrations again
  - Write migration 3, which corrects the schema, and leave migration 2 as it is
answer: Write migration 3, which corrects the schema, and leave migration 2 as it is
explanation: >-
  Databases that have had migration 2 will never run it again, so an edit reaches only new databases, and the two kinds
  drift apart. The checksum in the ledger catches the edit. A new migration reaches every database the same way.
```

```question
id: cascade
prompt: A version of a document is deleted. What happens to its passages, and why is that the right rule here?
options:
  - They stay, so citations to them keep working
  - They are deleted with it, so no passage is left that belongs to no version
answer: They are deleted with it, so no passage is left that belongs to no version
explanation: >-
  A passage without its version cannot say which document or date it comes from, so it cannot back a citation. Versions
  are normally kept and marked superseded, not deleted; when one is deleted, its passages go with it. Module 4 decides
  when deleting is right.
```

```question
id: one-transaction
prompt: In your own words, why does each migration run in its own transaction with its ledger row?
answer: >-
  If the migration fails part way, the transaction undoes everything it did, and its ledger row is never written, so
  the database is as it was and the next run tries it again. If it succeeds, the change and the record of it are saved
  together, so the ledger always tells the truth.
explanation: >-
  A ledger row without the change, or a change without its row, makes the next run do the wrong thing. PostgreSQL can
  run schema changes inside a transaction, which many databases cannot.
```

## Hands-on

`main.py` holds `Migration`, with a `checksum` of its SQL, the given SQL of migration 1 (`DOCUMENTS_SQL`), the ledger's SQL (`LEDGER_SQL`), and `migrations()`, the list the course applies. Write two functions, and read `test_main.py` first:

- `passages_migration()` returns the SQL of migration 2: the `passages` table, with the four columns, keys and checks its docstring lists.
- `apply_migrations(conn, wanted)` applies the migrations this database has not had, in order, each in its own transaction with its ledger row, and returns their names. Check the numbers, then the ledger, before running anything. The docstring gives the exact error messages.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/12   # this step's folder: 12 is step 1.2
python main.py
```

The first run applies both migrations and the second applies none. **Experiment:** add a comment to the end of `DOCUMENTS_SQL` and see what a database that has had migration 1 says about it. The run starts a fresh database each time, so try it in a test: `test_an_edited_migration_is_refused_and_nothing_new_runs` does exactly this.

## Recap and next

The council's schema now holds every version and paragraph a citation needs, refuses rows that would break a citation, and reaches every database by the same numbered steps. **Next:** step 1.3 loads the council's documents into it, so that nobody ever reads half a version.
