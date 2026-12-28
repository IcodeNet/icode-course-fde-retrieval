"""Step 3.2: SharePoint through Microsoft Graph. A delta-query connector, played by recorded Graph responses.

Run it with `python main.py`: it runs a full sync and then a later sync of acme-council's policy library from
graph.json, and shows the changes, the delta link it keeps, and the permissions it could not map.
"""

import hashlib
import json
import re
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import httpx
from connector import Access, Batch, Change, ResyncRequired, SourceDocument
from pydantic import BaseModel, ConfigDict

HERE = Path(__file__).resolve().parent
GRAPH = "https://graph.microsoft.com/v1.0"
DRIVE = "b!acme-policies"
# The first request of a full sync. Every later request uses a URL that Graph handed out.
DELTA_URL = f"{GRAPH}/drives/{DRIVE}/root/delta"
# Ask Graph to mark the items that appear in the delta feed because their permissions changed. The third value needs
# the first two, and all three need the Sites.FullControl.All permission (Microsoft Learn, driveItem delta).
PREFER = "deltashowremovedasdeleted, deltatraversepermissiongaps, deltashowsharingchanges"
MAX_ATTEMPTS = 5
# With no usable Retry-After header, wait 1, 2, 4, 8 seconds; never longer than MAX_WAIT for one wait.
BACKOFF_SECONDS = 1.0
MAX_WAIT = 60.0
# The council's own table: which Microsoft Entra group (by its object id) means which audience or council group.
# Written with the records manager and signed off; a group not in it grants nothing in search.
GROUP_MAP = {
    "6f1c2a10-7c1e-4b55-9d6a-5d0a00000001": "public",  # Acme published documents
    "6f1c2a10-7c1e-4b55-9d6a-5d0a00000002": "officers",  # Acme all staff
    "6f1c2a10-7c1e-4b55-9d6a-5d0a00000003": "team:policy",  # Acme policy team
    "6f1c2a10-7c1e-4b55-9d6a-5d0a00000004": "service:property",  # Acme property service
    "6f1c2a10-7c1e-4b55-9d6a-5d0a00000005": "committee:cabinet",  # Acme Cabinet members
}
# A file's name starts with the council's document id, then a space and the title: "POL-HSG-014 Housing allocations
# policy.pdf". The id has the shape the documents table accepts (step 1.2).
NAME = re.compile(r"^([A-Z0-9]+(?:-[A-Z0-9]+)*) (.+)\.[A-Za-z0-9]+$")

Json = dict[str, Any]


class Throttled(Exception):
    """Graph still answers 429 Too Many Requests after MAX_ATTEMPTS tries."""


class Mapped(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    access: Access
    unmapped: tuple[str, ...]


class SyncResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    changes: tuple[Change, ...]
    delta_link: str
    unmapped: dict[str, tuple[str, ...]]
    skipped: tuple[str, ...]
    duplicates: tuple[str, ...] = ()


def recorded(scenario: str, path: Path = HERE / "graph.json") -> tuple[httpx.MockTransport, list[httpx.Request]]:
    """A transport that plays the recorded responses of one scenario in graph.json, and the list of requests it saw.
    Given.

    Each URL has a list of responses, played in order; the last one repeats. A URL with no recording gets Graph's
    404 itemNotFound.
    """
    responses: dict[str, list[Json]] = json.loads(path.read_text(encoding="utf-8"))["scenarios"][scenario]
    seen: list[httpx.Request] = []
    played: dict[str, int] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        url = str(request.url)
        if url not in responses:
            return httpx.Response(
                404, json={"error": {"code": "itemNotFound", "message": "The resource could not be found."}}
            )
        index = min(played.get(url, 0), len(responses[url]) - 1)
        played[url] = index + 1
        answer = responses[url][index]
        body = answer["body"]
        content = b"" if body is None else body.encode("utf-8") if isinstance(body, str) else json.dumps(body).encode()
        return httpx.Response(answer["status"], headers=answer["headers"], content=content)

    return httpx.MockTransport(handle), seen


def graph_client(transport: httpx.BaseTransport) -> httpx.Client:
    """The client the connector uses. Given: a fake bearer token, the Prefer header, redirects followed (a download
    answers 302 Found with a short-lived URL), and a timeout. Course 1 Module 4 teaches the timeouts."""
    return httpx.Client(
        transport=transport,
        headers={"Authorization": "Bearer not-a-real-token", "Prefer": PREFER},
        follow_redirects=True,
        timeout=httpx.Timeout(10.0, connect=5.0),
    )


def retry_after(response: httpx.Response) -> float | None:
    """The wait that a Retry-After header asks for, in seconds, or None when it is missing or not a whole number of
    seconds written in the digits 0 to 9. Given."""
    value = response.headers.get("Retry-After", "").strip()
    return float(value) if value.isascii() and value.isdigit() else None


def revision_of(etag: str, access: Access) -> str:
    """The revision the connector delivers: Graph's eTag for the item and the access the group map gives it, so that
    the revision changes when either does, even when the map changes and the item does not. Given."""
    return f"{etag} {access.audience} {','.join(access.allowed)}".strip()


def is_delta_link(cursor: str) -> bool:
    """Whether a cursor is a delta link of this library: https, Graph's host on the default port (none written, or
    443), and DELTA_URL's path, whatever its query string. A cursor that is not a URL at all is not one. Given."""
    try:
        url = httpx.URL(cursor)
    except httpx.InvalidURL:
        return False
    base = httpx.URL(DELTA_URL)
    return (url.scheme, url.host, url.path) == (base.scheme, base.host, base.path) and url.port in (None, 443)


def is_throttled(response: httpx.Response) -> bool:
    """Whether Graph is throttling: 429, or 503 with a Retry-After header, as Microsoft's guidance for scanning
    SharePoint describes. A 503 without Retry-After is an outage, not throttling. Given."""
    return response.status_code == 429 or (response.status_code == 503 and "Retry-After" in response.headers)


def get_json(client: httpx.Client, url: str, sleep: Callable[[float], None]) -> Json:
    """GET `url` and return its JSON body, waiting and trying again while Graph throttles.

    - 200: the body.
    - Throttled (is_throttled): 429 Too Many Requests, or 503 Service Unavailable with a Retry-After header. Wait the
      Retry-After seconds, or with no usable header BACKOFF_SECONDS * 2 ** n for the n-th retry (1, 2, 4, 8), by
      calling `sleep`, then try again. A Retry-After longer than MAX_WAIT is never cut short: raise
      Throttled("Graph asks to wait <seconds> seconds, longer than <MAX_WAIT> seconds") at once, without waiting, so
      that the caller comes back later. After MAX_ATTEMPTS requests that were all throttled, raise
      Throttled("still throttled after <MAX_ATTEMPTS> attempts"), with no wait after the last one.
    - 410 Gone: the delta link has expired. Raise ResyncRequired with the response's Location header (a new link that
      starts a full sync) as its message.
    - Anything else: response.raise_for_status(), which raises httpx.HTTPStatusError. No retry.
    """
    for attempt in range(MAX_ATTEMPTS):
        response = client.get(url)
        if is_throttled(response):
            if attempt == MAX_ATTEMPTS - 1:
                break
            wait = retry_after(response)
            if wait is not None and wait > MAX_WAIT:
                raise Throttled(f"Graph asks to wait {wait:g} seconds, longer than {MAX_WAIT:g} seconds")
            sleep(BACKOFF_SECONDS * 2**attempt if wait is None else wait)
            continue
        if response.status_code == 410:
            raise ResyncRequired(response.headers.get("Location", ""))
        response.raise_for_status()
        body: Json = response.json()
        return body
    raise Throttled(f"still throttled after {MAX_ATTEMPTS} attempts")


def access_from_permissions(permissions: list[Json], group_map: dict[str, str]) -> Mapped:
    """Who may see an item in search, from its Graph permissions and the council's group map.

    Only a group grant counts: a permission whose grantedToV2 has a "group" whose id is in `group_map`. Its value is
    "public", "officers" or a council group. Everything else grants nothing, and is listed in `unmapped`, in the
    order given, as "<permission id>: <reason>":
    - a sharing link: "link <its scope>" (a link says who holds a URL, not who is in a group);
    - a grant to one person: "user" (Graph's user), or "site user" (SharePoint's own record of a person);
    - a SharePoint site group, which belongs to one site and is not a Microsoft Entra group: "site group <its id>";
    - a group not in the map: "group <its id>";
    - anything else: "other".

    The access: "public" if any mapped value is "public"; "officers" if the mapped values are exactly {"officers"};
    otherwise "restricted", with the sorted mapped values, without repeats, as the allowed groups ("officers" among
    them when it is mapped: step 0.1's rule lets every officer in). No mapped grant at all is "restricted" with no
    allowed groups: nobody (deny by default).
    """
    mapped: set[str] = set()
    unmapped: list[str] = []
    for permission in permissions:
        granted = permission.get("grantedToV2") or {}
        group_id = (granted.get("group") or {}).get("id")
        if group_id in group_map:
            mapped.add(group_map[group_id])
        elif "link" in permission:
            unmapped.append(f"{permission['id']}: link {permission['link'].get('scope')}")
        elif "user" in granted:
            unmapped.append(f"{permission['id']}: user")
        elif "siteUser" in granted:
            unmapped.append(f"{permission['id']}: site user")
        elif "siteGroup" in granted:
            unmapped.append(f"{permission['id']}: site group {granted['siteGroup'].get('id')}")
        elif group_id is not None:
            unmapped.append(f"{permission['id']}: group {group_id}")
        else:
            unmapped.append(f"{permission['id']}: other")
    if "public" in mapped:
        access = Access(audience="public")
    elif mapped == {"officers"}:
        access = Access(audience="officers")
    else:
        access = Access(audience="restricted", allowed=tuple(sorted(mapped)))
    return Mapped(access=access, unmapped=tuple(unmapped))


def all_permissions(client: httpx.Client, item_id: str, sleep: Callable[[float], None]) -> list[Json]:
    """Every permission of an item, following "@odata.nextLink" if Graph pages the list. Given. A page left out would
    only narrow who may see the item, never widen it, but it would still be wrong."""
    url: str | None = f"{GRAPH}/drives/{DRIVE}/items/{item_id}/permissions"
    found: list[Json] = []
    while url is not None:
        page = get_json(client, url, sleep)
        found.extend(page.get("value", []))
        url = page.get("@odata.nextLink")
    return found


def duplicate_ids(changes: Sequence[Change]) -> tuple[str, ...]:
    """The council document ids that more than one item of this sync claims: "<document id>: <item ids, sorted,
    joined by ', '>", in order of document id. Given. The index keys documents by store and item id, so both are kept;
    the records manager decides which is the council's."""
    items: dict[str, list[str]] = {}
    for change in changes:
        if change.document is not None:
            items.setdefault(change.document.document_id, []).append(change.source_id)
    return tuple(f"{doc}: {', '.join(sorted(ids))}" for doc, ids in sorted(items.items()) if len(ids) > 1)


def sync(client: httpx.Client, url: str, sleep: Callable[[float], None]) -> SyncResult:
    """Read every page of the delta feed from `url`, then turn the items into changes.

    1. Pages: get_json each URL; follow "@odata.nextLink" until a page has "@odata.deltaLink" instead, which is the
       result's delta_link. A page with neither raises ValueError("a delta page has no next link and no delta link").
       Nothing is returned before the last page has arrived, so a failure on any page leaves the caller's saved
       delta link as it was.
    2. Items: the same item id can appear more than once; the last occurrence counts. Then, in order of item id:
       - an item with a "deleted" facet is Change(kind="delete") (a deleted item can come without its name);
       - an item without a "file" facet (a folder, the root) is left out;
       - a file whose name does not match NAME is Change(kind="delete"), and listed in `skipped` as
         "<item id>: the name does not start with a council document id": if it was delivered under a council id
         before and has been renamed, the index must drop it, and a delete of an item the index never had changes
         nothing;
       - any other file: its permissions from all_permissions (given), mapped by
         access_from_permissions with GROUP_MAP, and an upsert of SourceDocument(source="sharepoint", source_id=<item
         id>, document_id and title from NAME, revision=revision_of(<its eTag>, access), content_type=<its file's
         mimeType>, access). Its unmapped permissions, if any, go in `unmapped` under the item id.
    3. `duplicates` is duplicate_ids(changes) (given): the council ids that more than one item claims.
    """
    items: dict[str, Json] = {}
    while True:
        page = get_json(client, url, sleep)
        for item in page.get("value", []):
            items[item["id"]] = item
        if "@odata.nextLink" in page:
            url = page["@odata.nextLink"]
        elif "@odata.deltaLink" in page:
            delta_link: str = page["@odata.deltaLink"]
            break
        else:
            raise ValueError("a delta page has no next link and no delta link")
    changes: list[Change] = []
    unmapped: dict[str, tuple[str, ...]] = {}
    skipped: list[str] = []
    for item_id in sorted(items):
        item = items[item_id]
        if "deleted" in item:
            changes.append(Change(kind="delete", source_id=item_id))
            continue
        if "file" not in item:
            continue
        match = NAME.match(item.get("name", ""))
        if match is None:
            skipped.append(f"{item_id}: the name does not start with a council document id")
            changes.append(Change(kind="delete", source_id=item_id))
            continue
        permissions = all_permissions(client, item_id, sleep)
        mapped = access_from_permissions(permissions, GROUP_MAP)
        if mapped.unmapped:
            unmapped[item_id] = mapped.unmapped
        document = SourceDocument(
            source="sharepoint",
            source_id=item_id,
            document_id=match.group(1),
            title=match.group(2),
            revision=revision_of(item["eTag"], mapped.access),
            content_type=item["file"]["mimeType"],
            access=mapped.access,
        )
        changes.append(Change(kind="upsert", source_id=item_id, document=document))
    return SyncResult(
        changes=tuple(changes),
        delta_link=delta_link,
        unmapped=unmapped,
        skipped=tuple(skipped),
        duplicates=duplicate_ids(changes),
    )


def map_hash(group_map: dict[str, str]) -> str:
    """A fingerprint of the group map: the first 16 hex digits of the SHA-256 of its JSON, with sorted keys. Given."""
    return hashlib.sha256(json.dumps(group_map, sort_keys=True).encode("utf-8")).hexdigest()[:16]


class GraphConnector:
    """Step 3.1's contract over the policy library. Given. One Batch holds every page, because Graph's changes count
    only once the last page has arrived.

    The cursor is "<map_hash(GROUP_MAP)> <delta link>". A delta link brings only the items that changed in
    SharePoint, so a change to the group map would never reach the files that did not. A cursor made under another
    map raises ResyncRequired: the caller runs a full sync, which reads every file's permissions through the new map,
    and compares it with the index."""

    name = "sharepoint"

    def __init__(self, client: httpx.Client, sleep: Callable[[float], None]) -> None:
        self.client, self.sleep = client, sleep
        # The last sync's whole result, for the records manager's report: unmapped grants, skipped names and
        # duplicate council ids. The contract's Batch carries only the changes.
        self.report: SyncResult | None = None

    def changes(self, cursor: str | None) -> Batch:
        fingerprint = map_hash(GROUP_MAP)
        link = DELTA_URL
        if cursor is not None:
            saved, _, link = cursor.partition(" ")
            if saved != fingerprint:
                raise ResyncRequired("the cursor was made under another group map, or is not one of ours")
            if not is_delta_link(link):
                raise ResyncRequired("the cursor is not a delta link of this library")
        result = sync(self.client, link, self.sleep)
        self.report = result
        return Batch(changes=result.changes, cursor=f"{fingerprint} {result.delta_link}", more=False)

    def content(self, source_id: str) -> bytes:
        response = self.client.get(f"{GRAPH}/drives/{DRIVE}/items/{source_id}/content")
        response.raise_for_status()
        return response.content


def no_wait(seconds: float) -> None:
    print(f"  (Graph asked us to wait {seconds:g} seconds; the recorded run does not wait)")


if __name__ == "__main__":
    for scenario, start in (("first", DELTA_URL), ("later", f"{DELTA_URL}?token=acme-delta-1")):
        transport, seen = recorded(scenario)
        with graph_client(transport) as client:
            print(f"\n{scenario.capitalize()} sync")
            result = sync(client, start, no_wait)
            for change in result.changes:
                doc = change.document
                print(" ", change.kind, change.source_id, doc and (doc.document_id, doc.access.model_dump()))
            print("  Delta link to keep:", result.delta_link)
            print("  Not mapped:", result.unmapped)
            print("  Skipped:", result.skipped)
