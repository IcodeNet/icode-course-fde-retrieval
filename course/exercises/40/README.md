# What changed

## Concept

Module 3's connectors deliver changes: a new version of the housing allocations policy, a narrowed audience, a withdrawn paper. Module 1's loader stores a version whole, and step 1.4 embeds every paragraph of it. Most new versions change a sentence or two. Embedding every paragraph again costs time on the council's laptop and money with a paid model, and the cost grows with every document in the library, not with what changed.

This module applies the connectors' changes and keeps the index current. It starts with the cheapest win: re-embed only the paragraphs whose words changed.

## Theory

**A hash of every paragraph.** A hash is a short fingerprint of some bytes: the same bytes always give the same hash, and any change gives a different one. `body_hash` is the SHA-256 of a paragraph's words, with white space made single spaces first, so that a reflowed line is not a change. The `passages` table of this module keeps it beside each paragraph, with the paragraph's place in the reading order, which step 3.4's anchors no longer follow. `store.py`, given and the same in every step of this module, holds the tables.

**Reuse needs the same anchor and the same hash.** Step 3.4 keeps a paragraph's anchor while its words stay the same. So a paragraph of the new version whose anchor and hash match one in the current version is word for word the same paragraph, and its vector is still right: the model would give the same vector again. The plan compares the new version with the current one:

- same anchor, same hash, and a vector for the model: **reuse**, by copying the vector in SQL (`INSERT ... SELECT`), without the model;
- anything else: **embed**, new paragraphs and changed ones alike.

A vector belongs to one model, so the plan only reuses vectors of the model in use (`MODEL`). Step 4.4 brings in a second model.

**The plan is made inside the transaction too.** On the council's server another process can store a version of the same document at the same moment. A plan made before the transaction could compare with one version and copy from another, and silently copy fewer vectors than it planned. Two writers inside their own transactions can still interleave, and pair one version's words with another's vectors, so the transaction's first statement locks the document's row (`SELECT ... FOR UPDATE`): the second writer waits until the first commits. PGlite serves one session at a time and cannot show the wait, so one test checks offline that the lock is the first statement, before `plan_version` runs. The test of two writers runs on a full PostgreSQL server (`npm run database`) and skips, with the reason, on PGlite: while the first writer holds the row, the second never reaches `plan_version`; once the first commits, the second plans against the first one's version, stores the next, and every stored paragraph's hash and vector are those of its own words.

**One call to the model, inside the transaction.** The texts to embed go to the model in one call, as a batch, which is how embedding APIs are cheapest and fastest. The call happens inside the transaction that stores the version, so a model that times out leaves nothing behind: the current version stays current and searchable, and the next run tries again. On the council's server, with a slow or rate-limited model, the same rule holds with a queue in front of it, which step 4.3 builds: a transaction should not wait minutes on a network call while it holds locks. Course 2 covers the limits of a model call in [one deadline for the whole answer](https://github.com/IcodeNet/icode-course-fde-models/blob/main/course/exercises/54/README.md).

**What it saves.** For the housing policy's second version, three of five paragraphs keep their vectors and two go to the model. Across a library where a few documents change each day, the model sees a few dozen paragraphs a day instead of the whole library, and an index rebuilt from scratch becomes a rare event: a new model (step 4.4), never a new version. The RAG course's lesson on documents that change is still to build; [the RAG course](https://github.com/IcodeNet/icode-course-rag-search) gives the embedding basics.

## Check questions

```question
id: why-hash
prompt: Why does body_hash normalise the white space before hashing?
options:
  - Because SHA-256 cannot hash tabs
  - Because a paragraph that is only reflowed has the same words, and the same vector, so it is not a change
answer: Because a paragraph that is only reflowed has the same words, and the same vector, so it is not a change
explanation: >-
  The stored text is normalised too, so the words the model sees are the same. Counting spacing as a change would
  re-embed paragraphs for nothing.
```

```question
id: same-anchor-new-words
prompt: Paragraph p1 keeps its anchor in version 2, but its hash is different. What does the plan do?
options:
  - Reuses its vector, because the anchor is the same
  - Embeds it again, because its words changed
answer: Embeds it again, because its words changed
explanation: >-
  Reuse needs both: the anchor says which paragraph, the hash says it has the same words. A vector of the old words
  would find the paragraph for questions it no longer answers.
```

```question
id: model-fails
prompt: The embedding model times out while version 2 is stored. What can a resident search afterwards?
options:
  - Version 1, as before
  - Version 2, without vectors for its changed paragraphs
  - Nothing, until the model answers
answer: Version 1, as before
explanation: >-
  The version, its passages and its vectors are stored in one transaction, and the model's error undoes it. The
  current version only moves when the new one is whole.
```

## Hands-on

`main.py` holds `normalise`, the two versions of the housing policy (`VERSION_1`, `VERSION_2`, anchored as step 3.4 anchors them) and the shapes `Plan` and `Stored`. `store.py` holds the tables, `add_document`, the stand-in model `Embedder`, which records every text it is asked to embed, and `search`. Write three functions, and read `test_main.py` first:

- `body_hash(text)` returns the SHA-256 of the normalised words.
- `plan_version(conn, document_id, passages)` says which paragraphs reuse a vector and which to embed.
- `store_version(conn, document_id, published_on, passages, embed)` stores the version in one transaction, calling the model once with only what changed.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/40   # this step's folder: 40 is step 4.1
python main.py
```

It stores both versions and shows how many paragraphs went to the model.

## Recap and next

A new version costs only its changed paragraphs: the rest keep their vectors, copied in SQL, and a failed model call leaves the index as it was. **Next:** step 4.2 deals with the changes that matter more than new words: deletes and narrowed permissions, which must not wait behind them.
