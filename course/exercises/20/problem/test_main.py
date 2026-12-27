"""Tests for step 2.1. Each test gets a fresh schema in PGlite (conftest.py) with the council's groups and documents."""

import itertools

import psycopg
import pytest

from main import create_council, groups_of, may_see_function, unknown_groups, visible_documents

RESIDENT: list[str] = []
HOUSING = ["officers", "service:housing"]
PROPERTY = ["officers", "service:property"]
CABINET = ["committee:cabinet", "members"]
POLICY = ["officers", "team:policy"]


@pytest.fixture
def db(conn):
    create_council(conn)
    conn.execute(may_see_function())
    return conn


def may_see(db, audience, allowed, groups):
    return db.execute("SELECT may_see(%s, %s::text[], %s::text[])", (audience, allowed, groups)).fetchone()[0]


def step_0_1(audience, allowed, groups):
    """Step 0.1's rule in Python, the specification the SQL function must agree with."""
    groups = set(groups or [])
    if audience == "public":
        return True
    if audience == "officers":
        return "officers" in groups
    if audience == "restricted":
        return bool(groups & set(allowed))
    return False


# may_see_function: step 0.1's rule, in the database.

AUDIENCES = ["public", "officers", "restricted", "Public", "internal", ""]
ALLOWED = [[], ["committee:cabinet"], ["committee:cabinet", "service:property"], ["officers"]]
GROUP_SETS = [
    None,
    [],
    ["officers"],
    ["members", "committee:cabinet"],
    ["service:property"],
    ["Officers"],
    [None, "members"],
]


def test_the_sql_function_agrees_with_step_0_1(db):
    # Every combination of six audiences, four allowed lists and seven sets of groups: 168 cases.
    for audience, allowed, groups in itertools.product(AUDIENCES, ALLOWED, GROUP_SETS):
        assert may_see(db, audience, allowed, groups) is step_0_1(audience, allowed, groups), (
            audience,
            allowed,
            groups,
        )


def test_no_groups_at_all_is_a_resident_and_never_null(db):
    for audience in ("officers", "restricted", "internal"):
        assert may_see(db, audience, ["committee:cabinet"], None) is False
    assert may_see(db, "public", [], None) is True


def test_a_null_element_among_the_groups_never_makes_the_answer_null(db):
    # = ANY gives NULL, not false, when nothing matches and the array holds a NULL element; && skips NULL elements.
    assert may_see(db, "officers", [], [None, "members"]) is False
    assert may_see(db, "restricted", ["committee:cabinet"], [None, "members"]) is False
    assert may_see(db, "officers", [], [None, "officers"]) is True
    assert may_see(db, "restricted", ["committee:cabinet"], ["committee:cabinet", None]) is True


def test_the_function_is_immutable(db):
    [(volatility,)] = db.execute("SELECT provolatile FROM pg_proc WHERE proname = 'may_see'").fetchall()
    assert volatility == "i"


# groups_of: memberships from the table.


def test_an_officer_has_their_groups_sorted(db):
    assert groups_of(db, "officer-housing-1") == ["officers", "service:housing"]
    assert groups_of(db, "councillor-cabinet-1") == ["committee:cabinet", "members"]


def test_a_resident_has_no_groups(db):
    assert groups_of(db, "resident-1") == []


def test_a_membership_of_a_group_that_does_not_exist_is_refused(db):
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        db.execute("INSERT INTO memberships VALUES ('officer-housing-1', 'service:housng')")


@pytest.mark.parametrize("name", ["Officers", "service:", "service:Housing", "service housing", ""])
def test_a_group_name_must_follow_the_pattern(db, name):
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("INSERT INTO groups VALUES (%s)", (name,))


# visible_documents: decided in SQL.


def test_what_each_person_may_see(db):
    assert visible_documents(db, RESIDENT) == ["POL-WST-002"]
    assert visible_documents(db, HOUSING) == ["HR-POL-021", "POL-WST-002"]
    assert visible_documents(db, PROPERTY) == ["CAB-2026-11-07-06", "HR-POL-021", "POL-WST-002"]
    assert visible_documents(db, CABINET) == ["CAB-2026-11-07-06", "POL-WST-002"]
    assert visible_documents(db, POLICY) == ["DRAFT-PKG-001", "HR-POL-021", "POL-WST-002"]


def test_a_withdrawn_document_is_visible_to_nobody(db):
    for groups in (RESIDENT, HOUSING, CABINET):
        assert "LIC-FEES-2025" not in visible_documents(db, groups)


def test_a_document_that_allows_only_a_misspelt_group_is_visible_to_nobody(db):
    everyone = sorted({g for groups in (HOUSING, PROPERTY, CABINET, POLICY) for g in groups})
    assert "CAB-2026-12-01-04" not in visible_documents(db, everyone)


def test_the_people_come_from_the_table(db):
    assert visible_documents(db, groups_of(db, "officer-policy-1")) == visible_documents(db, POLICY)


# unknown_groups: what deny by default hides from everyone.


def test_a_misspelt_group_is_reported(db):
    assert unknown_groups(db) == [("CAB-2026-12-01-04", "committee:cabnet")]


def test_every_unknown_group_is_reported_in_order(db):
    db.execute("UPDATE documents SET allowed = '{team:polcy,officers}' WHERE id = 'DRAFT-PKG-001'")
    assert unknown_groups(db) == [("CAB-2026-12-01-04", "committee:cabnet"), ("DRAFT-PKG-001", "team:polcy")]


def test_unknown_groups_compares_names_exactly(db):
    db.execute("UPDATE documents SET allowed = '{Committee:Cabinet}' WHERE id = 'CAB-2026-11-07-06'")
    assert ("CAB-2026-11-07-06", "Committee:Cabinet") in unknown_groups(db)


def test_groups_in_visible_documents_are_a_parameter_not_sql(db):
    try:
        found = visible_documents(db, ["officers') OR true --"])
    except psycopg.Error:
        pytest.fail("the groups must be a parameter of the query, never part of its text")
    assert found == ["POL-WST-002"]


def test_a_null_among_the_allowed_groups_is_refused(db):
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("UPDATE documents SET allowed = '{committee:cabinet,NULL}' WHERE id = 'CAB-2026-11-07-06'")


def test_no_unknown_groups_when_the_source_is_clean(db):
    db.execute("UPDATE documents SET allowed = '{committee:cabinet}' WHERE id = 'CAB-2026-12-01-04'")
    assert unknown_groups(db) == []
