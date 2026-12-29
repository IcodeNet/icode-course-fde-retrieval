# Ingestion: two connectors and the freshness job

## Concept

Step 8.2's service searches an index, and something has to fill that index and keep it true. Module 3 built connectors for the council's two stores, and Module 4 kept an index fresh from one of them. In the capstone, both stores feed one index at once, and the order of the work matters more than any single step. A store that is down must not hold up a delete. A paper must not become public before its new words arrive. And the council must be told, in a sentence, when either store falls behind.

## Theory

**Two stores, one contract.** The policy library is on SharePoint, read through Microsoft Graph in step 3.2. The committee system's export is step 3.3. Both deliver step 3.1's contract: pages of changes since a cursor (a bookmark the store gives back with each page), and each item's content on request. Here both are played from `feeds.json` by `RecordedConnector`, which delivers what those connectors deliver, page by page. The Graph and export code is not repeated: the index sees only the contract, so it never needs to know which store a change came from.

**A page in two parts.** `apply_page` applies one page of changes like this:

1. **The last change for each item counts.** A store can report one item twice in a page, for example a paper published by mistake and then removed. The last change says how the item is now, as Microsoft's [delta query guide](https://learn.microsoft.com/en-us/graph/api/driveitem-delta?view=graph-rest-1.0) says for Graph.
2. **What takes access away, at once, in a transaction of its own.** Deletes are withdrawn. A change of access that takes anyone away is written straight to the documents table, as `common_access`: only the people that both the old and the new access let in. For a change that only takes people away (a narrowing, step 4.2's `narrows`), that is the new access. A change can also take some people away and add others: the draft charging paper `DRAFT-WST-005` moves from the policy team (`team:policy`) to the finance team (`team:finance`). Until its new words arrive, the two teams share no group, so nobody may see it: the policy team loses it at once, and the finance team gets it with its content. Neither deletes nor these changes need the store's content, so neither waits for it.
3. **The content, fetched outside any transaction.** A fetch can be slow or fail. Holding a transaction open while waiting on another system would hold the database's locks for as long as that system takes.
4. **The content and the page's cursor, together.** The new versions are stored and the cursor is saved in one transaction. If a fetch failed in part 3, none of this happens. The cursor stays where it was, so the same page comes again at the next sync, and the access taken away in part 2 is already gone.

A change that widens access, such as a cabinet paper whose exemption has ended, waits for part 4. If the new audience were set before the new words arrived, residents would see the paper's old, confidential wording for as long as the content took.

**A full sync, and how it is never lost.** A store can refuse an old cursor. Graph answers `410 Gone` (step 3.2), and the contract raises `ResyncRequired`. `sync` then starts again from no cursor and reads every page. A sync with no stored cursor at all, the first one or one after the library was loaded by hand, is a full sync too. When the last page is in, it withdraws every document of that store that no page listed, because the store no longer has it. It touches only that store's documents: a full sync of the policy library never withdraws a committee paper.

A full sync can stop part way, when a store fails on its second page. Its cursor is saved with each page, so the next sync would carry on from there as an ordinary sync, and the list of what the first pages named, which the withdrawals need, would be gone. So `begin_full_sync` marks the store's row in `syncs` before the first page, and the mark is cleared only in the transaction that makes the withdrawals. While a store is marked, `sync` starts its full sync again from the beginning. Applying a page twice changes nothing, so starting again is safe.

**Freshness, in a sentence.** Each successful page records the time in the `syncs` table, one row per store. `freshness_alerts` compares that time with now and with the limit the council agreed in step 8.1, 60 minutes, counted exactly and never rounded first: 60 minutes and 1 second is over the limit, as step 8.5's sign-off counts it too, so the alert and the sign-off never disagree. The alert writes the minutes with `number`, given, the way step 8.1 writes a number that must be at most its target: up to 6 significant figures, rounded up, away from the pass. So 60 minutes and 1 second reads 60.0167, and 60 minutes and 1 microsecond reads 60.0001, never 60. A store that has never synced says so. A failed page does not move the time on: a store whose content keeps failing is behind, however many deletes it applied.

**The limits, named.** A full sync starts again from its first page, not from where it stopped, which costs time on a large store. The capstone also leaves out step 4.3's queue: here the pages are applied as they come, which is enough for two stores of this size. And a withdrawn document is deleted from the index, not kept as a tombstone (a record that it existed, step 4.2), so the index cannot say when it was withdrawn.

## Check questions

```question
id: narrowing-first
prompt: A page narrows POL-WST-003 to officers only, and fetching POL-WST-002's new content fails. What does a resident see afterwards?
options:
  - No POL-WST-003, because the narrowing was applied before any content was fetched
  - POL-WST-003 still, because the page failed and nothing of it was applied
answer: No POL-WST-003, because the narrowing was applied before any content was fetched
explanation: >-
  What takes access away never waits on a store. The content and the cursor wait, and the page comes again.
```

```question
id: widening-waits
prompt: A cabinet paper becomes public, with new wording. Why is its audience changed only together with its content?
options:
  - So that residents never see the old, confidential wording under the new audience
  - Because a widening is slower to write than a narrowing
answer: So that residents never see the old, confidential wording under the new audience
explanation: >-
  Old words and new access together would show the public what was written for the cabinet.
```

```question
id: cursor-with-content
prompt: Why is the cursor saved in the same transaction as the content, and not as soon as the page is read?
options:
  - So that a page whose content failed is read again, and nothing in it is skipped
  - Because the cursor is part of the content
answer: So that a page whose content failed is read again, and nothing in it is skipped
explanation: >-
  A cursor saved early says the page is done. Its new content would then never arrive.
```

```question
id: mixed-change
prompt: DRAFT-WST-005 moves from team:policy to team:finance, and the content fetch fails. Who may see it until the next sync?
options:
  - Nobody, because the two teams share no group, and the finance team's access waits for the new words
  - The policy team, because the change does not only narrow
  - The finance team, because that is the new access
answer: Nobody, because the two teams share no group, and the finance team's access waits for the new words
explanation: >-
  The store has taken the policy team's access away, so it goes at once. The finance team's access comes with the
  content it was given for.
```

```question
id: full-sync-withdraws
prompt: After an expired cursor, the full sync of the policy library does not list POL-PKG-010. What happens to it?
options:
  - It is withdrawn, because the store no longer has it
  - It stays, because no delete for it ever arrived
answer: It is withdrawn, because the store no longer has it
explanation: >-
  The delete was in the pages the expired cursor can no longer reach. The full listing is the only evidence left.
```

## Hands-on

`main.py` holds `RecordedConnector`, step 4.2's `narrows`, `common_access`, and small helpers: `set_access`, `full_sync_pending`, `begin_full_sync`, `indexed_access`, `to_document`, `stored_cursor` and `indexed_ids`. `library.py` holds `store_document` and `withdraw`. Write three functions, and read `test_main.py` first:

- `apply_page(conn, connector, batch, now)` applies one page in two parts.
- `sync(conn, connector, now)` follows the pages from the saved cursor, with a full sync when there is none, when it expires, or when one stopped part way.
- `freshness_alerts(conn, now, limit_minutes)` says which store is behind.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/84   # this step's folder: 84 is step 8.3
python main.py
```

It fills an empty index from both stores, lets 90 minutes pass, syncs the policy library again, and prints the freshness alerts at each point.

## Recap and next

Two stores into one index: deletes and access taken away at once, content and cursor together, a full sync that withdraws what is gone even when it stops part way, and alerts in a sentence. **Next:** step 8.4 answers questions from this index, as the person who asks them.
