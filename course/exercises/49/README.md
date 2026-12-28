# Recap: what we learned

Module 4 takes the changes that Module 3's connectors deliver and keeps the index current with them: only changed paragraphs re-embedded, withdrawn papers and narrowed audiences first, the work on a queue in PostgreSQL, a new embedding model without downtime, and freshness the council can see. This recap goes back over each step: the problem, our approach, and what a team does at work.

There is no hands-on in this step. `notes.md` is yours to fill in.

## What each step solved

### 4.1 · What changed

- **The problem.** Re-embedding every paragraph of every new version costs time and money that grow with the library, not with what changed.
- **Our approach.** A SHA-256 of each paragraph's normalised words; vectors reused, in SQL, where the anchor and the hash match; one call to the model for the rest; the whole version in one transaction that locks the document row first, so a failed model call leaves the index as it was and two writers of one document take turns.
- **In production?** Yes, with the model called by a queue worker (step 4.3) *before* it opens the transaction: it embeds the changed paragraphs, then writes them in a short transaction that checks the hashes again and gives up if the document changed meanwhile, so that no transaction waits on the network.

### 4.2 · Deletes and permission changes first

- **The problem.** A withdrawn paper or a narrowed audience that waits behind slow content work is a leak for as long as it waits; a widened audience applied before its words publishes the old words; and a change lost in a crash, a failed load or an expired cursor stays wrong for ever.
- **Our approach.** The last change of each item; deletes, then narrowings, then content, with a widening only alongside its words; each page recorded with its cursor in one transaction; content owed until it succeeds, and published only if it is still what is owed, under a lock for each source; a full sync that withdraws, on its last page, what none of its pages listed, and forgets what is owed for it; tombstones that keep the record.
- **In production?** Yes. The time within which a withdrawn paper leaves search is agreed with the council and measured (step 4.5); tombstones are kept for as long as the council's retention schedule says; a full sync runs each night as a safety net.

### 4.3 · A queue in PostgreSQL

- **The problem.** One process doing all the work is slow, loses track when it crashes, and retries a broken document for ever.
- **Our approach.** A jobs table with priorities from step 4.2's order; claims with `FOR UPDATE SKIP LOCKED` (priority decides who starts, not who finishes); a claim token so only the holder finishes; leases for lost workers, and dead after the last attempt either way; doubling back-off; superseded twins of the same source and kind only, with the requeue retried once in a savepoint when a twin is queued at the same instant.
- **In production?** Yes, with several workers, the tests that need a full server run against one in CI, dead jobs in front of a named person, and handlers that lock the document row and never write over a newer revision.

### 4.4 · A new embedding model without downtime

- **The problem.** Every vector belongs to one model; replacing them all at once takes search down and leaves no way back.
- **Our approach.** The new model's vectors beside the old; a backfill a batch at a time that can stop and carry on; a loader that writes every kept model; a switch by a setting only at full coverage, counted in whole numbers; an instant switch back, because the switch records the model it replaced; locks that keep loaders, the switch and a retirement apart; the old model retired last, after its backfill is cancelled and drained and in-flight searches end.
- **In production?** Yes, with the golden set of Module 7 run on both models before the switch, a partial HNSW index per model, and the retirement run from a checklist: cancel the backfill, take its jobs off the queue, retire, then check that no vector of the model is left.

### 4.5 · Freshness you can show

- **The problem.** Nobody can see whether the index keeps up.
- **Our approach.** Lag per source from the start of the last successful sync; the 95th percentile of how long urgent changes took; urgent jobs still waiting past the limit; dead urgent jobs reported as a leak; alerts as sentences with the number and the limit.
- **In production?** Yes, with the limits written into the council's success criteria and the alerts sent to its service desk; [course 5](https://github.com/IcodeNet/icode-course-fde-evals) monitors the lag in production.

## Check questions

```question
id: recap-order
prompt: A sync brings new words for a policy, a narrowed audience and a withdrawn paper, all due now. In which order do workers claim the three jobs?
options:
  - The new words first, because the queue takes jobs in the order they came
  - The withdrawn paper, then the narrowed audience, then the new words
answer: The withdrawn paper, then the narrowed audience, then the new words
explanation: >-
  Step 4.3's claim takes the most urgent waiting job first (priority 0 for a delete, 1 for permissions, 2 for content),
  whatever order the changes came in. That is the order of claiming, not of finishing: with several workers, a quick
  content job claimed a moment later can finish before a slow delete, and a job that fails waits for its retry. So a
  delete is the first to start, and step 4.5's alerts watch how long it takes to reach search.
```

```question
id: recap-cost
prompt: A policy of forty paragraphs is republished with one sentence changed. How many paragraphs go to the embedding model?
options:
  - Forty, because it is a new version
  - One, the paragraph whose words changed
answer: One, the paragraph whose words changed
explanation: >-
  Step 3.4 keeps the anchors of unchanged paragraphs and step 4.1 reuses their vectors when the hash matches.
```

```question
id: recap-evidence
prompt: The council asks for proof that 95% of withdrawn SharePoint papers leave search within 15 minutes. What do you show?
options:
  - The code of apply_delete
  - The 95th percentile of how long deletes took to reach search over a period, against the 15-minute limit, and that no delete is still waiting, or set aside, past it
answer: The 95th percentile of how long deletes took to reach search over a period, against the 15-minute limit, and that no delete is still waiting, or set aside, past it
explanation: >-
  Code says what should happen; a measurement over real changes says what did. A percentile counts only the changes
  that arrived, so the proof also needs the queue: no urgent job waiting longer than the limit, none set aside.
```

## Further reading

- PostgreSQL: [SELECT](https://www.postgresql.org/docs/current/sql-select.html), for its locking clause, and [aggregate functions](https://www.postgresql.org/docs/current/functions-aggregate.html), including `percentile_cont`
- [pgvector](https://github.com/pgvector/pgvector): filtering, and partial indexes
- Course 1's [retries with tenacity](https://github.com/IcodeNet/icode-course-fde-python/blob/main/course/exercises/46/README.md), for back-off in general

**Next:** Module 5, hybrid search and reranking, tunes search on an index that is now complete and current: full-text search in PostgreSQL, fusion in one query and a reranker. It is coming soon, as described in [the course plan](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/docs/course-plan.md).
