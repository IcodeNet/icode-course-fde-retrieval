"""Tests for step 4.5. Invented syncs and changes in PGlite (conftest.py), with time given as an argument; no network,
no clock."""

from datetime import UTC, datetime, timedelta

import pytest

from main import (
    LIMITS,
    Limit,
    alerts,
    change_lag,
    create_freshness,
    lag_per_source,
    record_change,
    record_job,
    record_run,
    waiting_urgent,
)

DAY = datetime(2026, 12, 2, tzinfo=UTC)
MINUTE = timedelta(minutes=1)


@pytest.fixture
def db(conn):
    create_freshness(conn)
    return conn


def sync(conn, source, start, ok=True, took=4):
    record_run(conn, source, start, start + took * MINUTE, ok)


def urgent(conn, delays, kind="permissions", source="sharepoint", at=DAY + timedelta(hours=9)):
    for n, delay in enumerate(delays, start=1):
        changed = at + n * MINUTE
        record_change(conn, source, f"POL-X-{n:03d}", kind, changed, changed + delay * MINUTE)


# lag_per_source: as fresh as the start of the last good sync.


def test_the_lag_runs_from_the_start_of_the_last_successful_sync(db):
    sync(db, "sharepoint", DAY + timedelta(hours=9), took=20)
    assert lag_per_source(db, ["sharepoint"], DAY + timedelta(hours=9, minutes=30)) == {"sharepoint": 30 * MINUTE}


def test_a_failed_sync_does_not_make_the_index_fresher(db):
    sync(db, "sharepoint", DAY + timedelta(hours=9))
    sync(db, "sharepoint", DAY + timedelta(hours=10), ok=False)
    assert lag_per_source(db, ["sharepoint"], DAY + timedelta(hours=11))["sharepoint"] == timedelta(hours=2)


def test_a_source_never_synced_has_no_lag(db):
    sync(db, "sharepoint", DAY)
    assert lag_per_source(db, ["committee", "sharepoint"], DAY + MINUTE) == {"committee": None, "sharepoint": MINUTE}


def test_the_latest_good_sync_counts_whatever_the_order_recorded(db):
    sync(db, "sharepoint", DAY + timedelta(hours=10))
    sync(db, "sharepoint", DAY + timedelta(hours=9))
    assert lag_per_source(db, ["sharepoint"], DAY + timedelta(hours=10, minutes=5))["sharepoint"] == 5 * MINUTE


# change_lag: how long changes took to reach search.


def test_the_95th_percentile_of_change_lag(db):
    urgent(db, [3, 5, 4, 41, 6])
    assert change_lag(db, "sharepoint", ["permissions"], DAY) == timedelta(minutes=34)


def test_the_median_is_another_quantile(db):
    urgent(db, [3, 5, 4, 41, 6])
    assert change_lag(db, "sharepoint", ["permissions"], DAY, quantile=0.5) == 5 * MINUTE


def test_only_the_kinds_source_and_period_asked_for_count(db):
    urgent(db, [2, 2])
    urgent(db, [90], kind="content")
    urgent(db, [80], source="committee")
    urgent(db, [70], at=DAY - timedelta(days=2))
    assert change_lag(db, "sharepoint", ["permissions", "delete"], DAY) == 2 * MINUTE


def test_no_changes_means_no_change_lag(db):
    assert change_lag(db, "sharepoint", ["delete"], DAY) is None


# alerts: what the council must hear about.


def test_a_fresh_index_raises_no_alert(db):
    now = DAY + timedelta(hours=10)
    sync(db, "sharepoint", now - 10 * MINUTE)
    sync(db, "committee", now - timedelta(hours=9))
    urgent(db, [3, 4])
    assert alerts(db, now, LIMITS) == []


def test_every_kind_of_alert_in_order(db):
    now = DAY + timedelta(hours=17, minutes=30)
    sync(db, "sharepoint", DAY + timedelta(hours=14))
    urgent(db, [3, 5, 4, 41, 6])
    for doc in ("A-1", "B-1"):
        record_job(db, "sharepoint", "content", doc, "dead", DAY)
    record_job(db, "sharepoint", "content", "C-1", "queued", DAY)
    assert alerts(db, now, LIMITS) == [
        "committee: no successful sync yet",
        "sharepoint: 210 minutes behind, the limit is 30 minutes",
        "sharepoint: deletes and permission changes took 34 minutes at the 95th percentile in the last day, "
        "the limit is 15 minutes",
        "jobs set aside for a person: 2",
    ]


def test_an_urgent_change_still_waiting_alerts_even_when_syncs_are_fresh(db):
    now = DAY + timedelta(hours=10)
    sync(db, "sharepoint", now - 10 * MINUTE)
    sync(db, "committee", now - 10 * MINUTE)
    record_job(db, "sharepoint", "delete", "CAB-2026-11-07-06", "queued", now - 40 * MINUTE)
    record_job(db, "sharepoint", "permissions", "NOT-DEPOT-001", "running", now - 20 * MINUTE)
    record_job(db, "sharepoint", "delete", "POL-X-001", "queued", now - 5 * MINUTE)
    assert alerts(db, now, LIMITS) == [
        "sharepoint: 2 deletes and permission changes waiting longer than 15 minutes, the oldest 40 minutes"
    ]


def test_waiting_urgent_counts_only_that_source_and_urgent_kinds(db):
    now = DAY + timedelta(hours=10)
    record_job(db, "committee", "delete", "CAB-1", "queued", now - timedelta(hours=2))
    record_job(db, "sharepoint", "content", "POL-1", "queued", now - timedelta(hours=2))
    record_job(db, "sharepoint", "delete", "POL-2", "done", now - timedelta(hours=2))
    assert waiting_urgent(db, "sharepoint", now, 15 * MINUTE) == (0, None)
    assert waiting_urgent(db, "committee", now, 15 * MINUTE) == (1, timedelta(hours=2))


def test_a_dead_urgent_job_is_reported_as_a_leak_of_its_own(db):
    now = DAY + timedelta(hours=10)
    sync(db, "sharepoint", now - MINUTE)
    sync(db, "committee", now - MINUTE)
    record_job(db, "sharepoint", "delete", "CAB-1", "dead", now - timedelta(hours=3))
    record_job(db, "sharepoint", "content", "POL-1", "dead", now - timedelta(hours=3))
    assert alerts(db, now, LIMITS) == ["withdrawn or narrowed papers set aside: 1", "jobs set aside for a person: 1"]


def test_a_lag_exactly_at_its_limit_is_not_an_alert(db):
    limits = {"sharepoint": Limit(lag=30 * MINUTE, urgent_change=15 * MINUTE)}
    sync(db, "sharepoint", DAY)
    assert alerts(db, DAY + 30 * MINUTE, limits) == []
    assert alerts(db, DAY + 30 * MINUTE + timedelta(seconds=1), limits) == [
        "sharepoint: 30 minutes behind, the limit is 30 minutes"
    ]


def test_urgent_changes_older_than_a_day_do_not_alert(db):
    now = DAY + timedelta(days=3)
    sync(db, "sharepoint", now - MINUTE)
    sync(db, "committee", now - MINUTE)
    urgent(db, [120])
    assert alerts(db, now, LIMITS) == []


def test_slow_content_changes_alone_do_not_raise_the_urgent_alert(db):
    now = DAY + timedelta(hours=10)
    sync(db, "sharepoint", now - MINUTE)
    sync(db, "committee", now - MINUTE)
    urgent(db, [300], kind="content")
    assert alerts(db, now, LIMITS) == []
