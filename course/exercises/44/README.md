# A queue in PostgreSQL

## Concept

Step 4.2 applies each page of changes in the right order and keeps a list of the content it still owes, worked through by one process. At the council that is not enough. A full sync of the policy library brings hundreds of documents, each with a file to read and paragraphs to embed. One process takes hours, a crash in the middle loses track of what was done, and a document whose PDF fails every night is tried again every night, for ever, with nobody told.

This step turns the owed work into a queue: a table of jobs that several workers share, in step 4.2's order, with retries that wait longer each time and a place for the jobs that keep failing. The jobs of a page are queued in the same transaction as its cursor, as step 4.2 records its owed content.

## Theory

**A queue is a table.** Each job is a row: its kind (`delete`, `permissions` or `content`), the document, a priority from its kind, its state, the number of attempts, the time it is due (`run_after`), and the time it was first queued (`queued_at`), which retries never move, so step 4.5 can see how long an urgent job has waited. A team that already runs PostgreSQL does not need a separate message broker for this: the jobs live beside the index, in the same backups, and a job can be queued in the same transaction as the change that makes it. A partial unique index keeps at most one waiting job of each kind per document. A second change while the job waits adds nothing, because the job reads the document as it is when it runs.

**Claiming a job: `FOR UPDATE SKIP LOCKED`.** A worker claims the most urgent job that is due: lowest priority first, so deletes and permission changes jump the queue, then the earliest due, then the oldest. It does so in one statement: an `UPDATE` of the row that a subquery picks with `FOR UPDATE SKIP LOCKED LIMIT 1`. `FOR UPDATE` locks the row it picks, and `SKIP LOCKED` makes a second worker pass over a row another worker has locked, instead of waiting for it or claiming it too (PostgreSQL's [SELECT](https://www.postgresql.org/docs/current/sql-select.html), the locking clause). Skipping gives each worker a view of the table that leaves out other workers' rows, which is wrong for most queries and exactly right for handing out jobs. The claim counts an attempt, and records which worker holds the job and since when.

**Priority decides who starts first, not who finishes first.** A delete claimed second can still finish after a content job claimed first, if that content job is quick and the delete's worker is slow. The order of claims is all a queue can promise; step 4.5 measures how long urgent jobs really take.

**Only the holder finishes.** Each claim gets a new random *claim token*, and a worker marks its job done, or failed, only if the job still carries that token. A worker's name is not enough: a worker restarted under the same name could finish a claim that was given out again in the meantime. This protects the queue's bookkeeping, not the index: a worker whose lease ran out may already have written to the index before it learns it lost the claim, and two jobs for one document can run at once (a change can queue a job while the last one runs). So a handler re-reads the document when it starts, writes inside one transaction that locks the document row (`SELECT ... FOR UPDATE` on `documents`), and refuses to write over a revision newer than its own.

**A lease, for workers that die.** A worker that crashes leaves its job "running" for ever. Each claim is a lease: a job running for longer than `LEASE`, here 10 minutes, has lost its worker, and `release_stale` puts it back on the queue. The attempt stays counted, and a job that has used all its attempts this way is set aside as dead by `release_stale` itself, because a worker that crashes never gets to record the failure. A worker that was only slow, and comes back after its job was released and claimed by another worker, cannot mark it done: the job is no longer locked by it. Two reapers can run at once on a busy server, so `release_stale` releases only the claims it read as stale, matched by their claim token, and skips a row another session holds (`FOR UPDATE SKIP LOCKED`): it never takes back a claim made a moment ago. The lease must be longer than any job takes.

**Retry with back-off, then set aside.** A failed job goes back on the queue, due after a wait that doubles: 30 seconds, then 1, 2 and 4 minutes, counted from the moment it failed. When it is given a `clock`, the given `run_worker` reads it at each failure, not once when it starts; without one, as in the tests, it uses the fixed `now` it was called with, and a worker in production passes its clock. A failure caused by a busy service usually clears; waiting longer each time stops the queue from hammering it. After five attempts the job is **dead**: set aside, with its last error, for a person to look at. Retrying it for ever would hide the problem and use the model's budget. Course 1 teaches back-off in general in [retries with tenacity](https://github.com/IcodeNet/icode-course-fde-python/blob/main/course/exercises/46/README.md).

**Superseded.** When a job fails, or its lease runs out, while a twin, a job of the same source and kind for the same document, is already waiting, it becomes **superseded** instead of going back on the queue: the twin does the same work, and the queue never holds two. Two stale twins leave exactly one job waiting. A waiting job of another kind is no twin: a failed delete is never superseded by a waiting content job. On a busy server, another session can queue a twin in the instant between the update checking for one and putting its own job back; the unique index then refuses the update with a unique-violation error. So `fail` and `release_stale` run their update through the given `with_twin_retry`: it runs the update inside a *savepoint* (a point inside a transaction that can be rolled back to without losing the rest, `with conn.transaction():` in psycopg), and on that error rolls back to it and runs the update once more. The second run is a new statement, so it sees the twin, which is committed by then, and marks the job superseded. A test with a stand-in connection checks the retry offline; the race itself is tested on a full server, for `fail` and for `release_stale`, and skips on PGlite, which serves one session at a time.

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

`main.py` holds the table (`QUEUE_SQL`), the settings `PRIORITY`, `MAX_ATTEMPTS`, `BACKOFF` and `LEASE`, `Job`, `new_token`, `with_twin_retry`, and `run_worker`, a worker loop that uses your functions. Write five functions, and read `test_main.py` first:

- `enqueue(conn, kind, document_id, now, source)` queues a job unless its twin is waiting.
- `claim(conn, worker, now)` claims the most urgent job that is due, with `SKIP LOCKED`, and returns it with its source, kind and document id.
- `finish(conn, job, worker)` marks a job done, if this claim still holds it.
- `fail(conn, job, worker, error, now)` records a failure, if this claim still holds it: queued again after a wait, dead, or superseded.
- `release_stale(conn, now)` gives lost workers' jobs back, or sets them aside after their last attempt.

Press **Run tests**. Red at the start is normal. Three tests, two workers at once and a twin queued while `fail` or `release_stale` runs, skip on PGlite; with `npm run database` running and `COURSE_DATABASE_URL` set, they run.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/44   # this step's folder: 44 is step 4.3
python main.py
```

A content job fails every time; watch it wait longer each time and end up dead, while the delete and the permission change run first.

## Recap and next

The work of keeping the index fresh is now a queue in the database: urgent jobs first, each job claimed by one worker, failures retried with growing waits, lost workers' jobs given back, and repeated failures set aside for a person. **Next:** step 4.4 changes the embedding model itself, without taking search down.
