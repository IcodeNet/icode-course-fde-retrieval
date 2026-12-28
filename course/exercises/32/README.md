# SharePoint through Microsoft Graph

## Concept

Step 3.1 wrote down what every connector delivers, and held a folder to it. A folder is easy: it is all on one disk, it never says no, and its permissions are a file we wrote. acme-council keeps its policies in a SharePoint document library, and a real store behaves differently. It hands out changes a page at a time. It tells a busy caller to wait. It forgets an old bookmark. And it describes who may see a file in its own terms: Microsoft Entra groups, people and sharing links, not the council's audiences.

This step builds the connector to that library through Microsoft Graph, the API over Microsoft 365, and plays Graph with recorded responses, so no tenant and no account are needed.

## Theory

**The delta query.** Graph's [driveItem delta](https://learn.microsoft.com/en-us/graph/api/driveitem-delta?view=graph-rest-1.0) is the change feed for a document library (a *drive*). The first call, `GET /drives/{drive-id}/root/delta`, starts a full sync. Each response holds a page of items, in `value`, and one of two links:

- `@odata.nextLink`: there are more pages now. Call it next.
- `@odata.deltaLink`: this was the last page. Keep this link; calling it later gives what changed since.

The delta link is step 3.1's cursor. Microsoft's guidance is to keep calling the next link until there is none, and only then apply the changes. So `sync` returns nothing until the last page has arrived: if page two fails, the caller still has its old delta link, and asks again from there. A page with neither link is a broken response, and `sync` refuses it rather than guess.

**What the feed says, and does not.** The page on Microsoft Learn spells out the rules that the code follows:

- A deleted item comes with a `deleted` facet, and can come without its name: the page's table lists `name` as left out of a delete in OneDrive for Business, which runs on SharePoint. Track items by their `id`, never by name or path.
- The same item can appear more than once in one feed; the last occurrence counts.
- The feed gives the latest state of each item, not every change.
- Folders appear too. They are not documents, so they are left out.
- The council names each file with its document id first, "POL-HSG-014 Housing allocations policy.pdf". A file whose name does not start with an id is reported, and delivered as a delete: if it was renamed away from its id, the index drops it, and a delete of something the index never had changes nothing.

**Throttling: 429 and Retry-After.** When a caller sends too much, Graph answers 429 Too Many Requests ([Microsoft Graph throttling guidance](https://learn.microsoft.com/en-us/graph/throttling)) with a `Retry-After` header: the number of seconds to wait. Microsoft's advice is to wait exactly that long and try again, and, when the header is missing, to back off exponentially: here 1, 2, 4 and 8 seconds. Microsoft's [best practices for discovering files and detecting changes at scale](https://learn.microsoft.com/en-us/onedrive/developer/rest-api/concepts/scan-guidance) add that SharePoint throttles with 429 *or* 503, and that apps that call back before the Retry-After time are blocked. So `get_json` treats a 503 that carries Retry-After as throttling too, and never cuts a wait short: a Retry-After longer than a minute, the longest this connector waits in one go, raises `Throttled` at once, so the caller comes back after the time Graph asked for. It also gives up after five attempts, so a sync never hangs for ever. It retries nothing else. Course 1 teaches retries in general in [retries with tenacity](https://github.com/IcodeNet/icode-course-fde-python/blob/main/course/exercises/46/README.md); here the rule is Graph's own. The wait goes through a `sleep` function that the test replaces, so the tests run in a fraction of a second and check every wait.

**An expired delta link: 410 Gone.** When Graph can no longer answer from an old delta link, it answers `410 Gone`, with a `Location` header that starts a new full sync. That is step 3.1's `ResyncRequired`. The caller runs the full sync and compares it with the index, deletes included: anything the index has that the full sync does not is gone.

**Permissions in Graph's terms.** [Listing an item's permissions](https://learn.microsoft.com/en-us/graph/api/driveitem-list-permissions?view=graph-rest-1.0) gives the *effective* permissions: those set on the file and those it inherits from its folders. Each is one of these:

- a grant to a group, in `grantedToV2.group`, with the group's object id, a long id that says nothing about what the group is;
- a grant to one person, in `grantedToV2.user`, or in `grantedToV2.siteUser`, SharePoint's own record of a person;
- a grant to a SharePoint *site group*, in `grantedToV2.siteGroup`: a group that belongs to one site, such as "Policies Members", and is not a Microsoft Entra group;
- a sharing link ([sharingLink resource type](https://learn.microsoft.com/en-us/graph/api/resources/sharinglink?view=graph-rest-1.0)), whose `scope` is `anonymous` (anyone with the link), `organization` (anyone signed in to the council's tenant), `existingAccess` or `users`.

**The group map: the council's decision, written down.** The search knows only audiences and council groups. `GROUP_MAP` turns a group's object id into one of them, and the council's records manager signs it off. Two groups stand for audiences: "Acme published documents" means public, and "Acme all staff" means officers. Everything that is not a mapped group grants nothing in search:

- A **sharing link** says who holds a URL, not who is in a group. An anonymous link sent to one contractor does not publish a paper to every resident, so the connector never reads a link as "public".
- A **grant to one person** cannot be expressed in the council's groups.
- An **unknown group** might be anyone.

Each is reported by permission id, so that the records manager can add a group to the map or fix the file. A long list of permissions can come in pages, like the delta feed, and the connector reads every page: a page left out would hide a grant. The revision the connector delivers is the file's eTag, Graph's marker of its version, together with the access the map gives it.

**A change to the map needs a full sync.** A delta link brings only the files that changed in SharePoint. If the records manager corrects the map, say "Acme published documents" was mapped by mistake, the files that did not change would keep their old access in the index. So the connector's cursor is a fingerprint of the map followed by the delta link. A cursor made under another map raises `ResyncRequired`: the caller runs a full sync, which reads every file's permissions through the new map, and compares it with the index, as step 3.1 describes.

Two files can claim the same council id, such as "POL-HSG-014 Housing allocations policy.pdf" and a copy saved beside it with other permissions. Both are delivered, because the index keeps documents by store and item id, and the sync lists the clash in `duplicates` for the records manager to settle. The contract's `Batch` carries only changes, so `GraphConnector` keeps the whole result of its last sync in `report`: the unmapped grants, the skipped names and the duplicate ids, which go to the records manager after each sync. A file with no mapped group at all is restricted to nobody: step 0.1's deny by default. Search therefore shows a document to fewer people than SharePoint may, never to more. "All staff" together with another group becomes "restricted", with `officers` among the allowed groups, so both may see it under step 0.1's rule.

**Permission changes in the feed.** A narrowed audience must reach the index as surely as an edit. Microsoft Learn's delta page, in its section on scanning permissions, describes the header the connector sends: `Prefer: deltashowremovedasdeleted, deltatraversepermissiongaps, deltashowsharingchanges`. With it, an item that appears in the feed because its permissions changed carries the annotation `@microsoft.graph.sharedChanged`; the first two values must come with the third; and the connector's app registration needs the `Sites.FullControl.All` permission, which the council's administrators grant. The connector does not rely on the annotation: it reads the permissions again for every file in the feed, so whatever brings a file into the feed also brings its current permissions. What the feed does not promise is that a permission change on a *folder* brings every file under it: Microsoft's scanning guidance says the delta response includes only items with direct changes to their content or metadata, and their parent folders. So production adds a safety net: a full sync on a schedule, say each night, compared with the index, which [Module 4](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/docs/course-plan.md) applies like any other batch of changes.

**Content.** A file's bytes come from `/items/{id}/content`, which answers `302 Found` with a short-lived download link. The given client follows redirects.

## Check questions

```question
id: when-delta-link
prompt: The full sync has three pages. Page 2 fails with a 503. What should the connector have saved as its cursor?
options:
  - The next link from page 1, so that it can carry on from page 2
  - Nothing new; the caller keeps its old delta link and asks again
answer: Nothing new; the caller keeps its old delta link and asks again
explanation: >-
  Changes count only once the last page has arrived, and only the delta link marks the end. Asking again from the old
  link may repeat some changes, which step 3.1's at-least-once rule allows.
```

```question
id: retry-after
prompt: Graph answers 429 with a Retry-After header of 7. What does get_json do?
options:
  - Tries again at once, up to five times
  - Waits 7 seconds, then tries again
  - Waits 1 second, because it is the first retry
answer: Waits 7 seconds, then tries again
explanation: >-
  Microsoft's guidance is to wait the time the header asks for. The doubling back-off is only for a 429 that comes
  without a usable Retry-After.
```

```question
id: anonymous-link
prompt: A councillor's draft has an anonymous sharing link, sent to one contractor. What audience does the connector give it in search?
options:
  - Public, because anyone with the link may open it
  - Only what its mapped groups allow; the link grants nothing in search, and is reported
answer: Only what its mapped groups allow; the link grants nothing in search, and is reported
explanation: >-
  A link says who holds a URL. Search would show the draft to every resident, who never had the link. Publication is
  the council's decision, made with the published-documents group.
```

```question
id: deleted-name
prompt: Why does the connector track SharePoint items by their id and not by their file name?
answer: >-
  A deleted item comes without its name, and a file can be renamed or moved. Only the id stays the same for the life
  of the item, so only the id finds the right document to update or delete.
explanation: >-
  Microsoft Learn's delta page says it plainly: when using delta, always track items by id.
```

## Hands-on

`main.py` holds the settings (`DELTA_URL`, `PREFER`, `GROUP_MAP`), `recorded`, which plays a scenario of `graph.json` through httpx's `MockTransport` ([course 1 step 3.2](https://github.com/IcodeNet/icode-course-fde-python/blob/main/course/exercises/32/README.md) teaches it), `graph_client`, `retry_after`, and `GraphConnector`, which offers step 3.1's contract. Write three functions, and read `test_main.py` first:

- `get_json(client, url, sleep)` returns the body, waits on 429, and raises `ResyncRequired` on 410.
- `access_from_permissions(permissions, group_map)` returns the access and what it could not map.
- `sync(client, url, sleep)` reads every page, keeps the last occurrence of each item, and returns the changes with the delta link.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/32   # this step's folder: 32 is step 3.2
python main.py
```

It runs the full sync, with one 429 on the way, then the later sync from the saved delta link: a deleted policy, a permission change and a new file.

## Recap and next

The policy library now arrives through the contract: every page read before anything counts, waits as long as Graph asks, a fresh start when a link expires, and permissions mapped only through the council's table, with what could not be mapped reported. **Next:** step 3.3 reads the committee system's export, where a paper's audience changes by date.
