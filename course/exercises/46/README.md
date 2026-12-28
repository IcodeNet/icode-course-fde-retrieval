# A new embedding model without downtime

## Concept

Steps 4.1 to 4.3 keep the index current with the documents. One change touches every paragraph at once: a new embedding model. A better model comes out, or the council moves from the stand-in to a real one, or the provider retires the model the index was built with. Every vector belongs to one model (step 1.4): a question embedded by the new model cannot be compared with paragraphs embedded by the old one. The obvious way, delete the vectors and embed everything again, takes search down for as long as the embedding takes, and leaves no way back if the new model turns out worse.

This step changes the model the way production teams change a database: the new beside the old, filled in the background, a switch when it is complete, and a switch back.

## Theory

**Two models side by side.** Since step 1.4, each vector is stored with the name of the model that made it, in the key. So the new model's vectors are simply more rows, beside the old ones, and nothing that uses the old model notices them. Both stand-in models here make 384 numbers. A real new model often makes a different number, such as 768; then its vectors need a column or table of their own size, because a pgvector column has one fixed size, and the same steps apply to it.

**Backfill: fill in the background, a batch at a time.** A *backfill* embeds, with the new model, every paragraph of every current version that has no vector of the new model yet. It works a batch at a time, one call to the model and one transaction per batch, and asks the database each time what is still missing. So it can stop at any point, because of a timeout, a deploy or a rate limit, and the next run carries on without embedding anything twice. Search goes on using the old model all along: there is no moment when search is down. On the council's server the batches run as jobs on step 4.3's queue, behind deletes and permission changes.

**Coverage, and the switch.** *Coverage* is the share of current paragraphs that have a vector of a model. The active model is a setting, one row in `index_settings`. `switch_model` changes it only at full coverage: a switch at 40% would make 60% of the council's paragraphs unfindable, silently, because the search would simply never return them. Paragraphs loaded while the backfill runs need vectors of both models; the loader writes both while two models are kept, and the coverage check catches any it missed, which another backfill run then fills. The check and the switch are two statements, so on a busy server the loader should pause, or the switch should run in the same transaction as a final check.

**A switch back.** The old vectors are still there, so switching back is the same call with the old model, and is instant. That is what makes the switch safe to try: run Module 7's golden set on the new model, and if the scores per audience drop, switch back while you find out why.

**Retire the old model last.** With two models, an HNSW index over every row holds both, and the model in the `WHERE` clause is one more filter applied after the index is scanned, which [pgvector's README](https://github.com/pgvector/pgvector) warns can return fewer rows (step 1.5). Its advice for a filter on a few values is a partial index: `CREATE INDEX ... USING hnsw (embedding vector_cosine_ops) WHERE (model = 'acme-hash-384-v2')`, one per model. The old model's vectors cost a backfill's worth of time to recreate. Retire them only when nobody will switch back. The active model can never be retired.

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
  Each batch committed on its own, and each batch asks the database what is still missing. A stopped backfill loses
  nothing and repeats nothing.
```

## Hands-on

`main.py` holds `NEW_MODEL` and `SALTS` (which stand-in each model is), the settings table, `load_paragraphs` and `create_council`, which load three public documents with vectors of the first model, and `search_active`, which searches with the active model. Write five functions, and read `test_main.py` first:

- `active_model(conn)` returns the model search uses.
- `coverage(conn, model)` returns the share of current paragraphs with a vector of the model.
- `backfill(conn, model, embed, batch_size, max_batches)` fills in the missing vectors, a batch at a time.
- `switch_model(conn, model)` changes the active model, only at full coverage.
- `retire_model(conn, model)` deletes a model's vectors, never the active model's.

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
