"""Tests for step 4.3. The queue in PGlite (conftest.py), with time given as an argument; no network, no clock. The
test of two workers at once needs separate sessions, so it runs on a full PostgreSQL server and skips on PGlite."""

import contextlib
import threading
import time
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from main import (
    BACKOFF,
    LEASE,
    MAX_ATTEMPTS,
    claim,
    create_queue,
    enqueue,
    fail,
    finish,
    release_stale,
    run_worker,
    with_twin_retry,
)

NOW = datetime(2026, 12, 2, 9, tzinfo=UTC)


@pytest.fixture
def db(conn):
    create_queue(conn)
    return conn


def states(conn):
    return conn.execute("SELECT kind, document_id, state, attempts FROM jobs ORDER BY id").fetchall()


# enqueue: one waiting job per kind and document.


def test_a_job_is_queued_once(db):
    assert enqueue(db, "content", "POL-WST-002", NOW) is True
    assert enqueue(db, "content", "POL-WST-002", NOW) is False
    assert enqueue(db, "permissions", "POL-WST-002", NOW) is True
    assert db.execute("SELECT count(*) FROM jobs").fetchone() == (2,)


def test_a_change_while_its_job_runs_queues_another(db):
    enqueue(db, "content", "POL-WST-002", NOW)
    claim(db, "w1", NOW)
    assert enqueue(db, "content", "POL-WST-002", NOW) is True


def test_an_unknown_kind_is_refused(db):
    with pytest.raises(KeyError):
        enqueue(db, "reindex", "POL-WST-002", NOW)


# claim: the most urgent job that is due.


def test_deletes_then_permissions_then_content(db):
    for kind, doc in (("content", "A-1"), ("permissions", "B-1"), ("delete", "C-1"), ("content", "D-1")):
        enqueue(db, kind, doc, NOW)
    claimed = [claim(db, "w1", NOW) for _ in range(5)]
    assert [(j.kind, j.document_id) for j in claimed[:4]] == [
        ("delete", "C-1"),
        ("permissions", "B-1"),
        ("content", "A-1"),
        ("content", "D-1"),
    ]
    assert claimed[4] is None


def test_a_job_not_yet_due_is_not_claimed(db):
    enqueue(db, "content", "A-1", NOW + timedelta(minutes=1))
    assert claim(db, "w1", NOW) is None
    assert claim(db, "w1", NOW + timedelta(minutes=1)).document_id == "A-1"


def test_a_claim_counts_an_attempt_and_locks_the_job(db):
    enqueue(db, "content", "A-1", NOW)
    job = claim(db, "w1", NOW)
    assert job.attempts == 1
    row = db.execute("SELECT state, locked_by, locked_at FROM jobs").fetchone()
    assert row[:2] == ("running", "w1") and row[2] == NOW
    assert claim(db, "w2", NOW) is None


# finish and fail: only the worker that holds the job.


def test_finish_marks_the_job_done(db):
    enqueue(db, "content", "A-1", NOW)
    job = claim(db, "w1", NOW)
    assert finish(db, job, "w1") is True
    assert states(db) == [("content", "A-1", "done", 1)]


def test_an_old_claim_cannot_finish_or_fail_the_job_even_under_the_same_name(db):
    enqueue(db, "content", "A-1", NOW)
    old = claim(db, "w1", NOW)
    release_stale(db, NOW + LEASE * 2)
    new = claim(db, "w1", NOW + LEASE * 2)
    assert new.id == old.id and new.token != old.token
    assert finish(db, old, "w1") is False
    assert fail(db, old, "w1", "TimeoutError", NOW + LEASE * 2) is None
    assert states(db) == [("content", "A-1", "running", 2)]
    assert finish(db, new, "w1") is True


def test_a_failure_waits_longer_each_time_then_the_job_is_dead(db):
    enqueue(db, "content", "A-1", NOW)
    now, waits = NOW, []
    for attempt in range(1, MAX_ATTEMPTS + 1):
        job = claim(db, "w1", now)
        assert job.attempts == attempt
        state = fail(db, job, "w1", "TimeoutError: no answer", now)
        if state == "queued":
            due = db.execute("SELECT run_after FROM jobs").fetchone()[0]
            waits.append(due - now)
            assert claim(db, "w1", due - timedelta(seconds=1)) is None
            now = due
    assert waits == [BACKOFF, BACKOFF * 2, BACKOFF * 4, BACKOFF * 8]
    assert state == "dead"
    assert db.execute("SELECT state, last_error, locked_by FROM jobs").fetchone() == (
        "dead",
        "TimeoutError: no answer",
        None,
    )
    assert claim(db, "w1", now + timedelta(days=1)) is None


def test_a_failed_job_with_a_waiting_twin_is_superseded(db):
    enqueue(db, "content", "A-1", NOW)
    job = claim(db, "w1", NOW)
    enqueue(db, "content", "A-1", NOW)
    assert fail(db, job, "w1", "TimeoutError", NOW) == "superseded"
    assert [s for *_, s, _ in states(db)] == ["superseded", "queued"]


# release_stale: a crashed worker's job goes back on the queue.


def test_a_job_past_its_lease_goes_back_on_the_queue(db):
    enqueue(db, "content", "A-1", NOW)
    claim(db, "w1", NOW)
    assert release_stale(db, NOW + LEASE) == 0
    assert release_stale(db, NOW + LEASE + timedelta(seconds=1)) == 1
    job = claim(db, "w2", NOW + LEASE + timedelta(seconds=1))
    assert (job.document_id, job.attempts) == ("A-1", 2)


def test_a_stale_job_with_a_waiting_twin_is_superseded(db):
    enqueue(db, "content", "A-1", NOW)
    claim(db, "w1", NOW)
    enqueue(db, "content", "A-1", NOW)
    assert release_stale(db, NOW + LEASE * 2) == 1
    assert [s for *_, s, _ in states(db)] == ["superseded", "queued"]


def test_a_job_that_keeps_losing_its_worker_ends_up_dead(db):
    enqueue(db, "content", "A-1", NOW)
    now = NOW
    for _ in range(MAX_ATTEMPTS):
        assert claim(db, "w1", now) is not None
        now += LEASE * 2
        release_stale(db, now)
    assert states(db) == [("content", "A-1", "dead", MAX_ATTEMPTS)]
    assert db.execute("SELECT last_error FROM jobs").fetchone() == (f"the worker was lost {MAX_ATTEMPTS} times",)
    assert claim(db, "w1", now + timedelta(days=1)) is None


def test_a_failed_delete_is_not_superseded_by_a_waiting_job_of_another_kind(db):
    enqueue(db, "delete", "A-1", NOW)
    job = claim(db, "w1", NOW)
    enqueue(db, "content", "A-1", NOW)
    assert fail(db, job, "w1", "TimeoutError", NOW) == "queued"
    enqueue(db, "delete", "B-1", NOW)
    stale = claim(db, "w1", NOW)
    enqueue(db, "content", "B-1", NOW)
    release_stale(db, NOW + LEASE * 2)
    assert db.execute("SELECT state FROM jobs WHERE id = %s", (stale.id,)).fetchone() == ("queued",)


def test_a_claimed_job_says_which_store_its_item_is_in(db):
    # Two stores hold an item with the same id: each claim says which one it is.
    enqueue(db, "delete", "A-1", NOW, source="sharepoint")
    enqueue(db, "delete", "A-1", NOW, source="committee")
    first, second = claim(db, "w1", NOW), claim(db, "w2", NOW)
    assert (first.source, first.document_id) == ("sharepoint", "A-1")
    assert (second.source, second.document_id) == ("committee", "A-1")
    assert enqueue(db, "content", "A-1", NOW) is True
    assert claim(db, "w3", NOW).source == "folder"


def test_a_job_of_another_source_is_no_twin(db):
    # Two stores can hold items with the same id: their jobs are separate, and never supersede each other.
    enqueue(db, "content", "A-1", NOW, source="sharepoint")
    assert enqueue(db, "content", "A-1", NOW, source="committee") is True
    job = claim(db, "w1", NOW)
    assert fail(db, job, "w1", "TimeoutError", NOW) == "queued"
    stale = claim(db, "w1", NOW)
    enqueue(db, "content", "A-1", NOW, source="sharepoint")
    release_stale(db, NOW + LEASE * 2)
    assert db.execute("SELECT state FROM jobs WHERE id = %s", (stale.id,)).fetchone() == ("queued",)


def test_a_job_keeps_the_time_it_was_first_queued(db):
    enqueue(db, "delete", "A-1", NOW)
    job = claim(db, "w1", NOW)
    fail(db, job, "w1", "TimeoutError", NOW + timedelta(minutes=3))
    assert db.execute("SELECT queued_at FROM jobs").fetchone() == (NOW,)


def test_two_stale_twins_leave_one_job_waiting(db):
    enqueue(db, "content", "A-1", NOW)
    claim(db, "w1", NOW)
    enqueue(db, "content", "A-1", NOW)
    claim(db, "w2", NOW)
    assert release_stale(db, NOW + LEASE * 2) == 2
    assert [s for *_, s, _ in states(db)] == ["superseded", "queued"]


def test_a_released_worker_cannot_finish_the_job_it_lost(db):
    enqueue(db, "content", "A-1", NOW)
    job = claim(db, "w1", NOW)
    release_stale(db, NOW + LEASE * 2)
    claim(db, "w2", NOW + LEASE * 2)
    assert finish(db, job, "w1") is False


# The given worker loop.


def test_the_worker_runs_urgent_jobs_and_records_failures(db):
    enqueue(db, "content", "A-1", NOW)
    enqueue(db, "delete", "C-1", NOW)
    order = []

    def broken(job):
        raise TimeoutError("no answer")

    ran = run_worker(db, "w1", {"delete": lambda job: order.append(job.document_id), "content": broken}, NOW)
    assert (ran, order) == (2, ["C-1"])
    assert db.execute("SELECT state, last_error FROM jobs WHERE kind = 'content'").fetchone() == (
        "queued",
        "TimeoutError: no answer",
    )


# Two workers at once: separate sessions, on a full server.


def test_two_workers_never_claim_the_same_job(server_url):
    with psycopg.connect(server_url, autocommit=True) as a, psycopg.connect(server_url, autocommit=True) as b:
        schema = f"queue_{datetime.now().strftime('%H%M%S%f')}"
        a.execute(f"CREATE SCHEMA {schema}")
        try:
            for conn in (a, b):
                conn.execute(f"SET search_path TO {schema}")
            create_queue(a)
            enqueue(a, "content", "A-1", NOW)
            enqueue(a, "content", "B-1", NOW)
            with a.transaction():
                first = claim(a, "w1", NOW)
                # The first worker still holds its row lock: the second skips it instead of waiting.
                b.execute("SET lock_timeout = '2s'")
                second = claim(b, "w2", NOW)
                assert first is not None and second is not None
                assert first.id != second.id
                assert claim(b, "w2", NOW) is None
        finally:
            a.execute(f"DROP SCHEMA {schema} CASCADE")


# with_twin_retry: a twin queued at the same instant. Offline, with a stand-in connection whose first UPDATE is
# refused the way the unique index refuses it; the real race is tested on a full server below.


class RefusedOnce:
    def __init__(self, refusals):
        self.refusals = refusals
        self.runs = 0
        self.savepoints = 0

    @contextlib.contextmanager
    def transaction(self):
        self.savepoints += 1
        yield

    def execute(self, statement, params):
        self.runs += 1
        if self.runs <= self.refusals:
            raise psycopg.errors.UniqueViolation("duplicate key value violates unique constraint one_waiting_job")
        return self

    def fetchall(self):
        return [("superseded",)]


def test_a_refused_requeue_is_tried_once_more_in_a_fresh_savepoint():
    conn = RefusedOnce(refusals=1)
    assert with_twin_retry(conn, "UPDATE jobs ...", {}) == [("superseded",)]
    assert (conn.runs, conn.savepoints) == (2, 2)


def test_a_second_refusal_is_raised():
    conn = RefusedOnce(refusals=2)
    with pytest.raises(psycopg.errors.UniqueViolation):
        with_twin_retry(conn, "UPDATE jobs ...", {})
    assert conn.runs == 2


def test_a_twin_queued_while_fail_runs_supersedes_it(server_url):
    # Session a queues a twin and holds it uncommitted; b's fail sees no twin, tries to put its job back on the
    # queue, and waits on the unique index. When a commits, the index refuses b; the retry sees the twin.
    with psycopg.connect(server_url, autocommit=True) as a, psycopg.connect(server_url, autocommit=True) as b:
        schema = f"queue_{datetime.now().strftime('%H%M%S%f')}"
        a.execute(f"CREATE SCHEMA {schema}")
        try:
            for conn in (a, b):
                conn.execute(f"SET search_path TO {schema}")
            create_queue(a)
            enqueue(a, "content", "A-1", NOW)
            job = claim(b, "w1", NOW)
            assert job is not None
            result: list[object] = []
            b_pid = b.info.backend_pid
            with a.transaction():
                assert enqueue(a, "content", "A-1", NOW) is True
                worker = threading.Thread(target=lambda: result.append(fail(b, job, "w1", "boom", NOW)))
                worker.start()
                for _ in range(100):
                    waiting = a.execute(
                        "SELECT wait_event_type = 'Lock' FROM pg_stat_activity WHERE pid = %s", (b_pid,)
                    ).fetchone()
                    if waiting and waiting[0]:
                        break
                    time.sleep(0.05)
                else:
                    pytest.fail("the second session never waited on the twin")
            worker.join(timeout=10)
            assert result == ["superseded"]
            assert a.execute("SELECT state FROM jobs ORDER BY id").fetchall() == [("superseded",), ("queued",)]
        finally:
            a.execute(f"DROP SCHEMA {schema} CASCADE")


def test_a_twin_queued_while_release_stale_runs_supersedes_the_stale_job(server_url):
    # As above, for a lost worker: session a queues a twin and holds it uncommitted; b's release_stale sees no twin,
    # tries to put the stale job back on the queue, and waits on the unique index. When a commits, the retry sees it.
    with psycopg.connect(server_url, autocommit=True) as a, psycopg.connect(server_url, autocommit=True) as b:
        schema = f"queue_{datetime.now().strftime('%H%M%S%f')}"
        a.execute(f"CREATE SCHEMA {schema}")
        try:
            for conn in (a, b):
                conn.execute(f"SET search_path TO {schema}")
            create_queue(a)
            enqueue(a, "content", "A-1", NOW)
            assert claim(b, "w1", NOW) is not None
            result: list[object] = []
            b_pid = b.info.backend_pid
            with a.transaction():
                assert enqueue(a, "content", "A-1", NOW) is True
                worker = threading.Thread(target=lambda: result.append(release_stale(b, NOW + LEASE * 2)))
                worker.start()
                for _ in range(100):
                    waiting = a.execute(
                        "SELECT wait_event_type = 'Lock' FROM pg_stat_activity WHERE pid = %s", (b_pid,)
                    ).fetchone()
                    if waiting and waiting[0]:
                        break
                    time.sleep(0.05)
                else:
                    pytest.fail("the second session never waited on the twin")
            worker.join(timeout=10)
            assert result == [1]
            assert a.execute("SELECT state FROM jobs ORDER BY id").fetchall() == [("superseded",), ("queued",)]
        finally:
            a.execute(f"DROP SCHEMA {schema} CASCADE")


def test_a_failure_backs_off_from_the_time_it_failed(db):
    # The handler takes ten minutes before it fails: the wait counts from then, not from when the worker started.
    times = [NOW]

    def slow_failure(job):
        times[0] = NOW + timedelta(minutes=10)
        raise TimeoutError("no answer")

    enqueue(db, "content", "A-1", NOW)
    run_worker(db, "w1", {"content": slow_failure}, NOW, clock=lambda: times[0])
    assert db.execute("SELECT run_after FROM jobs").fetchone() == (NOW + timedelta(minutes=10) + BACKOFF,)


def test_a_second_reaper_never_revokes_a_fresh_claim(server_url):
    # Session a releases a stale job and a worker claims it again, in one open transaction; b's release_stale, at the
    # same moment, skips the row a holds, and the fresh claim is left alone.
    with psycopg.connect(server_url, autocommit=True) as a, psycopg.connect(server_url, autocommit=True) as b:
        schema = f"queue_{datetime.now().strftime('%H%M%S%f')}"
        a.execute(f"CREATE SCHEMA {schema}")
        try:
            for conn in (a, b):
                conn.execute(f"SET search_path TO {schema}")
            create_queue(a)
            enqueue(a, "content", "A-1", NOW)
            assert claim(a, "w1", NOW) is not None
            later = NOW + LEASE * 2
            result: list[int] = []
            with a.transaction():
                assert release_stale(a, later) == 1
                fresh = claim(a, "w2", later)
                assert fresh is not None
                reaper = threading.Thread(target=lambda: result.append(release_stale(b, later)))
                reaper.start()
                # Still inside a's transaction: b skips the row a holds, and returns at once.
                reaper.join(timeout=10)
                assert not reaper.is_alive()
                assert result == [0]
            assert a.execute("SELECT state, locked_by, claim_token FROM jobs").fetchone() == (
                "running",
                "w2",
                fresh.token,
            )
        finally:
            a.execute(f"DROP SCHEMA {schema} CASCADE")
