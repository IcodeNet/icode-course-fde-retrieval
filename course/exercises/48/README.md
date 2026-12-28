# Freshness you can show

## Concept

Steps 4.1 to 4.4 keep the index fresh. Nobody at the council can see that they do. The information governance officer asks how long a withdrawn paper can still be found; the records manager asks whether last night's committee export arrived; the answer cannot be "it should be fine". A forward deployed engineer gives numbers, and an alert when they go wrong, before a resident notices.

This step measures freshness two ways, per source, and raises an alert when either passes the limit the council agreed.

## Theory

**Lag: how far behind the source the index is.** Each sync of a source is recorded with when it started, when it ended and whether it succeeded. The index is known to be current as of the *start* of the last successful sync: a change made at 09:05 during a sync that ran from 09:00 to 09:20 may have been missed, and arrives with the next one. So the lag of a source is the time now minus that start. A failed sync makes nothing fresher, and a source that has never synced has no lag at all, which is its own alert.

**Change lag: how long a change takes to reach search.** The lag says when the index last caught up; the council's question is about one change: "the paper was withdrawn in SharePoint at 09:04; when did search stop showing it?". Each change applied to the index is recorded with when the store says it changed and when it was applied. Not every store says when: Microsoft Graph gives a `lastModifiedDateTime` for an edit, but a delete or a permission edit may come without the time it happened. Then `changed_at` is the time the connector first saw the change, which makes the lag look *shorter* than it was, by up to one sync interval; the lesson's numbers are a lower bound in that case. The change lag of a kind of change is a *percentile* of those times: the 95th percentile is the time within which 95% of changes arrived. A percentile, not the average, because one paper that took 41 minutes is hidden in an average of five that took 3 to 6 minutes, and the 95th percentile shows it. PostgreSQL computes it in SQL with `percentile_cont`, one of its [aggregate functions](https://www.postgresql.org/docs/current/functions-aggregate.html): an ordered-set aggregate that interpolates between the two nearest values.

**Limits, agreed with the council, per source.** The policy library syncs every few minutes, so its limit is 30 minutes; the committee system exports once a night, so its limit is 26 hours, a day and a margin. Deletes and permission changes have a limit of their own, because they are the changes that leak: for the policy library, 15 minutes at the 95th percentile, which step 4.2 makes possible; for the committee system, 26 hours, the same as its lag limit, because a change can reach the index no sooner than the next night's export. These numbers are examples; the real ones are the council's decision, written into the success criteria of the capstone, and the test is what proves they are met.

**Alerts are sentences.** Each alert names the source, the number and the limit, in whole minutes: "sharepoint: 210 minutes behind, the limit is 30 minutes". **What has not arrived counts too.** A percentile of the changes that were applied says nothing about the ones that are still waiting: if the workers are down, or a delete is stuck in back-off, nothing urgent is applied, the percentile has nothing to measure, and a fresh sync makes the lag look healthy. So the alerts also count the delete and permission jobs that have waited in step 4.3's queue for longer than the urgent limit, from their `queued_at`, with the oldest wait. A dead delete or permission job is reported on its own, "withdrawn or narrowed papers set aside", because each one is a paper that people can still see and should not; other dead jobs, documents the index does not have, are an alert too. A number exactly at its limit is not an alert; one second over is. In production the alerts go where the council's service desk will see them, and [course 5](https://github.com/IcodeNet/icode-course-fde-evals) monitors the freshness lag in production.

**Freshness is part of correctness.** Module 0's audit found stale passages: answers from versions that had changed. Module 7 counts the stale rate as a gate of its own, beside the leak rate. This step gives both the evidence: a lag that stays inside its limit, urgent changes that reach search within the time the council agreed, and no urgent change still waiting past it.

## Check questions

```question
id: start-not-end
prompt: The last successful sync ran from 09:00 to 09:20. It is now 09:30. How far behind is the index?
options:
  - 10 minutes, since the sync ended
  - 30 minutes, since the sync started
answer: 30 minutes, since the sync started
explanation: >-
  A change made during the sync may have been missed. The index is only known to be current as of the moment the sync
  began.
```

```question
id: percentile
prompt: Five permission changes took 3, 4, 5, 6 and 41 minutes to reach search. Why report the 95th percentile rather than the average?
options:
  - Because the average is harder to compute in SQL
  - Because the average, under 12 minutes, hides the change that took 41; the 95th percentile, 34 minutes, shows it
answer: Because the average, under 12 minutes, hides the change that took 41; the 95th percentile, 34 minutes, shows it
explanation: >-
  The council's promise is about every withdrawn paper, not the typical one. A high percentile looks at the slow
  ones.
```

```question
id: failed-sync
prompt: The policy library's sync has failed every hour since 15:00. What does the report show at 17:30?
options:
  - A lag of a few minutes, because a sync ran recently
  - A lag from the start of the last successful sync, and an alert once it passes 30 minutes
answer: A lag from the start of the last successful sync, and an alert once it passes 30 minutes
explanation: >-
  Only a successful sync makes the index fresher. Counting failed runs would show a healthy number while the index
  falls behind.
```

## Hands-on

`main.py` holds the tables (`sync_runs`, `applied_changes`, and step 4.3's `jobs` table and index exactly as step 4.3 creates them, so the alerts run unchanged on step 4.3's own queue), `Limit`, `record_run`, `record_change`, `record_job`, `minutes` and the council's example `LIMITS`. Write four functions, and read `test_main.py` first:

- `lag_per_source(conn, sources, now)` returns how far behind each source the index is.
- `change_lag(conn, source, kinds, since, quantile)` returns a percentile of how long changes took to reach search.
- `waiting_urgent(conn, source, now, limit)` counts the urgent changes still waiting past the limit, with the oldest wait.
- `alerts(conn, now, limits)` returns every alert, as sentences, in a fixed order.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/48   # this step's folder: 48 is step 4.5
python main.py
```

It records a day in which the policy library's syncs start failing at 15:00 and one permission change was slow, and prints the alerts.

## Recap and next

The council can see how fresh its index is: a lag per source from the last good sync, how long urgent changes took at the 95th percentile, and an alert in plain words when either passes the agreed limit or a job is set aside. **Next:** the recap of Module 4.
