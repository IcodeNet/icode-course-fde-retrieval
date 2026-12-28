# A connector contract

## Concept

Module 2 decided who may see what, and kept it in every query. But every document and every group in it was typed in by the course. At the council, documents live in other systems: policies in SharePoint, committee papers in the committee management system, and a few forms in a shared folder. Each system says in its own way what changed and who may see an item. Someone has to bring the documents into the index, with their permissions, and keep doing it as the documents change.

That is the job of a connector, and this module builds three of them. This step comes first because three connectors written three ways give three sets of bugs. So we write down, once, what every connector must deliver, and test each connector against it.

## Theory

**A connector** reads one store of documents and delivers them in the course's own terms. Whatever the store, it delivers three things:

- **changes since a cursor**: the items that are new or different (an *upsert*, short for "update or insert") and the items that are gone (a *delete*);
- **the content** of an item, its bytes as they are now;
- **who may see each item**, in step 0.1's terms: an audience, and for "restricted", the allowed groups. A connector never delivers a document without them.

`connector.py` (given, the same in every step of this module) writes this down as a [`Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol): a class that lists the methods a connector must have. Any class with those methods is a `Connector`, without inheriting from anything, and mypy checks it. Course 2 does the same for model providers in [an interface of our own](https://github.com/IcodeNet/icode-course-fde-models/blob/main/course/exercises/70/README.md).

**The cursor.** A cursor is a bookmark that the store gives out with each page of changes. The caller keeps it and gives it back next time, to ask "what changed since then?". Asking with no cursor starts a *full sync*: every item, as if all were new. Three rules follow, and the rest of the course relies on them:

- **A cursor is opaque.** The caller stores it and never reads it or builds one. Microsoft Graph's cursor is a URL (step 3.2); the folder connector's is the folder's whole state.
- **Changes can come twice.** If the indexer crashes after reading a page and before saving the new cursor, it asks again with the old one, and gets the same changes. So loading a change twice must do no harm. Step 1.3's loader already returns "unchanged" for a version it has. That is *at-least-once* delivery: nothing is lost, and repeats are expected.
- **A cursor can expire.** A store that cannot answer from an old cursor says so, and the caller starts a full sync. Here that is the `ResyncRequired` exception. Microsoft Graph answers `410 Gone` (step 3.2).

**Two rules for the code that uses a connector.** The contract leaves two gaps, and the code that loads the index must close them:

- **Content is fetched later than the change.** `content(source_id)` gives the bytes as they are when it is called, not as they were when the change was listed. If a document is replaced and narrowed in between, the index could store the new words under the old, wider audience. So the index fetches the content and then asks for the item's current access and revision before it stores anything, and stores nothing when they differ from the change it is applying: the next sync brings the newer change. That check is made after the bytes were read, in a second request, so it narrows the gap but does not close it: an item replaced and then put back between the two requests passes the check with the wrong bytes. To close it, the bytes and their revision must come from one read: a store whose API returns the content together with the version it belongs to, or, for this folder, a revision worked out again from the bytes and the metadata actually read, since the revision is a hash of both. This course's connectors keep the two requests, and step 4.2 states the same limit.
- **Apply and checkpoint together.** If the index applies a change, then crashes before it saves the new cursor, the retry starts from the old cursor. When the store has meanwhile changed back, the retry may bring nothing, and a wider audience applied before the crash would stay. So the changes and the cursor that follows them are saved in one transaction, beside the index; and when that cannot be certain, the index runs a full sync and compares it with what it holds.

**Permissions travel with every upsert.** A change of permission alone is a change: the document's `revision`, the store's marker of its state, changes, and the connector delivers it again with its new access. [Module 4](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/docs/course-plan.md) applies permission changes before content changes, because a narrowed audience that waits behind a queue of edits is a leak.

**The folder connector.** The simplest store is a folder: `POL-WST-002.txt` holds a document's text, and `POL-WST-002.json` its title, audience and allowed groups. A folder cannot say what changed, so the connector works it out. It reads every document once, a *snapshot*, and each document's revision is the SHA-256 of its text and metadata together. Its cursor holds the revisions of the last snapshot and a short name for the folder that gave it out, so that a cursor from another folder is refused. The changes are the difference between the revisions in the cursor and the snapshot now. The upserts and the new cursor both come from the same read: reading a file twice, once for the cursor and once for the upsert, could deliver one state of a file and remember another. A text file without its metadata file is never delivered: with no metadata nobody knows who may see it, so it stays out (deny by default). A metadata file that is not valid, an audience of "everyone" or broken JSON, is treated the same way: its document is left out, so a cursor that had it reports it as deleted, `invalid_metadata` lists it for the records manager, and every other document still syncs. The cursor grows with the folder. That is fine for a few hundred files; a store with millions of items keeps the state itself and hands out a short cursor, as Graph does.

**Contract tests.** A contract test is one test that every implementation must pass. Course 2 runs the [same tests against every adapter](https://github.com/IcodeNet/icode-course-fde-models/blob/main/course/exercises/72/README.md). Here `contract_problems` runs any connector through six checks, against a store that does not change while it runs:

1. a full sync ends, within a number of pages;
2. each change carries its own document;
3. the content of every item whose last change is an upsert can be read and is not empty;
4. the last cursor gives no changes again;
5. a second full sync ends too, and gives the same documents;
6. a cursor from elsewhere raises `ResyncRequired`, rather than quietly returning everything or crashing.

It returns the problems as sentences that name the item by its source id, and an empty list when the connector keeps the contract. The same source id can appear twice in one sync, as Graph's delta feed allows; the last occurrence counts, so an item upserted and then deleted is not read, and the content is checked once per id.

## Check questions

```question
id: why-contract
prompt: Why write one contract for connectors to SharePoint, the committee system and a folder, rather than three loaders?
options:
  - Because the stores all work the same way
  - Because the code that loads the index can then trust one shape of change, and one set of tests checks every connector
answer: Because the code that loads the index can then trust one shape of change, and one set of tests checks every connector
explanation: >-
  The stores differ in every detail. The contract hides the differences behind one shape, so that the loader, the
  freshness job and the tests are written once.
```

```question
id: at-least-once
prompt: The indexer reads a page of changes, crashes before it saves the new cursor, and starts again with the old cursor. What must be true for nothing to go wrong?
options:
  - The store must never give the same change twice
  - Loading the same change twice must do no harm
answer: Loading the same change twice must do no harm
explanation: >-
  Delivery is at least once: a repeat is normal after a crash. Step 1.3's loader returns "unchanged" for a version it
  already has, so a repeated change does nothing.
```

```question
id: no-metadata
prompt: A file "CAB-2026-PROP-001.txt" appears in the folder with no metadata file. What does the folder connector do?
options:
  - It delivers it as public, because it has no restrictions
  - It does not deliver it, because nobody knows who may see it
answer: It does not deliver it, because nobody knows who may see it
explanation: >-
  Missing permissions are not "no restrictions". Deny by default, as in step 0.1: a document goes into the index only
  with the access that says who may see it.
```

```question
id: foreign-cursor
prompt: Why must a connector refuse a cursor it did not give out, instead of treating it as "start from the beginning"?
answer: >-
  Because the caller then knows its saved state is not what it thought, and runs a full sync that it compares with the
  index, including deletes. Quietly returning everything looks like a normal page of changes: nothing tells the caller
  to look for documents that have gone.
explanation: >-
  ResyncRequired is a signal to the caller. Graph's 410 Gone is the same signal, with instructions to compare the full
  sync with local state.
```

## Hands-on

`main.py` holds `read_document`, which reads one document and its metadata; `encode_cursor` and `decode_cursor`; `FolderConnector`, which offers the contract through your functions; and `write_example`, which writes an invented document. `connector.py` holds the contract. Write three functions, and read `test_main.py` first:

- `snapshot(folder)` reads each text file that has its metadata, once, and returns the documents by source id.
- `changes_since(folder, cursor)` returns one page: upserts for what is new or different, deletes for what is gone, and the new cursor.
- `contract_problems(connector)` runs the six checks and returns what it finds.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/30   # this step's folder: 30 is step 3.1
python main.py
```

It syncs a small folder, changes a document's permissions, deletes another, syncs again from the cursor, and checks the folder connector against the contract.

## Recap and next

Every connector now delivers the same thing: changes since a cursor, each upsert with who may see it, and content on request, and one function checks that it does. **Next:** step 3.2 connects to SharePoint through Microsoft Graph, where the store pages its changes, throttles its callers and keeps permissions in its own terms.
