# Deletes and permission changes first

## Concept

Step 4.1 made a new version cheap. But not every change is a new version. The council withdraws a Cabinet paper; a depot notice published by mistake is narrowed to the property service. Those two changes matter more than any new wording, because until they reach the index, search shows people what they may no longer see. If they wait in line behind a slow PDF or a model that times out, every minute is a leak.

This step applies a batch of changes from a connector in the order that keeps people safe: deletes, then permission changes, then content.

## Theory

**Three kinds of step.** Step 3.1's connectors deliver upserts and deletes, and every upsert carries the document's access. Against what the index already holds, one change becomes up to two steps:

- a **delete** of a document the index holds: the document leaves search;
- a **permission change**: the delivered access differs from the stored access;
- a **content change**: the store's revision differs from the one last applied, or the document is withdrawn and has come back.

A change that matches what the index holds is no step at all. Connectors deliver at least once (step 3.1), so a repeated batch must change nothing, and here it does nothing.

**Deletes and permission changes are one statement each.** Withdrawing a document sets its current version to none and records when, in one `UPDATE`; every search since step 1.4 joins on the current version, so the paper is gone the moment the statement commits. A permission change updates the audience and the allowed groups and nothing else, also in one statement. Neither needs the file, a parser or the model, so neither can wait for them. Each commits on its own: a failure later in the batch never undoes them.

**Tombstones.** A withdrawn document keeps its row, its versions and its paragraphs, with `withdrawn_at` set: a *tombstone*, the record that the document existed, what it said and when it left. An answer given last week that cited it can still be checked. Its id is never given to another document. If the council publishes it again, the next content change brings it back. How long tombstones are kept, and when their paragraphs are deleted, is the council's records-retention decision.

**Content last, and alone.** A content change reads the file through the connector, turns it into paragraphs (step 3.4), embeds what changed (step 4.1) and stores the version, in one transaction, with the new title, access and revision. It can fail in many ways: the store times out, the PDF has no text, the model is down. One failed document is recorded and the batch goes on; the index keeps the last good version, and the next sync tries again because the revision still differs. A new document whose content fails never appears in search at all, because its access and its words go in together.

**Why a narrowed audience goes before its content.** A permission change with new words is applied twice over: the access at once, then the content later in the batch. Applying them together would make the narrowing wait for the slowest part of the work. The other order, content first, would leave the old, wider audience on the new words for a while.

**What "within the agreed time" means.** The council agrees a time within which a withdrawn paper or a narrowed audience must be out of search, for example 15 minutes after the change in SharePoint. The index can only meet it if the connector runs often enough and these steps never wait behind content. Step 4.3 puts the work on a queue with deletes and permissions at the front, and step 4.5 measures the lag so the council can see the time is met.

## Check questions

```question
id: order
prompt: A batch holds new words for a policy, a narrowed audience for a depot notice and a withdrawn Cabinet paper. In what order are they applied?
options:
  - In the order the connector delivered them
  - The withdrawn paper, then the narrowed audience, then the new words
  - The new words first, because they are the biggest job
answer: The withdrawn paper, then the narrowed audience, then the new words
explanation: >-
  Deletes and permission changes stop people seeing what they may no longer see. They are quick and need no file or
  model, so nothing should make them wait.
```

```question
id: failure
prompt: The content load of the garden waste policy times out in the middle of the batch. What happens to the depot notice's narrowed audience, applied earlier in the same batch?
options:
  - It is undone with the rest of the batch
  - It stays applied, because each step commits on its own
answer: It stays applied, because each step commits on its own
explanation: >-
  The batch is not one transaction. The policy keeps its last good version, its failure is reported, and the next sync
  tries again.
```

```question
id: tombstone
prompt: Why does a withdrawn paper keep its row and paragraphs as a tombstone instead of being deleted?
options:
  - Because deleting rows is slow in PostgreSQL
  - Because answers that cited it can still be checked, and its id is never reused for another document
answer: Because answers that cited it can still be checked, and its id is never reused for another document
explanation: >-
  Search stops at the current version, so a tombstone is invisible to search. It is a record, kept for as long as the
  council's retention rules say.
```

## Hands-on

`main.py` holds `Stored` and `stored_state`, what the index holds for an item; `store_content`, step 4.1's careful load of a version, given; the invented deliveries `FIRST` and `NEXT` and `load_words`, the connector's content. Write four functions, and read `test_main.py` first:

- `steps_for(change, stored)` returns the steps a change takes.
- `apply_delete(conn, source, source_id, now)` withdraws a document and leaves a tombstone.
- `apply_permissions(conn, source, source_id, access)` changes who may see it.
- `apply_changes(conn, source, changes, load_content, embed, now)` applies a batch: deletes, permissions, then content, recording what failed.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/42   # this step's folder: 42 is step 4.2
python main.py
```

The garden waste policy's content load fails on purpose; compare what a resident finds about the depot before and after.

## Recap and next

Withdrawn papers leave search and narrowed audiences take effect first, each in one statement that nothing later can undo; content follows, one document at a time, and a failure is reported without holding anything back. **Next:** step 4.3 turns this work into a queue in PostgreSQL, so that several workers can share it, retry what fails and set aside what keeps failing.
