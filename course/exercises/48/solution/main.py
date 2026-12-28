"""Step 4.5: freshness you can show. How far behind each source the index is, how long changes take to reach
search, and an alert when either passes the limit agreed with the council.

Run it with `python main.py`: it records a day of invented syncs and changes, and prints the council's freshness
report.
"""

from datetime import UTC, datetime, timedelta

from database import Connection, fresh_schema, pglite
from pydantic import BaseModel, ConfigDict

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
-- Step 4.3's queue, as far as this step reads it.
CREATE TABLE jobs (
    id bigserial PRIMARY KEY,
    kind text NOT NULL,
    document_id text NOT NULL,
    state text NOT NULL
);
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


def alerts(conn: Connection, now: datetime, limits: dict[str, Limit]) -> list[str]:
    """Everything the council must hear about, as sentences, one source at a time in order of name, then the queue:

    - "<source>: no successful sync yet", or "<source>: <minutes> minutes behind, the limit is <minutes> minutes"
      when its lag is over its limit;
    - "<source>: deletes and permission changes took <minutes> minutes at the 95th percentile in the last day, the
      limit is <minutes> minutes" when change_lag of "delete" and "permissions" since now minus one day is over the
      urgent-change limit;
    - "jobs set aside for a person: <n>" when the jobs table holds dead jobs (step 4.3).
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
    row = conn.execute("SELECT count(*) FROM jobs WHERE state = 'dead'").fetchone()
    dead = 0 if row is None else int(row[0])
    if dead:
        found.append(f"jobs set aside for a person: {dead}")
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
        conn.execute("INSERT INTO jobs (kind, document_id, state) VALUES ('content', 'POL-HSG-014', 'dead')")
        now = day + timedelta(hours=17, minutes=30)
        print("Lag:", {s: lag and minutes(lag) for s, lag in lag_per_source(conn, sorted(LIMITS), now).items()})
        for line in alerts(conn, now, LIMITS):
            print("ALERT", line)
