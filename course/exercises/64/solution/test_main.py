"""Tests for step 6.3. The passages of answers.py; no network: the sites are invented `.example` addresses, and no
test opens one."""

import pytest
from answers import PASSAGES

from main import PUBLIC_SITE, STAFF_SITE, Link, link_for, public_link, staff_link

RESIDENT: list[str] = []
OFFICER = ["officers"]
CABINET = ["committee:cabinet", "members"]


def passage(cited):
    return next(p for p in PASSAGES if p.cited == cited)


CHARGE = passage("POL-WST-002/v2#p2")
OLD_CHARGE = passage("POL-WST-002/v1#p2")
LONE_WORKING = passage("HR-POL-021/v3#p1")
DEPOT_SALE = passage("CAB-2026-11-07-06/v1#p1")
DECISION = passage("CAB-2026-11-07-05/v1#p1")


# public_link: the exact paragraph on the public site.


def test_a_public_policy_links_to_its_paragraph():
    assert public_link(CHARGE) == "https://www.acme-vale.example/policies/POL-WST-002#p2"


def test_a_public_committee_paper_links_to_the_committee_site():
    assert public_link(DECISION) == "https://democracy.acme-vale.example/papers/CAB-2026-11-07-05#p1"


@pytest.mark.parametrize("cited", ["HR-POL-021/v3#p1", "CAB-2026-11-07-06/v1#p1", "POL-WST-002/v1#p2"])
def test_what_is_not_public_and_current_has_no_public_link(cited):
    with pytest.raises(ValueError, match=f"{cited} is not on the public site"):
        public_link(passage(cited))


# staff_link: the source system, with the version.


def test_staff_links_name_the_system_and_the_version():
    assert staff_link(CHARGE) == "https://intranet.acme-vale.example/policies/POL-WST-002/v2#p2"
    assert staff_link(OLD_CHARGE) == "https://intranet.acme-vale.example/policies/POL-WST-002/v1#p2"
    assert staff_link(DEPOT_SALE) == "https://intranet.acme-vale.example/committee/CAB-2026-11-07-06/v1#p1"


def test_no_address_carries_a_title():
    # An address ends up in logs, browser history and shared links: it names the document by its id only.
    for p in PASSAGES:
        urls = [staff_link(p)] + ([public_link(p)] if p.audience == "public" and p.current else [])
        for url in urls:
            for word in p.title.lower().split():
                if len(word) > 3:
                    assert word not in url.lower(), (url, word)


# link_for: the link each person gets.


def test_a_resident_gets_the_public_link():
    assert link_for(CHARGE, RESIDENT) == Link(
        url="https://www.acme-vale.example/policies/POL-WST-002#p2",
        label="Garden waste collection policy, paragraph p2",
    )


def test_an_officer_gets_the_staff_link():
    assert link_for(CHARGE, OFFICER) == Link(
        url="https://intranet.acme-vale.example/policies/POL-WST-002/v2#p2",
        label="Garden waste collection policy, paragraph p2",
    )


def test_a_resident_gets_nothing_for_an_exempt_paper_not_even_its_title():
    assert link_for(DEPOT_SALE, RESIDENT) is None


def test_a_cabinet_member_gets_the_exempt_paper_in_the_committee_system():
    assert link_for(DEPOT_SALE, CABINET) == Link(
        url="https://intranet.acme-vale.example/committee/CAB-2026-11-07-06/v1#p1",
        label="Sale of the Mill Lane depot site, paragraph p1",
    )


def test_an_officers_procedure_is_not_linked_for_a_resident():
    assert link_for(LONE_WORKING, RESIDENT) is None
    assert link_for(LONE_WORKING, OFFICER).url == "https://intranet.acme-vale.example/policies/HR-POL-021/v3#p1"


def test_a_replaced_version_is_linked_only_for_staff_and_says_its_version():
    assert link_for(OLD_CHARGE, RESIDENT) is None
    assert link_for(OLD_CHARGE, OFFICER).label == "Garden waste collection policy, version 1, paragraph p2"


def test_every_link_a_resident_gets_is_on_the_public_site():
    for p in PASSAGES:
        link = link_for(p, RESIDENT)
        if link is not None:
            assert link.url.startswith(tuple(PUBLIC_SITE.values()))
            assert not link.url.startswith(STAFF_SITE)


@pytest.mark.parametrize("groups", [RESIDENT, OFFICER, CABINET, ["team:other"], ["COMMITTEE:CABINET"]])
def test_no_one_gets_a_link_to_what_they_may_not_see(groups):
    from answers import may_see

    for p in PASSAGES:
        if not may_see(p, groups):
            assert link_for(p, groups) is None


def test_a_group_that_is_not_staff_gets_the_public_link():
    # Staff are the officers, and the groups a passage allows. Any other group is a member of the public here.
    assert link_for(CHARGE, ["team:other"]).url == "https://www.acme-vale.example/policies/POL-WST-002#p2"
    assert link_for(DEPOT_SALE, ["committee:planning"]) is None
