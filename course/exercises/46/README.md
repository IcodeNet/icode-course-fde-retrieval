# A new embedding model without downtime

## Concept

Steps 4.1 to 4.3 keep the index current with the documents. One change touches every paragraph at once: a new embedding model. A better model comes out, or the council moves from the stand-in to a real one, or the provider retires the model the index was built with. Every vector belongs to one model (step 1.4): a question embedded by the new model cannot be compared with paragraphs embedded by the old one. The obvious way, delete the vectors and embed everything again, takes search down for as long as the embedding takes, and leaves no way back if the new model turns out worse.

This step changes the model the way production teams change a database: the new beside the old, filled in the background, a switch when it is complete, and a switch back.

## Theory

**Two models side by side.** Since step 1.4, each vector is stored with the name of the model that made it, in the key. So the new model's vectors are simply more rows, beside the old ones, and nothing that uses the old model notices them. Both stand-in models here make 384 numbers. A real new model often makes a different number, such as 768; then its vectors need a column or table of their own size, because a pgvector column has one fixed size, and the same steps apply to it.

**Backfill: fill in the background, a batch at a time.** A *backfill* embeds, with the new model, every paragraph of every current version that has no vector of the new model yet. It works a batch at a time, one call to the model and one transaction per batch, and asks the database each time what is still missing. So it can stop at any point, because of a timeout, a deploy or a rate limit, and the next run carries on: the batches that committed are never embedded again, and only the batch that was cut off is done over. Search goes on using the old model all along: there is no moment when search is down. On the council's server the batches run as jobs on step 4.3's queue, behind deletes and permission changes.

**Coverage, and the switch.** *Coverage* is the share of current paragraphs that have a vector of a model. The active model is a setting, one row in `index_settings`. `switch_model` changes it only at full coverage: a switch at 40% would make 60% of the council's paragraphs unfindable, silently, because the search would simply never return them. Paragraphs loaded while two models are kept need vectors of both: the given `load_paragraphs` writes a vector of every kept model before it makes a document current, so a new document is found whichever model is active, and after a switch back too. Steps 4.1 and 4.2 write vectors of `MODEL` only; before a model change begins, their loaders are changed to write every kept model in the same way. A loader that forgets shows up in the coverage check, and another backfill run fills the gap. The check and the switch are two statements. Putting them in one transaction is not enough on a busy server, because a loader can commit a new paragraph between the check and the switch, under PostgreSQL's default isolation, or read the kept models just before the switch and write for the old set just after it. There are two ways to stop that: loaders pause and drain while the switch runs, or locks keep them apart. This step uses the locks. The given `load_paragraphs` starts its transaction with `LOCK TABLE passages IN ROW EXCLUSIVE MODE`, before it reads `kept_models`, and `switch_model` and `retire_model` start their own with `LOCK TABLE passages IN SHARE ROW EXCLUSIVE MODE`. In [PostgreSQL's lock modes](https://www.postgresql.org/docs/16/explicit-locking.html), ROW EXCLUSIVE does not conflict with itself and conflicts with SHARE ROW EXCLUSIVE, which conflicts with itself too. So loaders never wait for each other, a switch waits until the loaders in progress have committed, a loader that starts during a switch waits until it has committed and then reads the new set, and a switch and a retirement never run at once. The weaker SHARE mode would not do: two SHARE locks do not conflict, so a switch to a model could commit while that model was being retired, and leave search with an active model and no vectors at all. PGlite serves one session at a time, so the tests check the order of the statements, with the lock first.

**A switch back.** The old vectors are still there, so switching back is the same call with the old model, and is instant. The switch also records the model it replaced, as the setting `previous_model`, and the given `kept_models` counts it. Without that, a switch on an index that holds no vectors yet would leave nothing that names the old model, the first documents loaded after it would get vectors of the new model only, and the switch back would find none of them. That is what makes the switch safe to try: run Module 7's golden set on the new model, and if the scores per audience drop, switch back while you find out why.

**Retire the old model last.** With two models, an HNSW index over every row holds both, and the model in the `WHERE` clause is one more filter applied after the index is scanned, which [pgvector's README](https://github.com/pgvector/pgvector) warns can return fewer rows (step 1.5). Its advice for a filter on a few values is a partial index: `CREATE INDEX ... USING hnsw (embedding vector_cosine_ops) WHERE (model = 'acme-hash-384-v2')`, one per model. The old model's vectors cost a backfill's worth of time to recreate. Retire them only when nobody will switch back, and only after every search that began before the switch has finished: a search that read the old setting still uses the old model, and its vectors must be there until it ends. The active model can never be retired. `retire_model` takes the same SHARE ROW EXCLUSIVE lock as the switch, first: a loader that chose its models before the retirement commits first, and its vectors of the old model go with the rest, so the old model cannot come back through `kept_models`. Before a retirement, the operator cancels the model's backfill, takes its jobs still queued off the queue (step 4.3), and waits for its workers to stop, then retires, then checks that no vector of the model is left (`SELECT count(*) FROM passage_embeddings WHERE model = ...`). `backfill` records itself in the `backfills` table while it is unfinished, running or stopped part way, and `retire_model` refuses a model that has a row there; the given `cancel_backfill` takes it away once the workers have stopped.

**What this design does not cover.** The locks keep loaders, switches and retirements apart, and the checks refuse a retirement that a backfill would undo. They do not protect against operator mistakes during a model change: a backfill started again after its cancellation, by hand or by a job still queued, a retirement of the model that a rollback still needs, or a loader written for one model only (steps 4.1 and 4.2 until they write every kept model). The procedure above, run from a checklist, is what covers those.

## Check questions

```question
id: why-not-delete
prompt: Why not delete the old vectors and embed every paragraph with the new model in one go?
options:
  - Because pgvector cannot delete vectors
  - Because search would be down until it finished, and there would be no way back if the new model is worse
answer: Because search would be down until it finished, and there would be no way back if the new model is worse
explanation: >-
  Old and new side by side keeps search working during the backfill, and the old vectors make the switch back instant.
```

```question
id: partial-switch
prompt: The backfill has embedded 40% of the paragraphs. What would a resident notice if search switched to the new model now?
options:
  - Nothing, because the old vectors fill the gaps
  - Searches that miss 60% of the council's paragraphs, with no error
answer: Searches that miss 60% of the council's paragraphs, with no error
explanation: >-
  A search with the new model compares only with vectors of the new model. The missing paragraphs are not wrong; they
  are simply never found. That is why the switch needs full coverage.
```

```question
id: resumable
prompt: The backfill stops after three batches because the model's service times out. What does the next run do?
options:
  - Starts again from the first paragraph
  - Embeds only the paragraphs that still have no vector of the new model
answer: Embeds only the paragraphs that still have no vector of the new model
explanation: >-
  Each batch commits on its own, and each batch asks the database what is still missing. A stopped backfill loses
  none of the batches that committed and never embeds them again; only the batch that was cut off, which never
  committed, is embedded again.
```

## Hands-on

`main.py` holds `NEW_MODEL` and `SALTS` (which stand-in each model is), the settings and backfills tables, `cancel_backfill`, `load_paragraphs` and `create_council`, which load three public documents with vectors of the first model, and `search_active`, which searches with the active model. Write five functions, and read `test_main.py` first:

- `active_model(conn)` returns the model search uses.
- `coverage_counts(conn, model)` returns how many current paragraphs have a vector of the model, and how many there are (`coverage`, given, turns them into a share).
- `backfill(conn, model, embed, batch_size, max_batches)` fills in the missing vectors, a batch at a time, and records itself in `backfills` until nothing is left.
- `switch_model(conn, model)` changes the active model, only at full coverage, says the percentage from whole counts, and records the model it replaced as `previous_model`.
- `retire_model(conn, model)` deletes a model's vectors, never the active model's nor one with an unfinished backfill, and its `previous_model` setting.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/46   # this step's folder: 46 is step 4.4
python main.py
```

It backfills in two runs, with a refused switch in between, then switches and switches back.

## Recap and next

A new model goes in beside the old one, filled in by a backfill that can stop and carry on, switched on by a setting only when every paragraph has its vector, and switched off again at once. **Next:** step 4.5 shows the council how fresh the index is: the lag per source, and an alert when it passes the agreed limit.
