"""Step 4.3: a queue in PostgreSQL. Workers claim jobs with FOR UPDATE SKIP LOCKED, retry with back-off, and set
aside what keeps failing.

Run it with `python main.py`: it queues a batch of changes, runs one worker over them with a content job that fails
every time, and shows each job's state.
"""

import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import psycopg
from database import Connection, fresh_schema, pglite
from pydantic import BaseModel, ConfigDict

QUEUE_SQL = """
CREATE TABLE jobs (
    id bigserial PRIMARY KEY,
    -- The store the change came from, as in step 4.2's sync_state.
    source text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('delete', 'permissions', 'content')),
    document_id text NOT NULL,
    priority integer NOT NULL,
    state text NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'running', 'done', 'dead', 'superseded')),
    attempts integer NOT NULL DEFAULT 0,
    run_after timestamptz NOT NULL,
    -- When the change was first queued. Retries do not move it, so step 4.5 can see how long an urgent job has waited.
    queued_at timestamptz NOT NULL,
    locked_by text,
    locked_at timestamptz,
    -- A new random value for every claim: only the holder of this claim may finish or fail the job.
    claim_token text,
    last_error text
);
-- At most one waiting job of each kind per document of a source: a second change to the same document while its job
-- waits adds nothing, because the job reads the document as it is when it runs.
CREATE UNIQUE INDEX one_waiting_job ON jobs (source, kind, document_id) WHERE state = 'queued';
"""
# Step 4.2's order, as the queue's priority: lower runs first.
PRIORITY = {"delete": 0, "permissions": 1, "content": 2}
MAX_ATTEMPTS = 5
# The wait after the n-th failed attempt is BACKOFF * 2 ** (n - 1): 30 seconds, 1, 2 and 4 minutes.
BACKOFF = timedelta(seconds=30)
# A job running for longer than this has lost its worker (the worker crashed or was stopped), and goes back to the
# queue. It must be longer than any job takes.
LEASE = timedelta(minutes=10)


class Job(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: int
    # The store the change came from: two stores can hold items with the same id, and a handler needs both to find
    # the item.
    source: str
    kind: str
    document_id: str
    attempts: int
    token: str


Handler = Callable[[Job], None]


def create_queue(conn: Connection) -> None:
    """Create the jobs table. Given."""
    conn.execute(QUEUE_SQL)


def enqueue(conn: Connection, kind: str, document_id: str, now: datetime, source: str = "folder") -> bool:
    """Queue a job from `source` to run from `now`, with the priority of its kind, queued at `now`. Return True when a
    job was added, False when the same kind of job for the same document of the same source is already waiting
    (`ON CONFLICT ... DO NOTHING`, on the partial index). An unknown kind raises KeyError."""
    row = conn.execute(
        "INSERT INTO jobs (source, kind, document_id, priority, run_after, queued_at) "
        "VALUES (%s, %s, %s, %s, %s, %s) "
        "ON CONFLICT (source, kind, document_id) WHERE state = 'queued' DO NOTHING RETURNING id",
        (source, kind, document_id, PRIORITY[kind], now, now),
    ).fetchone()
    return row is not None


def with_twin_retry(conn: Connection, statement: str, params: dict[str, object]) -> list[tuple[object, ...]]:
    """Run an UPDATE that may put a job back on the queue, in a savepoint (`with conn.transaction():`), and return its
    rows. Given. If a twin was queued by another session at the same instant, after the UPDATE checked for one, the
    unique index refuses the update with UniqueViolation: the savepoint is rolled back and the UPDATE runs once more,
    with a fresh look at the table, which now sees the twin."""
    for attempt in (1, 2):
        try:
            with conn.transaction():
                return list(conn.execute(statement, params).fetchall())
        except psycopg.errors.UniqueViolation:
            if attempt == 2:
                raise
    return []


def new_token() -> str:
    """A claim token: 16 random hex digits. Given. A worker's name is not enough, because a restarted worker can come
    back with the same name and find its old claim given to someone else."""
    return secrets.token_hex(8)


def claim(conn: Connection, worker: str, now: datetime) -> Job | None:
    """Claim the next job for `worker`, or None when no job is due.

    The next job is the queued one due by `now` (run_after <= now) with the lowest priority, then the earliest
    run_after, then the lowest id. One statement: an UPDATE of the row that a subquery picks with
    `FOR UPDATE SKIP LOCKED LIMIT 1`, so that two workers never claim the same job and neither waits for the other.
    The Job carries the job's source, kind and document id. The claimed job is "running", locked by the worker at
    `now`, with one more attempt counted and a new claim token (new_token()): the Job carries it, and finish and
    fail accept only the claim that holds it.
    """
    token = new_token()
    row = conn.execute(
        "UPDATE jobs SET state = 'running', attempts = attempts + 1, locked_by = %(worker)s, locked_at = %(now)s, "
        "claim_token = %(token)s "
        "WHERE id = (SELECT id FROM jobs WHERE state = 'queued' AND run_after <= %(now)s "
        "ORDER BY priority, run_after, id FOR UPDATE SKIP LOCKED LIMIT 1) "
        "RETURNING id, source, kind, document_id, attempts",
        {"worker": worker, "now": now, "token": token},
    ).fetchone()
    if row is None:
        return None
    return Job(id=row[0], source=row[1], kind=row[2], document_id=row[3], attempts=row[4], token=token)


def finish(conn: Connection, job: Job, worker: str) -> bool:
    """Mark the job done, only if it is still running under this claim: its claim_token is the Job's token. Return
    whether it was. A worker whose lease ran out, and whose job was claimed again, by another worker or by a restarted
    worker of the same name, must not mark it done. `worker` names who asks, for the logs."""
    row = conn.execute(
        "UPDATE jobs SET state = 'done', locked_by = NULL, locked_at = NULL, claim_token = NULL "
        "WHERE id = %s AND state = 'running' AND claim_token = %s RETURNING id",
        (job.id, job.token),
    ).fetchone()
    return row is not None


def fail(conn: Connection, job: Job, worker: str, error: str, now: datetime) -> str | None:
    """Record a failed attempt, only if the job is still running under this claim (its claim_token is the Job's
    token), and return its new state, or None when it was not.

    - "superseded" when a job of the same kind for the same document is waiting already: that job does the same work
      from the start, and the queue never holds two of them.
    - "dead" after MAX_ATTEMPTS attempts: set aside for a person, with the error.
    - otherwise "queued" again, due at now + BACKOFF * 2 ** (attempts - 1).
    Whatever the state, `last_error` keeps the error and the lock is cleared. One UPDATE, run by with_twin_retry, so
    that a twin queued by another session at the same instant is found on the second try. A twin is a job of the
    same source, kind and document.
    """
    rows = with_twin_retry(
        conn,
        "UPDATE jobs j SET state = CASE WHEN EXISTS (SELECT 1 FROM jobs w WHERE w.state = 'queued' "
        "AND w.source = j.source AND w.kind = j.kind AND w.document_id = j.document_id) THEN 'superseded' "
        "WHEN j.attempts >= %(max)s THEN 'dead' ELSE 'queued' END, "
        "run_after = %(due)s, last_error = %(error)s, locked_by = NULL, locked_at = NULL, claim_token = NULL "
        "WHERE j.id = %(id)s AND j.state = 'running' AND j.claim_token = %(token)s RETURNING j.state",
        {
            "max": MAX_ATTEMPTS,
            "due": now + BACKOFF * 2 ** (job.attempts - 1),
            "error": error,
            "id": job.id,
            "token": job.token,
        },
    )
    return str(rows[0][0]) if rows else None


def release_stale(conn: Connection, now: datetime) -> int:
    """Put back on the queue, due now, every running job locked before now - LEASE, and return how many were
    released. Its attempt stays counted, so a job that crashes its worker every time still ends up dead.

    A stale job becomes "superseded" instead when a job of the same source and kind for the same document is
    waiting, or was claimed after it (a higher id) and is running: that job does the same work. Otherwise, a job
    that has used all MAX_ATTEMPTS attempts is "dead", set aside for a person with last_error "the worker was lost
    <attempts> times", because a job that crashes its worker never reaches fail. The claim token is cleared. One
    UPDATE, run by with_twin_retry, as in fail. It releases only the claims it read as stale, matched by their claim
    token, and skips a row that another session holds (`FOR UPDATE SKIP LOCKED`), so a second reaper never revokes
    a claim made a moment ago.
    """
    rows = with_twin_retry(
        conn,
        "UPDATE jobs j SET state = CASE WHEN EXISTS (SELECT 1 FROM jobs w WHERE w.source = j.source "
        "AND w.kind = j.kind AND w.document_id = j.document_id "
        "AND (w.state = 'queued' OR (w.state = 'running' AND w.id > j.id))) "
        "THEN 'superseded' WHEN j.attempts >= %(max)s THEN 'dead' ELSE 'queued' END, "
        "last_error = CASE WHEN j.attempts >= %(max)s THEN 'the worker was lost ' || j.attempts || ' times' "
        "ELSE j.last_error END, "
        "run_after = %(now)s, locked_by = NULL, locked_at = NULL, claim_token = NULL "
        "FROM (SELECT id, claim_token FROM jobs WHERE state = 'running' AND locked_at < %(cutoff)s "
        "FOR UPDATE SKIP LOCKED) s "
        "WHERE j.id = s.id AND j.claim_token = s.claim_token RETURNING j.id",
        {"now": now, "cutoff": now - LEASE, "max": MAX_ATTEMPTS},
    )
    return len(rows)


def run_worker(
    conn: Connection,
    worker: str,
    handlers: dict[str, Handler],
    now: datetime,
    limit: int = 100,
    clock: Callable[[], datetime] | None = None,
) -> int:
    """Claim and run jobs until none is due or `limit` have run, and return how many ran. Given.

    A handler that returns finishes its job; one that raises fails it, with the exception's class name and message,
    at the time of the failure, so its back-off counts from then and not from when the worker started. `clock` gives
    the time, read at each claim and each failure; without it, the time is `now` throughout, as in the tests.
    """
    time_now = clock if clock is not None else (lambda: now)
    ran = 0
    while ran < limit and (job := claim(conn, worker, time_now())) is not None:
        ran += 1
        try:
            handlers[job.kind](job)
        except Exception as error:  # every failure is recorded on the job, whatever its kind
            fail(conn, job, worker, f"{type(error).__name__}: {error}", time_now())
        else:
            finish(conn, job, worker)
    return ran


if __name__ == "__main__":
    with pglite() as url, fresh_schema(url) as conn:
        create_queue(conn)
        start = datetime(2026, 12, 2, 9, tzinfo=UTC)
        for kind, doc in (
            ("content", "POL-WST-002"),
            ("permissions", "NOT-DEPOT-001"),
            ("delete", "CAB-2026-11-07-06"),
        ):
            enqueue(conn, kind, doc, start)
        print("Queued twice:", enqueue(conn, "content", "POL-WST-002", start))
        order: list[str] = []

        def record(job: Job) -> None:
            order.append(f"{job.kind} {job.document_id}")

        def timeout(job: Job) -> None:
            raise TimeoutError("the policy library did not answer")

        handlers: dict[str, Handler] = {"delete": record, "permissions": record, "content": timeout}
        now = start
        for _ in range(8):
            run_worker(conn, "worker-1", handlers, now)
            now += timedelta(minutes=5)
        print("Ran in this order:", order)
        print(
            "Jobs:",
            conn.execute("SELECT kind, document_id, state, attempts, last_error FROM jobs ORDER BY id").fetchall(),
        )
