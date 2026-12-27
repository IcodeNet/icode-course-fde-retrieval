"""Tests for step 0.1. Invented people and documents only: no database, no network, no key."""

from main import DOCUMENTS, PEOPLE, Document, Person, explain, may_see, visible

RESIDENT = Person(id="resident-1")
HOUSING = Person(id="officer-housing-1", groups=frozenset({"officers", "service:housing"}))
PROPERTY = Person(id="officer-property-1", groups=frozenset({"officers", "service:property"}))
CABINET = Person(id="councillor-cabinet-1", groups=frozenset({"members", "committee:cabinet"}))

WASTE = Document(id="POL-WST-002", title="Garden waste collection policy", audience="public")
LONE = Document(id="HR-POL-021", title="Lone working procedure", audience="officers")
DEPOT = Document(
    id="CAB-2026-11-07-06",
    title="Disposal of land at Mill Lane depot",
    audience="restricted",
    allowed=frozenset({"committee:cabinet", "service:property"}),
)
NOBODY = Document(id="DRAFT-PKG-001", title="Draft parking enforcement policy", audience="restricted")
TYPO = Document(id="LIC-FEES-2026", title="Taxi licensing fees", audience="Public")

# may_see: the council's rules, deny by default.


def test_everyone_may_see_a_public_document():
    for person in (RESIDENT, HOUSING, PROPERTY, CABINET):
        assert may_see(person, WASTE) is True


def test_only_officers_may_see_an_officers_document():
    assert may_see(HOUSING, LONE) is True
    assert may_see(RESIDENT, LONE) is False


def test_a_councillor_is_not_an_officer():
    # Councillors are elected members, in the group "members": an officers-only procedure is not for them.
    assert may_see(CABINET, LONE) is False


def test_a_restricted_document_needs_one_of_its_groups():
    assert may_see(PROPERTY, DEPOT) is True
    assert may_see(CABINET, DEPOT) is True


def test_being_an_officer_is_not_enough_for_a_restricted_document():
    assert may_see(HOUSING, DEPOT) is False


def test_a_resident_may_not_see_a_restricted_document():
    assert may_see(RESIDENT, DEPOT) is False


def test_a_restricted_document_with_no_groups_lets_nobody_in():
    for person in (RESIDENT, HOUSING, PROPERTY, CABINET):
        assert may_see(person, NOBODY) is False


def test_an_audience_the_council_does_not_use_lets_nobody_in():
    # "Public" with a capital letter is a mistake in the data. A mistake never makes a document more visible.
    for person in (RESIDENT, HOUSING, CABINET):
        assert may_see(person, TYPO) is False
    assert may_see(HOUSING, Document(id="X-1", title="x", audience="internal")) is False


def test_groups_are_compared_exactly():
    shouting = Person(id="officer-2", groups=frozenset({"Officers", "SERVICE:PROPERTY"}))
    assert may_see(shouting, LONE) is False
    assert may_see(shouting, DEPOT) is False


def test_allowed_groups_do_not_open_an_officers_document():
    # "allowed" belongs to restricted documents only; on an officers document it changes nothing.
    odd = Document(id="HR-POL-030", title="x", audience="officers", allowed=frozenset({"members"}))
    assert may_see(CABINET, odd) is False


# visible: keep the documents a person may see, in order.


def test_visible_keeps_what_each_person_may_see_in_order():
    documents = [DEPOT, WASTE, LONE, NOBODY, TYPO]
    assert visible(RESIDENT, documents) == [WASTE]
    assert visible(HOUSING, documents) == [WASTE, LONE]
    assert visible(PROPERTY, documents) == [DEPOT, WASTE, LONE]
    assert visible(CABINET, documents) == [DEPOT, WASTE]


def test_visible_reads_any_iterable_and_returns_a_list():
    assert visible(RESIDENT, iter([WASTE, LONE])) == [WASTE]
    assert visible(RESIDENT, []) == []


# explain: the reason, in words an information governance officer can check.


def test_explain_a_public_document():
    assert explain(RESIDENT, WASTE) == "resident-1 may see POL-WST-002: it is public."


def test_explain_an_officers_document():
    assert explain(HOUSING, LONE) == (
        "officer-housing-1 may see HR-POL-021: it is for officers, and officer-housing-1 is an officer."
    )
    assert explain(CABINET, LONE) == "councillor-cabinet-1 may not see HR-POL-021: it is for officers only."


def test_explain_a_restricted_document_names_the_matching_groups():
    assert explain(PROPERTY, DEPOT) == (
        "officer-property-1 may see CAB-2026-11-07-06: it is restricted, and officer-property-1 is in service:property."
    )
    both = Person(id="officer-3", groups=frozenset({"service:property", "committee:cabinet", "officers"}))
    assert explain(both, DEPOT) == (
        "officer-3 may see CAB-2026-11-07-06: it is restricted, "
        "and officer-3 is in committee:cabinet, service:property."
    )


def test_explain_a_refusal_names_the_allowed_groups_sorted():
    assert explain(HOUSING, DEPOT) == (
        "officer-housing-1 may not see CAB-2026-11-07-06: it is restricted to committee:cabinet, service:property."
    )


def test_explain_sorts_many_groups():
    groups = ["service:planning", "committee:audit", "service:legal", "committee:licensing", "team:policy"]
    groups += ["service:finance", "committee:cabinet", "service:property"]
    wide = Document(id="CAB-2026-12-01-04", title="x", audience="restricted", allowed=frozenset(groups))
    assert explain(RESIDENT, wide) == (
        "resident-1 may not see CAB-2026-12-01-04: it is restricted to " + ", ".join(sorted(groups)) + "."
    )


def test_explain_a_restricted_document_with_no_groups():
    assert explain(CABINET, NOBODY) == (
        "councillor-cabinet-1 may not see DRAFT-PKG-001: it is restricted, and no group is allowed."
    )


def test_explain_an_audience_the_council_does_not_use():
    assert explain(RESIDENT, TYPO) == (
        "resident-1 may not see LIC-FEES-2026: its audience 'Public' is not one the council uses."
    )


def test_explain_never_quotes_a_title():
    for person in (RESIDENT, HOUSING, PROPERTY, CABINET):
        for document in (WASTE, LONE, DEPOT, NOBODY, TYPO):
            assert document.title not in explain(person, document)


def test_explain_agrees_with_may_see():
    for person in (RESIDENT, HOUSING, PROPERTY, CABINET):
        for document in (WASTE, LONE, DEPOT, NOBODY, TYPO):
            assert (" may see " in explain(person, document)) is may_see(person, document)


def test_the_examples_run():
    for person in PEOPLE:
        for document in DOCUMENTS:
            assert explain(person, document).startswith(person.id)
