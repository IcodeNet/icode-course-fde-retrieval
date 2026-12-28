"""Tests for step 3.2. Recorded Microsoft Graph responses in graph.json, played by httpx.MockTransport; no network,
no tenant, no key, and no real waiting: `sleep` only records what it is asked to wait."""

import httpx
import pytest
from connector import Access, ResyncRequired

from main import (
    DELTA_URL,
    GRAPH,
    GROUP_MAP,
    MAX_ATTEMPTS,
    MAX_WAIT,
    PREFER,
    GraphConnector,
    Throttled,
    access_from_permissions,
    get_json,
    graph_client,
    is_delta_link,
    map_hash,
    recorded,
    sync,
)

WST = "01ACMEWST002AAAAAAAAAAAAAAAAAAAAA1"
HR = "01ACMEHRPOL021AAAAAAAAAAAAAAAAAAA2"
DRAFT = "01ACMEDRAFTPKG001AAAAAAAAAAAAAAAA3"
PROP = "01ACMECABPROP001AAAAAAAAAAAAAAAAA4"
NOTES = "01ACMEMEETINGNOTESAAAAAAAAAAAAAAA5"
HSG = "01ACMEPOLHSG014AAAAAAAAAAAAAAAAAA6"
STAFF = "6f1c2a10-7c1e-4b55-9d6a-5d0a00000002"
POLICY = "6f1c2a10-7c1e-4b55-9d6a-5d0a00000003"
PUBLISHED = "6f1c2a10-7c1e-4b55-9d6a-5d0a00000001"


class Clock:
    def __init__(self):
        self.waits = []

    def __call__(self, seconds):
        self.waits.append(seconds)


def scripted(*responses):
    """A transport that answers every request with the next of `responses`, and the requests it saw."""
    seen = []
    queue = list(responses)

    def handle(request):
        seen.append(request)
        return queue.pop(0) if len(queue) > 1 else queue[0]

    return httpx.MockTransport(handle), seen


def throttled(retry_after=None):
    if isinstance(retry_after, bytes):  # a header that is not ASCII, as a server can send it
        return httpx.Response(429, headers=[(b"Retry-After", retry_after)], json={"error": {"code": "TooManyRequests"}})
    headers = {} if retry_after is None else {"Retry-After": retry_after}
    return httpx.Response(429, headers=headers, json={"error": {"code": "TooManyRequests"}})


def group(gid, pid="perm-1"):
    return {"id": pid, "roles": ["read"], "grantedToV2": {"group": {"id": gid, "displayName": "A group"}}}


@pytest.fixture
def first():
    transport, seen = recorded("first")
    clock = Clock()
    with graph_client(transport) as client:
        yield sync(client, DELTA_URL, clock), seen, clock


# get_json: throttling, expiry and errors.


def test_a_200_gives_the_body():
    transport, _ = scripted(httpx.Response(200, json={"value": []}))
    with graph_client(transport) as client:
        assert get_json(client, DELTA_URL, Clock()) == {"value": []}


def test_a_429_waits_the_retry_after_seconds_then_tries_again():
    transport, seen = scripted(throttled("7"), httpx.Response(200, json={"ok": True}))
    clock = Clock()
    with graph_client(transport) as client:
        assert get_json(client, DELTA_URL, clock) == {"ok": True}
    assert clock.waits == [7.0] and len(seen) == 2


def test_without_retry_after_the_wait_doubles():
    transport, _ = scripted(throttled(), throttled("soon"), throttled(b"\xb2"), httpx.Response(200, json={}))
    clock = Clock()
    with graph_client(transport) as client:
        get_json(client, DELTA_URL, clock)
    assert clock.waits == [1.0, 2.0, 4.0]


def test_a_wait_longer_than_the_cap_gives_up_at_once_instead_of_calling_back_early():
    transport, seen = scripted(throttled("3600"), httpx.Response(200, json={}))
    clock = Clock()
    with graph_client(transport) as client, pytest.raises(Throttled, match="asks to wait 3600 seconds"):
        get_json(client, DELTA_URL, clock)
    assert clock.waits == [] and len(seen) == 1


def test_a_wait_at_the_cap_is_waited():
    transport, _ = scripted(throttled(str(int(MAX_WAIT))), httpx.Response(200, json={}))
    clock = Clock()
    with graph_client(transport) as client:
        get_json(client, DELTA_URL, clock)
    assert clock.waits == [MAX_WAIT]


def test_a_503_with_retry_after_is_throttling():
    busy = httpx.Response(503, headers={"Retry-After": "4"}, json={"error": {"code": "serviceNotAvailable"}})
    transport, seen = scripted(busy, httpx.Response(200, json={"ok": True}))
    clock = Clock()
    with graph_client(transport) as client:
        try:
            body = get_json(client, DELTA_URL, clock)
        except httpx.HTTPStatusError:
            pytest.fail("a 503 with Retry-After was treated as an error, not as throttling")
    assert body == {"ok": True}
    assert clock.waits == [4.0] and len(seen) == 2


def test_throttled_every_time_gives_up_after_the_last_attempt():
    transport, seen = scripted(throttled("2"))
    clock = Clock()
    with graph_client(transport) as client, pytest.raises(Throttled, match=f"after {MAX_ATTEMPTS} attempts"):
        get_json(client, DELTA_URL, clock)
    assert len(seen) == MAX_ATTEMPTS and clock.waits == [2.0] * (MAX_ATTEMPTS - 1)


def test_an_expired_delta_link_asks_for_a_resync_with_the_new_link():
    transport, _ = recorded("expired")
    with graph_client(transport) as client, pytest.raises(ResyncRequired, match="token=acme-resync-1"):
        get_json(client, f"{DELTA_URL}?token=acme-delta-0", Clock())


@pytest.mark.parametrize("status", [400, 401, 403, 404, 500, 503])
def test_other_errors_raise_without_a_retry(status):
    transport, seen = scripted(httpx.Response(status, json={"error": {"code": "x"}}))
    with graph_client(transport) as client, pytest.raises(httpx.HTTPStatusError):
        get_json(client, DELTA_URL, Clock())
    assert len(seen) == 1


# access_from_permissions: only the council's mapped groups grant anything.


def test_a_published_group_makes_a_document_public():
    assert access_from_permissions([group(PUBLISHED), group(POLICY)], GROUP_MAP).access == Access(audience="public")


def test_all_staff_alone_is_the_officers_audience():
    assert access_from_permissions([group(STAFF)], GROUP_MAP).access == Access(audience="officers")


def test_all_staff_with_another_group_lets_both_in():
    mapped = access_from_permissions([group(POLICY), group(STAFF), group(POLICY, "perm-2")], GROUP_MAP)
    assert mapped.access == Access(audience="restricted", allowed=("officers", "team:policy"))


def test_nothing_mapped_means_nobody():
    mapped = access_from_permissions([], GROUP_MAP)
    assert mapped.access == Access(audience="restricted", allowed=())


def test_links_people_and_unknown_groups_grant_nothing_and_are_reported():
    permissions = [
        {"id": "p1", "roles": ["read"], "link": {"type": "view", "scope": "anonymous"}},
        {"id": "p2", "roles": ["read"], "link": {"type": "view", "scope": "organization"}},
        {"id": "p3", "roles": ["owner"], "grantedToV2": {"user": {"id": "u1", "displayName": "Officer 101"}}},
        group("6f1c2a10-7c1e-4b55-9d6a-5d0a000000ff", "p4"),
        {"id": "p5", "roles": ["read"], "grantedToV2": {"application": {"id": "a1"}}},
        {"id": "p6", "roles": ["read"], "grantedToV2": {"siteGroup": {"id": "7", "displayName": "Policies Members"}}},
        {"id": "p7", "roles": ["read"], "grantedToV2": {"siteUser": {"id": "14", "displayName": "Officer 101"}}},
    ]
    mapped = access_from_permissions(permissions, GROUP_MAP)
    assert mapped.access == Access(audience="restricted", allowed=())
    assert mapped.unmapped == (
        "p1: link anonymous",
        "p2: link organization",
        "p3: user",
        "p4: group 6f1c2a10-7c1e-4b55-9d6a-5d0a000000ff",
        "p5: other",
        "p6: site group 7",
        "p7: site user",
    )


def test_an_anonymous_link_does_not_make_a_document_public():
    permissions = [{"id": "p1", "roles": ["read"], "link": {"type": "view", "scope": "anonymous"}}, group(POLICY)]
    assert access_from_permissions(permissions, GROUP_MAP).access == Access(
        audience="restricted", allowed=("team:policy",)
    )


# sync: every page, then the changes.


def test_a_full_sync_follows_every_page_and_keeps_the_delta_link(first):
    result, seen, _ = first
    delta = [str(r.url) for r in seen if "/root/delta" in str(r.url)]
    assert delta == [DELTA_URL, f"{DELTA_URL}?token=acme-page-2", f"{DELTA_URL}?token=acme-page-2"]
    assert result.delta_link == f"{DELTA_URL}?token=acme-delta-1"


def test_the_throttled_page_was_waited_for(first):
    assert first[2].waits == [3.0]


def test_every_request_asks_for_permission_changes_in_the_feed(first):
    assert all(r.headers["Prefer"] == PREFER for r in first[1])


def test_folders_are_left_out_and_files_come_in_order_of_id(first):
    result, _, _ = first
    assert [(c.kind, c.source_id) for c in result.changes] == [
        ("upsert", PROP),
        ("upsert", DRAFT),
        ("upsert", HR),
        ("delete", NOTES),
        ("upsert", WST),
    ]


def test_each_file_has_its_council_id_title_and_access(first):
    documents = {c.source_id: c.document for c in first[0].changes}
    prop = documents[PROP]
    assert (prop.source, prop.document_id, prop.title) == ("sharepoint", "CAB-2026-PROP-001", "Property paper 1")
    assert prop.access == Access(audience="restricted", allowed=("committee:cabinet", "service:property"))
    assert prop.content_type == "application/pdf"
    assert documents[WST].access == Access(audience="public")
    assert documents[HR].access == Access(audience="officers")


def test_an_item_seen_twice_counts_as_its_last_occurrence(first):
    documents = {c.source_id: c.document for c in first[0].changes}
    assert documents[HR].revision.startswith('"{B2},2"')


def test_a_name_without_a_council_id_is_a_delete_and_reported(first):
    result, _, _ = first
    assert ("delete", NOTES) in [(c.kind, c.source_id) for c in result.changes]
    assert result.skipped == (f"{NOTES}: the name does not start with a council document id",)


def test_a_file_renamed_away_from_its_council_id_is_deleted():
    renamed = {"id": HSG, "name": "Meeting notes.pdf", "eTag": '"{F2},2"', "file": {"mimeType": "application/pdf"}}
    transport, _ = scripted(httpx.Response(200, json={"value": [renamed], "@odata.deltaLink": f"{DELTA_URL}?token=x"}))
    with graph_client(transport) as client:
        result = sync(client, DELTA_URL, Clock())
    assert [(c.kind, c.source_id) for c in result.changes] == [("delete", HSG)]


def test_the_revision_changes_when_the_group_map_does(monkeypatch):
    import main

    def revisions():
        transport, _ = recorded("first")
        with graph_client(transport) as client:
            return {c.source_id: c.document.revision for c in sync(client, DELTA_URL, Clock()).changes if c.document}

    before = revisions()
    monkeypatch.setattr(main, "GROUP_MAP", {k: v for k, v in GROUP_MAP.items() if v != "public"})
    after = revisions()
    assert before[WST] != after[WST] and before[HR] == after[HR]


def test_permissions_that_grant_nothing_are_reported_per_item(first):
    unmapped = first[0].unmapped
    assert unmapped[PROP] == ("perm-prop-3: group 6f1c2a10-7c1e-4b55-9d6a-5d0a000000ff",)
    assert unmapped[DRAFT] == ("d0e1f2a3-link-org: link organization",)
    assert sorted(unmapped) == sorted([PROP, DRAFT, HR, WST])


def test_permissions_are_read_once_per_file(first):
    asked = [str(r.url) for r in first[1] if str(r.url).endswith("/permissions")]
    assert sorted(asked) == sorted(
        f"{GRAPH}/drives/b!acme-policies/items/{i}/permissions" for i in (PROP, DRAFT, HR, WST)
    )


def test_a_later_sync_brings_a_delete_a_permission_change_and_a_new_file():
    transport, _ = recorded("later")
    with graph_client(transport) as client:
        result = sync(client, f"{DELTA_URL}?token=acme-delta-1", Clock())
    assert [(c.kind, c.source_id) for c in result.changes] == [("upsert", DRAFT), ("upsert", HSG), ("delete", WST)]
    draft = result.changes[0].document
    assert draft.access == Access(audience="restricted", allowed=("officers", "team:policy"))
    assert result.changes[2].document is None
    assert result.delta_link == f"{DELTA_URL}?token=acme-delta-2"


def test_a_failure_on_a_later_page_gives_no_delta_link():
    transport, _ = recorded("broken")
    with graph_client(transport) as client, pytest.raises(httpx.HTTPStatusError):
        sync(client, DELTA_URL, Clock())


def test_a_page_with_no_link_at_all_is_refused():
    transport, _ = scripted(httpx.Response(200, json={"value": []}))
    with graph_client(transport) as client, pytest.raises(ValueError, match="no next link and no delta link"):
        sync(client, DELTA_URL, Clock())


def test_an_expired_link_during_a_sync_asks_for_a_resync():
    transport, _ = recorded("expired")
    with graph_client(transport) as client, pytest.raises(ResyncRequired):
        sync(client, f"{DELTA_URL}?token=acme-delta-0", Clock())


# The connector keeps step 3.1's contract where it can be checked offline.


@pytest.mark.parametrize(
    ("link", "ours"),
    [
        (f"{DELTA_URL}?token=acme-delta-1", True),
        ("https://graph.microsoft.com:443/v1.0/drives/b!acme-policies/root/delta?token=x", True),
        ("https://graph.microsoft.com:8443/v1.0/drives/b!acme-policies/root/delta?token=x", False),
        ("http://graph.microsoft.com/v1.0/drives/b!acme-policies/root/delta?token=x", False),
        ("https://graph.example/v1.0/drives/b!acme-policies/root/delta?token=x", False),
        (DELTA_URL + "-foreign?token=x", False),
        ("https://[::1", False),
    ],
)
def test_only_a_delta_link_of_this_library_is_ours(link, ours):
    assert is_delta_link(link) is ours


def cursor_for(link):
    return f"{map_hash(GROUP_MAP)} {link}"


def test_the_default_port_written_out_is_still_this_library():
    transport, _ = recorded("later")
    link = "https://graph.microsoft.com:443/v1.0/drives/b!acme-policies/root/delta?token=acme-delta-1"
    with graph_client(transport) as client:
        assert GraphConnector(client, Clock()).changes(cursor_for(link)).cursor == cursor_for(
            f"{DELTA_URL}?token=acme-delta-2"
        )


def test_the_connector_gives_one_batch_with_the_map_and_the_delta_link_as_cursor():
    transport, _ = recorded("first")
    with graph_client(transport) as client:
        batch = GraphConnector(client, Clock()).changes(None)
    assert batch.more is False and batch.cursor == cursor_for(f"{DELTA_URL}?token=acme-delta-1")
    assert len(batch.changes) == 5


def test_the_connector_keeps_the_last_sync_report_for_the_records_manager():
    transport, _ = recorded("first")
    with graph_client(transport) as client:
        connector = GraphConnector(client, Clock())
        assert connector.report is None
        connector.changes(None)
    assert connector.report is not None
    assert connector.report.unmapped[PROP] == ("perm-prop-3: group 6f1c2a10-7c1e-4b55-9d6a-5d0a000000ff",)
    assert connector.report.skipped == (f"{NOTES}: the name does not start with a council document id",)


def test_a_cursor_made_under_another_group_map_asks_for_a_resync(monkeypatch):
    import main

    transport, _ = recorded("first")
    with graph_client(transport) as client:
        cursor = GraphConnector(client, Clock()).changes(None).cursor
    remapped = {k: ("officers" if v == "public" else v) for k, v in GROUP_MAP.items()}
    for changed_map in ({k: v for k, v in GROUP_MAP.items() if v != "public"}, remapped):
        monkeypatch.setattr(main, "GROUP_MAP", changed_map)
        transport, seen = recorded("later")
        with graph_client(transport) as client, pytest.raises(ResyncRequired, match="another group map"):
            GraphConnector(client, Clock()).changes(cursor)
        assert seen == []


def test_permissions_are_read_past_the_first_page():
    pages = {
        f"{GRAPH}/drives/b!acme-policies/items/{HSG}/permissions": {
            "value": [group(POLICY, "perm-1")],
            "@odata.nextLink": f"{GRAPH}/drives/b!acme-policies/items/{HSG}/permissions?page=2",
        },
        f"{GRAPH}/drives/b!acme-policies/items/{HSG}/permissions?page=2": {"value": [group(STAFF, "perm-2")]},
        DELTA_URL: {
            "value": [{"id": HSG, "name": "POL-HSG-014 Housing.pdf", "eTag": "e", "file": {"mimeType": "x"}}],
            "@odata.deltaLink": f"{DELTA_URL}?token=x",
        },
    }
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=pages[str(request.url)]))
    with graph_client(transport) as client:
        result = sync(client, DELTA_URL, Clock())
    assert result.changes[0].document.access == Access(audience="restricted", allowed=("officers", "team:policy"))


def test_two_files_with_the_same_council_id_are_reported():
    item = {"name": "POL-HSG-014 Housing.pdf", "eTag": "e", "file": {"mimeType": "x"}}
    copy = {**item, "id": "COPY", "name": "POL-HSG-014 Housing (copy).pdf"}
    pages = {
        DELTA_URL: {"value": [{**item, "id": HSG}, copy], "@odata.deltaLink": f"{DELTA_URL}?token=x"},
    }
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json=pages.get(str(request.url), {"value": [group(POLICY)]}))
    )
    with graph_client(transport) as client:
        result = sync(client, DELTA_URL, Clock())
    assert result.duplicates == (f"POL-HSG-014: {HSG}, COPY",)
    assert len(result.changes) == 2


@pytest.mark.parametrize(
    "cursor",
    [
        "not-a-cursor-from-this-store",
        DELTA_URL + "-foreign?token=acme-delta-1",
        "https://graph.example/v1.0/drives/b!acme-policies/root/delta?token=acme-delta-1",
        "http://graph.microsoft.com/v1.0/drives/b!acme-policies/root/delta?token=acme-delta-1",
        "https://graph.microsoft.com:8443/v1.0/drives/b!acme-policies/root/delta?token=acme-delta-1",
        "https://[::1",
    ],
)
def test_the_connector_refuses_a_cursor_from_elsewhere(cursor):
    transport, seen = recorded("first")
    for attempt in (cursor, cursor_for(cursor)):
        with graph_client(transport) as client, pytest.raises(ResyncRequired):
            GraphConnector(client, Clock()).changes(attempt)
    assert seen == []


def test_content_follows_the_download_redirect():
    transport, _ = recorded("first")
    with graph_client(transport) as client:
        assert GraphConnector(client, Clock()).content(WST).startswith(b"Garden waste is collected")
