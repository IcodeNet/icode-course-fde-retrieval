# Recap: what we learned

Module 4 takes the changes that Module 3's connectors deliver and keeps the index current with them: only changed paragraphs re-embedded, withdrawn papers and narrowed audiences first, the work on a queue in PostgreSQL, a new embedding model without downtime, and freshness the council can see. This recap goes back over each step: the problem, our approach, and what a team does at work.

There is no hands-on in this step. `notes.md` is yours to fill in.

## What each step solved

### 4.1 · What changed

- **The problem.** Re-embedding every paragraph of every new version costs time and money that grow with the library, not with what changed.
- **Our approach.** A SHA-256 of each paragraph's normalised words; vectors reused, in SQL, where the anchor and the hash match; one call to the model for the rest; the whole version in one transaction, so a failed model call leaves the index as it was.
- **In production?** Yes, with the model call made by a queue worker (step 4.3), so that no transaction waits on the network.

### 4.2 · Deletes and permission changes first

- **The problem.** A withdrawn paper or a narrowed audience that waits behind slow content work is a leak for as long as it waits.
- **Our approach.** Each change split into steps against what the index holds; deletes, then permission changes, then content; deletes and permissions one statement each, committed on their own; tombstones that keep the record; a failed content load reported without holding anything back.
- **In production?** Yes. The time within which a withdrawn paper leaves search is agreed with the council and measured (step 4.5); tombstones are kept for as long as the council's retention schedule says.

### 4.3 · A queue in PostgreSQL

- **The problem.** One process doing all the work is slow, loses track when it crashes, and retries a broken document for ever.
- **Our approach.** A jobs table with priorities from step 4.2's order; claims with `FOR UPDATE SKIP LOCKED`; only the holder finishes a job; leases for lost workers; doubling back-off; dead jobs set aside; superseded twins.
- **In production?** Yes, with several workers, the two-worker test run on a full server in CI or a codespace, and dead jobs in front of a named person.

### 4.4 · A new embedding model without downtime

- **The problem.** Every vector belongs to one model; replacing them all at once takes search down and leaves no way back.
- **Our approach.** The new model's vectors beside the old; a backfill a batch at a time that can stop and carry on; a switch by a setting only at full coverage; an instant switch back; the old model retired last.
- **In production?** Yes, with the golden set of Module 7 run on both models before the switch, and a partial HNSW index per model.

### 4.5 · Freshness you can show

- **The problem.** Nobody can see whether the index keeps up.
- **Our approach.** Lag per source from the start of the last successful sync; the 95th percentile of how long urgent changes took; alerts as sentences with the number and the limit; dead jobs counted.
- **In production?** Yes, with the limits written into the council's success criteria and the alerts sent to its service desk; [course 5](https://github.com/IcodeNet/icode-course-fde-evals) monitors the lag in production.

## Check questions

```question
id: recap-order
prompt: Which change reaches search first when a sync brings new words for a policy, a narrowed audience and a withdrawn paper?
options:
  - The new words, because the queue takes jobs in the order they came
  - The withdrawn paper, then the narrowed audience, then the new words
answer: The withdrawn paper, then the narrowed audience, then the new words
explanation: >-
  Step 4.2 orders the steps, and step 4.3's priorities keep that order on the queue, whatever order the changes came
  in.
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
prompt: The council asks for proof that withdrawn papers leave search within 15 minutes. What do you show?
options:
  - The code of apply_delete
  - The 95th percentile of how long deletes took to reach search over a period, against the 15-minute limit, with the alert that fires when it is passed
answer: The 95th percentile of how long deletes took to reach search over a period, against the 15-minute limit, with the alert that fires when it is passed
explanation: >-
  Code says what should happen; a measurement over real changes says what did. Step 4.5 records each change and
  measures it.
```

## Further reading

- PostgreSQL: [SELECT](https://www.postgresql.org/docs/current/sql-select.html), for its locking clause, and [aggregate functions](https://www.postgresql.org/docs/current/functions-aggregate.html), including `percentile_cont`
- [pgvector](https://github.com/pgvector/pgvector): filtering, and partial indexes
- Course 1's [retries with tenacity](https://github.com/IcodeNet/icode-course-fde-python/blob/main/course/exercises/46/README.md), for back-off in general

**Next:** Module 5, hybrid search and reranking, tunes search on an index that is now complete and current: full-text search in PostgreSQL, fusion in one query, a cross-encoder and LlamaIndex. It is coming soon, as described in [the course plan](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/docs/course-plan.md).
