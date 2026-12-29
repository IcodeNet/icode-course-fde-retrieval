# Deletes and permission changes first

## Concept

Step 4.1 made a new version cheap. But not every change is a new version. The council withdraws a Cabinet paper; a depot notice published by mistake is narrowed to the property service. Those changes matter more than any new wording, because until they reach the index, search shows people what they may no longer see. If they wait in line behind a slow PDF or a model that times out, every minute is a leak.

This step applies each page of changes from a connector in the order that keeps people safe, and makes sure that no change is ever lost: not when the content fails, not when the index crashes, and not when the store's cursor expires.

## Theory

**The last change of each item counts.** Step 3.1's contract allows one item to appear twice in a sync, and the last occurrence counts. So the batch is first reduced to the last change of each source id: an upsert followed by a delete is a delete, and two upserts are the later one. Without that, the delete would run first and the earlier upsert would bring the paper back.

**Three kinds of step.** Against what the index holds, each change becomes up to two steps:

- a **delete** of a document the index holds: the document leaves search;
- a **narrowing**: the delivered access lets in only people who could already see the document. Public to officers, officers to restricted, or a restricted paper with fewer allowed groups;
- a **content change**: the store's revision differs from the one last applied, the document is withdrawn and has come back, or the access *widens*.

A change can also go *sideways*: a paper moved from the policy team (`team:policy`) to the finance team (`team:finance`) takes some people away and adds others. It is both. The part that takes people away goes first, as `common_access`: only the groups both the old and the new access let in, here none, so nobody may see it. The finance team gets it with its words. A narrowing is the case where the common access is the new access.

**Only what takes people away jumps the queue; a widening goes in with the words it is for.** A narrowing is safe to apply on its own, at once: it can only take people away. A widening is not. When a restricted Cabinet paper is replaced by a redacted public version, the new access is for the new words. Applied first, it would make the old, unredacted words public until the new ones arrive, and for ever if they never do. So a widened or sideways access goes in with its content, in one transaction, and if the content fails, the old access stays.

**Each page is recorded with its cursor, in one transaction.** Deletes, narrowings and the content changes still owed are written together with the store's cursor, in `sync_state`. Either all of it is saved or none of it is: if the index crashes in the middle, it asks again from the old cursor, and step 3.1's at-least-once delivery brings the same changes. Step 3.1 asks for exactly this: the changes and the cursor that follows them are saved together.

**Content is owed until it succeeds.** A content change is recorded in `pending_content`, and done afterwards, one document at a time, each in its own transaction that also takes it off the list. A load that times out stays owed. The next run tries it again, whatever the connector delivers then: with the cursor saved, a folder or Graph connector would never deliver that change again, so it must not depend on being delivered twice. The index keeps the last good version meanwhile. Two rules keep what is owed from doing harm later:

- **The latest delivered state wins.** When a later page delivers the same item again, what is owed is replaced by the new change, or forgotten when the index already holds what the store now reports. So a widening that failed, followed by the store reverting the paper to restricted, is never installed afterwards. A delete forgets what is owed for its item, whether or not the index ever held the item.
- **The words must be the words of the change.** A connector such as step 3.1's returns an item's content as it is *now*, which can be newer than the change being applied: newer, restricted words installed under the change's older, wider access would leak them. So the loader returns the revision and the access it actually read, and the content is stored only when both are the change's; otherwise it stays owed until the next page brings the newer change. That holds only if the loader reads them together with the bytes: a connector that reads the bytes in one request and the revision and access in another leaves a gap between the two, as step 3.1 explains, and only a single read closes it.
- **One call at a time for each source, and the latest acceptance wins.** Words take time to load, and a second worker can run apply_changes for the same store meanwhile: it can accept a withdrawal, or a newer delivery of the same item. Two things together stop the slower load from undoing that. Every transaction that reads or clears what is owed for a source starts with the source's lock, `pg_advisory_xact_lock(hashtext(source))` (the given `lock_source`). `hashtext` turns the source's name into a whole number, the same number every time for the same name, and `pg_advisory_xact_lock` takes a lock on that number, which PostgreSQL holds until the transaction ends. The lock means nothing to PostgreSQL itself; it works because every such transaction asks for it, so those transactions for one source take turns. And each owed row gets a new random token whenever it is written: `store_content`, under that lock and the document's row lock, publishes only if the row it loaded from is still there with the same revision and token. A withdrawal accepted while the words loaded has deleted the row, and a newer delivery has replaced its token, so the slower load stores nothing, reports "withdrawn or replaced while its words loaded", and whatever came later stands. The plan of a page, what is stored for each item and so which steps it needs, is made under that lock too: a plan made before it could miss a document that another call published meanwhile, and then forget what was owed without withdrawing what was published. The words are loaded, and the changed paragraphs sent to the model, outside any transaction, so no lock is held while the store or the model answers, and a slow model never holds up a delete or a permission change. Only then does `store_content` take the locks, check the token and the current version again, and publish. PGlite serves one session at a time, so the tests play the second worker inside the loader, and check that every such transaction takes the lock first.

Step 4.3 turns this list into a queue with retries and a limit.

**A full sync withdraws what it does not list.** When a cursor has expired, the connector raises `ResyncRequired` and the caller runs a full sync, `changes(None)`. A full sync lists what exists, so a paper deleted while the cursor was unusable is simply missing from it. A full sync can take several pages, so the caller gathers the source ids of every page and passes them, as `full_present`, with the last one. It passes no cursor with the pages before the last, and the last page's cursor with `full_present`: if the sync stops in the middle, the saved cursor is still the old, expired one, the connector answers it with `ResyncRequired` again, and the full sync starts over, so no withdrawal is ever skipped. On the last page, every document of that store that the index holds and the full sync does not list is then withdrawn, and anything owed for such an item is forgotten, in the same transaction as that last page. Passing only one page's ids would withdraw the documents of all the other pages. That is the "compared with the index, deletes included" that Module 3 promises. A full sync on a schedule, each night, is also the safety net for changes the feed does not promise to deliver, such as a permission change on a SharePoint folder (step 3.2).

**Tombstones.** A withdrawn document keeps its row, its versions and its paragraphs, with `withdrawn_at` set: a *tombstone*, the record that the document existed, what it said and when it left. An answer given last week that cited it can still be checked. Its id is never given to another document. How long tombstones are kept is the council's records-retention decision.

**What "within the agreed time" means.** The council agrees a time within which a withdrawn paper or a narrowed audience must be out of search: for the SharePoint library, for example, 15 minutes after the change. The index can only meet it if the connector runs often enough and these steps never wait behind content. Step 4.3 puts the work on a queue with urgent jobs at the front, and step 4.5 measures the delay, and alerts on what is still waiting.

**One document id, one store.** The index keys documents by their id, so two stores that give the same id would overwrite each other's title, audience and words. `store_content` makes the check part of the insert that publishes: `ON CONFLICT (id) DO UPDATE ... WHERE` the existing row's store and item are this one's, `RETURNING id`. When another store's item has the id, no row comes back and `store_content` refuses with the named error `DocumentIdTaken`. A check before the insert would not do: two stores that publish the same new id at the same moment would both find no row, and the second would then overwrite the first. With the check in the insert, the second waits for the first to commit, and is then refused. The owner is also checked under the row lock, read just after the current version's hashes (a new id has no row to lock yet, and the later read sees whoever published it meanwhile), so an id that another store published while these words were with the model is reported as taken, not as a replaced change: the change is reported as failed, stays owed, and needs a person, because only the council can say which store's id is wrong.

**What this design does not cover.** The locks and checks above make one store's changes safe against each other, and keep two stores from sharing an id. They do not order the writes of different stores to related documents, for example a committee paper and the policy it amends, delivered by two connectors at once; they do not stop an operator who runs a connector by hand with an old cursor; and the content check is only as good as a connector that reads the bytes, the revision and the access in one read (step 3.1): with a connector that does not, the wrong words, once stored, stay in search under the access they were stored with until the item changes again, and no alert can see that, because nothing in the index looks wrong. A production team writes these down as operating rules, and chooses connectors that read in one request, rather than adding more locks.

## Check questions

```question
id: order
prompt: A page holds new words for a policy, a narrowed audience for a depot notice and a withdrawn Cabinet paper. In what order are they applied?
options:
  - In the order the connector delivered them
  - The withdrawn paper, then the narrowed audience, then the new words
  - The new words first, because they are the biggest job
answer: The withdrawn paper, then the narrowed audience, then the new words
explanation: >-
  Deletes and narrowings stop people seeing what they may no longer see. They are quick and need no file or model, so
  nothing should make them wait.
```

```question
id: widening
prompt: A restricted Cabinet paper is replaced by a redacted version for the public, and the load of the new file times out. What does a resident see?
options:
  - The old, unredacted paper, because its audience is public now
  - Nothing of the paper, because the wider audience goes in only with the new words
answer: Nothing of the paper, because the wider audience goes in only with the new words
explanation: >-
  A widening is for the words it comes with. Applied ahead of them, it would publish the old words. Only a narrowing
  is safe to apply on its own.
```

```question
id: retry
prompt: The garden waste policy's content load fails. The cursor of that page is saved. Why is the policy still updated later?
options:
  - Because the connector will deliver the same change again
  - Because the content change was recorded as owed with the page, and every run does what is owed first
answer: Because the content change was recorded as owed with the page, and every run does what is owed first
explanation: >-
  Once the cursor moves on, the connector will not deliver that change again. The index keeps its own list of what it
  still owes.
```

```question
id: full-sync
prompt: The SharePoint delta link expired while a policy was deleted. The full sync that follows does not list it. What happens to the policy in the index?
options:
  - Nothing, because the full sync brought no delete
  - It is withdrawn, because a full sync lists what exists and the index withdraws what it leaves out
answer: It is withdrawn, because a full sync lists what exists and the index withdraws what it leaves out
explanation: >-
  A full sync has no deletes in it. Comparing it with the index is the only way to find what was deleted while the
  cursor could not be used.
```

## Hands-on

`main.py` holds the tables `sync_state` and `pending_content` (`create_sync_tables`), `Stored` and `stored_state`, what the index holds for an item; `store_content`, step 4.1's careful load of a version, given; `saved_cursor` and `save_cursor`; `lock_source` and `new_token`; `DocumentIdTaken`; `Fetched`, what a content load brings; `apply_delete`, `apply_permissions`, `forget_pending` and `withdraw_missing`; and the invented deliveries `FIRST` and `NEXT` with `load_words`, the connector's content. Write four functions, and read `test_main.py` first:

- `coalesce(changes)` keeps the last change of each item.
- `narrows(old, new)` says whether a change of access only takes people away.
- `steps_for(change, stored)` returns the steps a change takes.
- `apply_changes(conn, source, changes, load_content, embed, now, cursor, full_present)` records the page and its cursor in one transaction, then does the content owed, storing only words of the change's own revision.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/42   # this step's folder: 42 is step 4.2
python main.py
```

The garden waste policy's content load fails on purpose; watch the next run, with no new changes delivered, bring it up to date.

## Recap and next

Withdrawn papers leave search and narrowed audiences take effect first; a widened audience waits for its words; each page is saved with its cursor; content is owed until it succeeds; and a full sync withdraws what the store no longer has. **Next:** step 4.3 turns the owed work into a queue in PostgreSQL, so that several workers can share it, retry what fails and set aside what keeps failing.
