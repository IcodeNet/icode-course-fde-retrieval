"""Step 4.5: freshness you can show. How far behind each source the index is, how long changes take to reach
search, and an alert when either passes the limit agreed with the council.

Run it with `python main.py`: it records a day of invented syncs and changes, and prints the council's freshness
report.
"""

from datetime import UTC, datetime, timedelta

from database import Connection, fresh_schema, pglite
from pydantic import BaseModel, ConfigDict

# Step 4.3's priorities: record_job fills in the columns this step does not read the way step 4.3's enqueue does.
PRIORITY = {"delete": 0, "permissions": 1, "content": 2}

FRESHNESS_SQL = """
CREATE TABLE sync_runs (
    source text NOT NULL,
    started_at timestamptz NOT NULL,
    finished_at timestamptz NOT NULL CHECK (finished_at >= started_at),
    ok boolean NOT NULL,
    changes integer NOT NULL DEFAULT 0
);
-- One row per change applied to the index: when the store says it changed, and when search saw it.
CREATE TABLE applied_changes (
    source text NOT NULL,
    document_id text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('delete', 'permissions', 'content')),
    changed_at timestamptz NOT NULL,
    applied_at timestamptz NOT NULL
);
-- Step 4.3's queue, exactly as step 4.3 creates it (tests/test_steps.py checks that the two match).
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


class Limit(BaseModel):
    """What the council agreed for one source: how far behind the index may be, and how long a delete or a
    permission change may take to reach search, at the 95th percentile."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    lag: timedelta
    urgent_change: timedelta


def create_freshness(conn: Connection) -> None:
    """Create the tables. Given."""
    conn.execute(FRESHNESS_SQL)


def record_run(conn: Connection, source: str, started_at: datetime, finished_at: datetime, ok: bool) -> None:
    """Record one sync of a source. Given."""
    conn.execute(
        "INSERT INTO sync_runs (source, started_at, finished_at, ok) VALUES (%s, %s, %s, %s)",
        (source, started_at, finished_at, ok),
    )


def record_change(
    conn: Connection, source: str, document_id: str, kind: str, changed_at: datetime, applied_at: datetime
) -> None:
    """Record one change applied to the index. Given."""
    conn.execute(
        "INSERT INTO applied_changes VALUES (%s, %s, %s, %s, %s)", (source, document_id, kind, changed_at, applied_at)
    )


def minutes(span: timedelta) -> int:
    """A span of time in whole minutes, rounded down. Given."""
    return int(span.total_seconds() // 60)


def lag_per_source(conn: Connection, sources: list[str], now: datetime) -> dict[str, timedelta | None]:
    """How far behind each source the index is at `now`: now minus the start of the source's latest successful sync,
    or None when it has never had one.

    The start, not the end: a sync that started at 09:00 and ended at 09:20 may have missed a change made at 09:05,
    so the index is only known to be current as of 09:00. A failed sync changes nothing.
    """
    rows = conn.execute(
        "SELECT source, max(started_at) FROM sync_runs WHERE ok AND source = ANY(%s) GROUP BY source", (sources,)
    ).fetchall()
    latest = {str(source): started for source, started in rows}
    return {source: (now - latest[source] if source in latest else None) for source in sources}


def change_lag(
    conn: Connection, source: str, kinds: list[str], since: datetime, quantile: float = 0.95
) -> timedelta | None:
    """How long changes of these kinds from this source took to reach search, at `quantile` (0.95 is the time within
    which 95% of them arrived), for changes applied since `since`, or None when there were none. In SQL, with
    `percentile_cont(<quantile>) WITHIN GROUP (ORDER BY applied_at - changed_at)`."""
    row = conn.execute(
        "SELECT percentile_cont(%s) WITHIN GROUP (ORDER BY applied_at - changed_at) FROM applied_changes "
        "WHERE source = %s AND kind = ANY(%s) AND applied_at >= %s",
        (quantile, source, kinds, since),
    ).fetchone()
    return None if row is None or row[0] is None else row[0]


def record_job(conn: Connection, source: str, kind: str, document_id: str, state: str, queued_at: datetime) -> None:
    """Record one job of step 4.3's queue in a given state, with step 4.3's priority for its kind and due from when it
    was queued. Given. On step 4.3's own queue, enqueue, claim, fail and release_stale write these rows."""
    conn.execute(
        "INSERT INTO jobs (source, kind, document_id, priority, state, run_after, queued_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (source, kind, document_id, PRIORITY[kind], state, queued_at, queued_at),
    )


def waiting_urgent(conn: Connection, source: str, now: datetime, limit: timedelta) -> tuple[int, timedelta | None]:
    """The urgent changes of a source that have not reached search yet and have waited too long: how many "delete"
    and "permissions" jobs are "queued" or "running" with queued_at more than `limit` before `now`, and how long the
    oldest of them has waited (None when there are none).

    A percentile of the changes that were applied leaves out the ones that never were; this counts them.
    """
    row = conn.execute(
        "SELECT count(*), min(queued_at) FROM jobs WHERE source = %s AND kind IN ('delete', 'permissions') "
        "AND state IN ('queued', 'running') AND queued_at < %s",
        (source, now - limit),
    ).fetchone()
    assert row is not None
    count, oldest = int(row[0]), row[1]
    return count, None if oldest is None else now - oldest


def alerts(conn: Connection, now: datetime, limits: dict[str, Limit]) -> list[str]:
    """Everything the council must hear about, as sentences, one source at a time in order of name, then the queue:

    - "<source>: no successful sync yet", or "<source>: <minutes> minutes behind, the limit is <minutes> minutes"
      when its lag is over its limit;
    - "<source>: deletes and permission changes took <minutes> minutes at the 95th percentile in the last day, the
      limit is <minutes> minutes" when change_lag of "delete" and "permissions" since now minus one day is over the
      urgent-change limit;
    - "<source>: <n> deletes and permission changes waiting longer than <limit minutes> minutes, the oldest <minutes>
      minutes", from waiting_urgent with the urgent-change limit, when any are waiting;
    then, for the queue, all sources together:
    - "withdrawn or narrowed papers set aside: <n>" for dead "delete" and "permissions" jobs: each is a paper that
      people can still see and should not;
    - "jobs set aside for a person: <n>" for the other dead jobs (step 4.3).
    Minutes are whole minutes, rounded down (`minutes`). A lag exactly at its limit is not an alert.
    """
    found: list[str] = []
    lags = lag_per_source(conn, sorted(limits), now)
    for source in sorted(limits):
        limit, lag = limits[source], lags[source]
        if lag is None:
            found.append(f"{source}: no successful sync yet")
        elif lag > limit.lag:
            found.append(f"{source}: {minutes(lag)} minutes behind, the limit is {minutes(limit.lag)} minutes")
        urgent = change_lag(conn, source, ["delete", "permissions"], now - timedelta(days=1))
        if urgent is not None and urgent > limit.urgent_change:
            found.append(
                f"{source}: deletes and permission changes took {minutes(urgent)} minutes at the 95th percentile in "
                f"the last day, the limit is {minutes(limit.urgent_change)} minutes"
            )
        count, oldest = waiting_urgent(conn, source, now, limit.urgent_change)
        if count and oldest is not None:
            found.append(
                f"{source}: {count} deletes and permission changes waiting longer than "
                f"{minutes(limit.urgent_change)} minutes, the oldest {minutes(oldest)} minutes"
            )
    row = conn.execute(
        "SELECT count(*) FILTER (WHERE kind IN ('delete', 'permissions')), "
        "count(*) FILTER (WHERE kind NOT IN ('delete', 'permissions')) FROM jobs WHERE state = 'dead'"
    ).fetchone()
    urgent_dead, other_dead = (0, 0) if row is None else (int(row[0]), int(row[1]))
    if urgent_dead:
        found.append(f"withdrawn or narrowed papers set aside: {urgent_dead}")
    if other_dead:
        found.append(f"jobs set aside for a person: {other_dead}")
    return found


LIMITS = {
    "sharepoint": Limit(lag=timedelta(minutes=30), urgent_change=timedelta(minutes=15)),
    "committee": Limit(lag=timedelta(hours=26), urgent_change=timedelta(hours=26)),
}


if __name__ == "__main__":
    with pglite() as url, fresh_schema(url) as conn:
        create_freshness(conn)
        day = datetime(2026, 12, 2, tzinfo=UTC)
        for hour in range(8, 18):
            start = day + timedelta(hours=hour)
            record_run(conn, "sharepoint", start, start + timedelta(minutes=4), ok=hour < 15)
        record_run(conn, "committee", day + timedelta(hours=1), day + timedelta(hours=1, minutes=10), ok=True)
        for n, delay in enumerate((3, 5, 4, 41, 6), start=1):
            changed = day + timedelta(hours=9, minutes=n)
            record_change(
                conn, "sharepoint", f"POL-X-{n:03d}", "permissions", changed, changed + timedelta(minutes=delay)
            )
        record_job(conn, "sharepoint", "content", "POL-HSG-014", "dead", day + timedelta(hours=9))
        record_job(conn, "sharepoint", "delete", "CAB-2026-11-07-06", "queued", day + timedelta(hours=16))
        now = day + timedelta(hours=17, minutes=30)
        print("Lag:", {s: lag and minutes(lag) for s, lag in lag_per_source(conn, sorted(LIMITS), now).items()})
        for line in alerts(conn, now, LIMITS):
            print("ALERT", line)
