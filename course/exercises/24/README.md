# Row-level security, the second lock

## Concept

Step 2.2's search keeps the council's rule with one line of its `WHERE` clause. Code changes. Next month someone adds a "related documents" query, a report for the communications team, or a quick script to check the index, and forgets that line; or a framework builds its own SQL and has no idea it exists. Each of those queries shows a resident the exempt papers, and no test of the search notices, because the search itself is still right.

A council needs the rule kept in a place that every query passes through, whoever wrote it. PostgreSQL has one: row-level security.

## Theory

**Row-level security.** [PostgreSQL's row security policies](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) attach rules to a table about which rows each role may read. Once a table has `ENABLE ROW LEVEL SECURITY`, a role sees only the rows a policy lets it see; with no policy, it sees none. The policy is applied by the database to every query on the table, so a query that forgets its own filter still gets only the allowed rows. This is the second lock: the search's filter makes the search correct and fast, and row-level security keeps a query that forgets the filter from leaking. A policy's `USING` condition decides which rows a role reads; `WITH CHECK` would decide which rows it may write, and with no policy for writing, writes are refused too.

**Who it does not apply to.** Row-level security never limits a superuser, or a role with the `BYPASSRLS` attribute. It does not limit a table's owner either, unless the table also has `FORCE ROW LEVEL SECURITY`. PGlite's connections, like many applications' connections, run as the superuser "postgres". So the search runs its queries as a different role, `council_search`:

- `CREATE ROLE council_search NOLOGIN NOINHERIT NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE`: a role nobody can log in as, with no power beyond what it is granted; the search switches to it. Roles belong to the whole server, so a role of that name may exist already, made by someone else, perhaps with `BYPASSRLS`. The migration adopts an existing role only when it has none of those powers and is a member of no other role, and refuses otherwise: a role found by its name alone could bypass every policy.
- `GRANT SELECT` on the four tables, and nothing else: it cannot insert, update or delete, so a mistake cannot change the data either.
- `FORCE ROW LEVEL SECURITY` as well as `ENABLE`, so that the rule holds even for a query run as the owner.

**The policy reads the person's groups from the transaction.** A policy is SQL, and it needs to know who is asking. The search tells it with a setting of its own, `app.groups`, set for the current transaction only: `set_config('app.groups', 'officers,service:property', true)`. The policy on `documents` reads it with `current_setting('app.groups', true)` (the `true` means "NULL if it was never set"), splits it on commas with `string_to_array`, and calls step 2.1's `may_see`. The policies on the other three tables let a row through when its document is visible: they look up `documents`, and the documents policy applies inside that look-up too. An empty or missing setting is a resident. Once a custom setting has been set in a session, it reads as an empty string, not NULL, after its transaction ends; `nullif(..., '')` treats both the same.

**Policies filter the index's candidates too.** PostgreSQL adds a policy's condition to the query as if it were part of the `WHERE` clause, so with pgvector's HNSW index it filters the index's candidates exactly as step 2.2's filter does: a search that relied on row-level security alone, with iterative scans off, gives a resident no results at all, and with them it gives a full page. The search keeps its own filter as well: it is the first lock, it is a cheaper condition than the policies' `EXISTS` look-ups, and it still works where row-level security is not in force, such as a copy of the data in another system.

**One transaction, then back to normal.** `as_person` opens a transaction, runs `SET LOCAL ROLE council_search`, and sets `app.groups` with `true` for "local". Both end when the transaction ends, whether it commits or fails, so the connection is the superuser again, with no groups, before anything else uses it ([SET ROLE](https://www.postgresql.org/docs/current/sql-set-role.html), [configuration functions](https://www.postgresql.org/docs/current/functions-admin.html)). Step 2.4 shows what goes wrong on a shared connection when a setting is made for the whole session instead. It refuses to start inside an open transaction: there, psycopg's `transaction()` is only a savepoint, and `SET LOCAL` would last until the outer transaction ends, after the block.

**A comma would add a group.** The setting is a list joined with commas. A group name that contains a comma, such as `"officers,committee:cabinet"`, would turn into two groups. `as_person` checks every name against the council's pattern before setting anything, and refuses one that does not match. It checks the whole name with `fullmatch`: in a Python pattern, `$` also matches just before a final line break, so `"officers\n"` would pass a `match` with `$`.

**Checking the lock is on.** A new table added next year, readable by the search role and without a policy, is a hole; so is a view over `documents`, which reads its tables as its owner, not through the policies, unless it is created `WITH (security_invoker = true)`; so is a materialised view, which keeps its own copy of the rows; so is `TRUNCATE`, which ignores row-level security; and so is the role itself, if someone later gives it `BYPASSRLS` or lets a login act as it. `rls_problems` asks PostgreSQL's catalogue about all of them. [`pg_class`](https://www.postgresql.org/docs/current/catalog-pg-class.html) lists every relation with its kind, `relkind`: `'r'` an ordinary table, `'p'` a partitioned table (its policies apply to its partitions when it is queried), `'v'` a view and `'m'` a materialised view. `has_table_privilege` says which privileges the role holds (`MAINTAIN` exists from PostgreSQL 17, so it is checked only there), and `pg_roles` and `pg_auth_members` say what the role can do and who can act as it. An empty list means none of these holes was found. It belongs in the test suite, so that a hole is found when it is made. The migration also refuses to adopt an existing role of that name with any power, or with members: on a shared server, use a database of its own for the course.

**What this lock does not stop.** Row-level security holds for every query that runs as the search role with the groups the request set. It cannot hold against SQL that changes those two things. Inside `as_person`, `RESET ROLE` gives the connection back to its own user, the superuser on PGlite, and `set_config('app.groups', 'committee:cabinet', true)` gives the role the Cabinet's groups. So SQL injection, a person's words run as SQL, is still a full leak: every value stays a parameter, as in step 2.2. In production the application connects as a login role that is neither a superuser nor the tables' owner, so `RESET ROLE` gains nothing, and the groups come from the server, never from the request (step 2.4). One more, smaller leak: PostgreSQL's catalogue is readable by every role, and `pg_class.reltuples`, its estimate of how many rows a table has, shows the search role the total number of documents, the ones it may not see included.

## Check questions

```question
id: why-own-role
prompt: Row-level security is on, with a policy, and a query run on PGlite's connection still returns exempt papers to a resident. Why?
options:
  - The policy is wrong
  - The connection runs as the superuser, which row-level security never limits, so the query must run as the search role
  - Row-level security does not work on PGlite
answer: The connection runs as the superuser, which row-level security never limits, so the query must run as the search role
explanation: >-
  Superusers and roles with BYPASSRLS skip every policy, and owners skip them unless the table forces them. The search
  switches to council_search, a role that can only read and is always limited.
```

```question
id: set-local
prompt: as_person sets the role with SET LOCAL ROLE and the groups with set_config(..., true). What happens to both when the block ends with an error?
options:
  - They stay, until the connection is closed
  - They end with the transaction, so the connection is the superuser again with no groups
  - The role stays and the groups end
answer: They end with the transaction, so the connection is the superuser again with no groups
explanation: >-
  LOCAL and true both mean "for this transaction". A rollback ends the transaction as surely as a commit, so nothing a
  person set survives into the next use of the connection.
```

```question
id: two-locks
prompt: With row-level security in place, can the search drop its own permission filter?
options:
  - Yes, because the database applies the rule anyway
  - No; the filter in the query keeps the index's results full and the plan fast, and the two locks are tested apart, so one mistake is never a leak
answer: No; the filter in the query keeps the index's results full and the plan fast, and the two locks are tested apart, so one mistake is never a leak
explanation: >-
  Each lock covers the other's mistakes: a forgotten filter, or a dropped policy. The search's filter also works with
  iterative index scans to fill the page. The tests check each lock with the other one switched off.
```

```question
id: comma-check
prompt: In your own words, why does as_person refuse a group name with a comma in it?
answer: >-
  The groups reach the policy as one setting, joined with commas and split again in SQL. A name with a comma in it
  would be split into two groups, and a person could gain a group they are not in, such as committee:cabinet, by
  having it written into another group's name.
explanation: >-
  Anything joined into text and split again needs its separator kept out of the values. The council's pattern for group
  names already forbids commas; as_person checks it before setting anything.
```

## Hands-on

`main.py` holds `forgetful_search`, a search whose author forgot the permission filter, and the council comes from `council.py`, with step 2.1's `may_see`. Write three functions, and read `test_main.py` first. Write `rls_migration` first: every test's set-up runs it, so until it exists every test stops with `Not implemented: rls_migration`.

- `rls_migration()` returns the SQL for the second lock: the role, its grants, row-level security enabled and forced on the four tables, and the four policies. It must run again safely on the same server, because roles belong to the whole server.
- `as_person(conn, groups)` is a context manager: it checks the group names and that no transaction is open, then, inside one transaction, switches to the search role and sets `app.groups`.
- `rls_problems(conn)` lists every way round the lock that the catalogue shows: tables not enabled or not forced, views and materialised views the role can read, privileges that change a table, powers of the role, and roles that can act as it.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/24   # this step's folder: 24 is step 2.3
python main.py
```

The forgetful search shows anyone the exempt papers until the lock is on; then a resident gets public notices and a property officer the papers. **Experiment:** remove `FORCE` from one table in your migration and run `rls_problems`.

## Recap and next

A query that forgets the rule no longer leaks, because the database keeps it, for a role that can only read, with the person's groups set for one transaction. **Next:** step 2.4 takes those groups from a signed sign-in token, and makes sure a pooled connection never hands one person's groups to the next.
