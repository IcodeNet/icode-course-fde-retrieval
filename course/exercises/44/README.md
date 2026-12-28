# A queue in PostgreSQL

## Concept

Step 4.2 applies a batch of changes in the right order, in one process, from start to end. At the council that is not enough. A full sync of the policy library brings hundreds of documents, each with a file to read and paragraphs to embed. One process takes hours, a crash in the middle loses track of what was done, and a document whose PDF fails every night is tried again every night, for ever, with nobody told.

This step turns the work into a queue: a table of jobs that several workers share, in step 4.2's order, with retries that wait longer each time and a place for the jobs that keep failing.

## Theory

**A queue is a table.** Each job is a row: its kind (`delete`, `permissions` or `content`), the document, a priority from its kind, its state, the number of attempts, and the time it is due (`run_after`). A team that already runs PostgreSQL does not need a separate message broker for this: the jobs live beside the index, in the same backups, and a job can be queued in the same transaction as the change that makes it. A partial unique index keeps at most one waiting job of each kind per document. A second change while the job waits adds nothing, because the job reads the document as it is when it runs.

**Claiming a job: `FOR UPDATE SKIP LOCKED`.** A worker claims the most urgent job that is due: lowest priority first, so deletes and permission changes jump the queue, then the earliest due, then the oldest. It does so in one statement: an `UPDATE` of the row that a subquery picks with `FOR UPDATE SKIP LOCKED LIMIT 1`. `FOR UPDATE` locks the row it picks, and `SKIP LOCKED` makes a second worker pass over a row another worker has locked, instead of waiting for it or claiming it too (PostgreSQL's [SELECT](https://www.postgresql.org/docs/current/sql-select.html), the locking clause). Skipping gives each worker a view of the table that leaves out other workers' rows, which is wrong for most queries and exactly right for handing out jobs. The claim counts an attempt, and records which worker holds the job and since when.

**Only the holder finishes.** A worker marks its job done, or failed, only if the job is still running and locked by that worker. This matters for the next rule.

**A lease, for workers that die.** A worker that crashes leaves its job "running" for ever. Each claim is a lease: a job running for longer than `LEASE`, here 10 minutes, has lost its worker, and `release_stale` puts it back on the queue. The attempt stays counted, so a document that crashes its worker every time still ends up set aside. A worker that was only slow, and comes back after its job was released and claimed by another worker, cannot mark it done: the job is no longer locked by it. The lease must be longer than any job takes.

**Retry with back-off, then set aside.** A failed job goes back on the queue, due after a wait that doubles: 30 seconds, then 1, 2 and 4 minutes. A failure caused by a busy service usually clears; waiting longer each time stops the queue from hammering it. After five attempts the job is **dead**: set aside, with its last error, for a person to look at. Retrying it for ever would hide the problem and use the model's budget. Course 1 teaches back-off in general in [retries with tenacity](https://github.com/IcodeNet/icode-course-fde-python/blob/main/course/exercises/46/README.md).

**Superseded.** When a job fails, or its lease runs out, while a twin, the same kind for the same document, is already waiting, it becomes **superseded** instead of going back on the queue: the twin does the same work, and the queue never holds two. Two stale twins leave exactly one job waiting.

**What PGlite cannot show.** PGlite serves every connection from one session, one at a time (step 1.1), so it cannot show two workers holding locks at once. The test of two workers runs on a full PostgreSQL server, with `npm run database`, and skips on PGlite with the reason. Every other test runs on PGlite, with time given as an argument so that a retry due in four minutes is tested now.

## Check questions

```question
id: skip-locked
prompt: Two workers ask for a job at the same moment. The first has locked the most urgent job. What does the second get with SKIP LOCKED?
options:
  - The same job, a moment later
  - It waits until the first worker's transaction ends
  - The next job that nobody has locked
answer: The next job that nobody has locked
explanation: >-
  SKIP LOCKED passes over rows locked by others. Each worker gets its own job, and neither waits for the other.
```

```question
id: why-dead
prompt: A scanned PDF fails every time it is read. Why is its job set aside after five attempts instead of retried for ever?
options:
  - Because PostgreSQL limits how often a row can change
  - Because a failure that repeats needs a person, and retrying hides it and wastes the work of the queue
answer: Because a failure that repeats needs a person, and retrying hides it and wastes the work of the queue
explanation: >-
  A dead job is a message to someone: here, that the paper needs OCR. Step 4.5 counts dead jobs so that they are seen.
```

```question
id: lease
prompt: A worker claims a content job and then its machine is switched off. What happens to the job?
options:
  - It stays running for ever
  - After the lease runs out, release_stale puts it back on the queue, with the attempt counted
answer: After the lease runs out, release_stale puts it back on the queue, with the attempt counted
explanation: >-
  The lease turns "running" into "running, and someone is still working on it". Counting the attempt means a job that
  kills its worker every time is still set aside in the end.
```

## Hands-on

`main.py` holds the table (`QUEUE_SQL`), the settings `PRIORITY`, `MAX_ATTEMPTS`, `BACKOFF` and `LEASE`, `Job`, and `run_worker`, a worker loop that uses your functions. Write five functions, and read `test_main.py` first:

- `enqueue(conn, kind, document_id, now)` queues a job unless its twin is waiting.
- `claim(conn, worker, now)` claims the most urgent job that is due, with `SKIP LOCKED`.
- `finish(conn, job, worker)` marks a job done, if this worker holds it.
- `fail(conn, job, worker, error, now)` records a failure: queued again after a wait, dead, or superseded.
- `release_stale(conn, now)` puts the jobs of lost workers back on the queue.

Press **Run tests**. Red at the start is normal. One test, two workers at once, skips on PGlite; with `npm run database` running and `COURSE_DATABASE_URL` set, it runs.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/44   # this step's folder: 44 is step 4.3
python main.py
```

A content job fails every time; watch it wait longer each time and end up dead, while the delete and the permission change run first.

## Recap and next

The work of keeping the index fresh is now a queue in the database: urgent jobs first, each job claimed by one worker, failures retried with growing waits, lost workers' jobs given back, and repeated failures set aside for a person. **Next:** step 4.4 changes the embedding model itself, without taking search down.
