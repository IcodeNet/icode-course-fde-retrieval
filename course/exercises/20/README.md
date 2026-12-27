# The access model as tables

## Concept

Module 1 put the council's documents, versions, paragraphs and vectors into PostgreSQL, and its search finds the nearest paragraphs for anyone who asks. That was the first leak in Module 0's pilot: a resident asked about the Mill Lane depot and got the exempt Cabinet paper with its reserve price. Step 0.1 wrote the council's rule in Python, but a rule in Python only protects the code that remembers to call it. The search runs in the database, so the rule must live there too, with the facts it needs: who is in which group.

This module answers "who may see what" in five steps. This first one stores the access model as tables and writes the rule as a SQL function that every later query can use.

## Theory

**Groups and memberships.** People are not given documents one by one. They are put in groups, and documents name the groups that may see them. That is the model behind Microsoft 365's groups, Azure AI Search's [per-user security trimming](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/37/README.md), and most document stores a council runs. Two tables hold it:

- `groups`: every group that exists, with a name in one pattern: lower-case letters, then optionally a colon and a name (`officers`, `service:housing`, `committee:cabinet`). One spelling per group, checked by the database.
- `memberships`: who is in which group, one row per person and group. Its foreign key to `groups` refuses a membership of a group that does not exist.

A resident has no memberships at all. They are anyone who is not signed in as staff or as a councillor, so the search must give a correct answer for a person with no groups.

**The rule as a SQL function.** PostgreSQL can hold a function written in SQL, and every query can call it ([CREATE FUNCTION](https://www.postgresql.org/docs/current/sql-createfunction.html)):

- `'officers' = ANY (groups)` is true when "officers" is one of the array's values.
- `allowed && groups` is true when the two arrays share a value: `&&` is PostgreSQL's array overlap operator ([array functions and operators](https://www.postgresql.org/docs/current/functions-array.html)).
- `CASE audience WHEN ... ELSE false END` gives every audience the council does not use the answer false: deny by default, as in step 0.1.
- `IMMUTABLE` tells PostgreSQL that the same arguments always give the same answer, which lets it use the function freely inside a query.

**NULL is not false.** In SQL, comparing anything with NULL gives NULL, "unknown", not false. `'officers' = ANY (NULL)` is NULL, and so is `allowed && NULL`, when the whole array is NULL. A `WHERE` clause drops a row whose condition is NULL, so a search happens to be safe; but `NOT may_see(...)`, a report of who may not see what, or a `CASE` built on it, turns NULL into a wrong answer. `= ANY` also gives NULL when the array holds a NULL element and nothing matches: `'officers' = ANY ('{members,NULL}')` is NULL, not false. `&&` skips NULL elements and gives false. The function never returns NULL: `coalesce` turns each comparison's NULL answer into false.

**The same rule, tested against the first one.** Step 0.1's rule in Python is the specification. The tests run the SQL function on every combination of six audiences, four lists of allowed groups and seven sets of groups (one with a NULL element), 168 cases, and expect the same answer as Python every time. A rule written twice must be tested as one rule.

**A misspelt group hides a document from everyone.** A document that allows `committee:cabnet` instead of `committee:cabinet` is safe, because nobody is in a group that does not exist. It is also useless, and nobody notices: the councillors simply never find it. Deny by default turns a typing mistake into an invisible document. So the access model needs a report of every allowed group that does not exist, for the council's records manager, who fixes the source system. Module 3's connectors run it after every load.

## Check questions

```question
id: why-in-database
prompt: The search already calls step 0.1's may_see in Python. Why move the rule into a SQL function?
options:
  - Because SQL is faster than Python for every task
  - So that the rule is applied inside the database query that finds the paragraphs, and every query can use the same rule
  - Because Python cannot compare lists of groups
answer: So that the rule is applied inside the database query that finds the paragraphs, and every query can use the same rule
explanation: >-
  A rule in Python works only after the database has returned the rows, so forbidden rows have already left it. In
  SQL the rule is part of the query: step 2.2 puts it into the vector search, and step 2.3 into row-level security.
```

```question
id: null-not-false
prompt: A councillor's groups are missing (NULL). What should may_see('restricted', '{committee:cabinet}', NULL) return?
options:
  - NULL, because the groups are unknown
  - false, because a person with no groups is a resident
  - true, because the document names a group
answer: false, because a person with no groups is a resident
explanation: >-
  NULL means "unknown" in SQL, and NOT NULL is still NULL, so a report built on the function would get it wrong. The
  rule gives a definite answer: no groups, no access to anything that is not public.
```

```question
id: misspelt-group
prompt: A Cabinet paper allows the group "committee:cabnet", which does not exist. Who may see it, and what should happen?
options:
  - Every councillor, because the name is nearly right
  - Nobody; and a report names it so that the records manager can fix the source
  - Everyone, because the group cannot be checked
answer: Nobody; and a report names it so that the records manager can fix the source
explanation: >-
  Guessing what a broken name means is how a mistake becomes a leak, so nobody sees it. But a paper nobody can see is a
  failure too, and a quiet one, so unknown_groups reports it.
```

```question
id: why-truth-table
prompt: In your own words, why do the tests compare the SQL function with step 0.1's Python rule on 168 cases?
answer: >-
  The council's rule now exists in two places, and the two must never disagree, or the search and a report built on the
  Python rule would give different answers about the same person and document. Running both on every combination of
  audience, allowed groups and groups proves they are the same rule, including the cases with no groups and with an
  audience the council does not use.
explanation: >-
  A rule kept twice drifts unless something checks it. The table of cases is that check, and it runs on every change.
```

## Hands-on

`main.py` holds the tables (`SCHEMA_SQL`), the council's groups and memberships, and six documents: one withdrawn, and one that allows a misspelt group. `create_council` loads them. Write four functions, and read `test_main.py` first. Write `may_see_function` first: every test's set-up creates the function, so until it exists every test stops with `Not implemented: may_see_function`.

- `may_see_function()` returns the SQL that creates `may_see(audience, allowed, groups)`, step 0.1's rule as an `IMMUTABLE` SQL function that never returns NULL, even for groups with a NULL element.
- `groups_of(conn, person)` returns a person's groups, sorted; a resident has none.
- `visible_documents(conn, groups)` returns the ids of the current documents a person with those groups may see, decided by `may_see` in SQL.
- `unknown_groups(conn)` returns every (document, group) where a document allows a group that does not exist. `unnest` turns an array into rows ([array functions](https://www.postgresql.org/docs/current/functions-array.html)).

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/20   # this step's folder: 20 is step 2.1
python main.py
```

It prints what each person may see and the misspelt group. **Experiment:** add the policy officer to `committee:cabinet` in `MEMBERSHIPS` and run it again.

## Recap and next

The council's groups, memberships and rule live in the database, and the rule gives a definite answer for everyone, residents included. **Next:** step 2.2 puts it inside the search query itself, and keeps a resident's results full.
