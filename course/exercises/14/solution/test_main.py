"""Tests for step 1.3. Each test gets a fresh schema in PGlite (conftest.py) with step 1.2's tables."""

from datetime import date

import psycopg
import pytest

from main import (
    DocumentVersion,
    Outcome,
    Paragraph,
    VersionConflict,
    create_schema,
    load_batch,
    load_delivery,
    load_version,
)

DELIVERY = load_delivery()


@pytest.fixture
def db(conn):
    create_schema(conn)
    return conn


def version_of(doc_id, number):
    return next(v for v in DELIVERY.versions if v.id == doc_id and v.version == number)


def passages(db, doc_id, number):
    rows = db.execute(
        "SELECT anchor, body FROM passages WHERE document_id = %s AND version = %s ORDER BY anchor",
        (doc_id, number),
    ).fetchall()
    return [tuple(row) for row in rows]


def current(db, doc_id):
    row = db.execute("SELECT current_version FROM documents WHERE id = %s", (doc_id,)).fetchone()
    return None if row is None else row[0]


def counts(db):
    return tuple(
        db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in ("documents", "document_versions", "passages")
    )


WASTE = version_of("POL-WST-002", 1)
HOUSING_2 = version_of("POL-HSG-014", 2)
HOUSING_3 = version_of("POL-HSG-014", 3)
BAD = version_of("LIC-FEES-2026", 1)


# load_version: whole or not at all.


def test_a_new_version_is_loaded_with_every_paragraph(db):
    assert load_version(db, WASTE) == "loaded"
    assert passages(db, "POL-WST-002", 1) == [(p.anchor, p.text) for p in WASTE.paragraphs]
    assert db.execute("SELECT published_on FROM document_versions").fetchone() == (date(2025, 2, 10),)
    assert current(db, "POL-WST-002") == 1


def test_loading_the_same_version_again_changes_nothing(db):
    load_version(db, WASTE)
    before = counts(db)
    assert load_version(db, WASTE) == "unchanged"
    assert counts(db) == before


def test_the_same_paragraphs_in_another_order_are_unchanged(db):
    load_version(db, WASTE)
    shuffled = WASTE.model_copy(update={"paragraphs": list(reversed(WASTE.paragraphs))})
    assert load_version(db, shuffled) == "unchanged"


def test_a_version_with_other_text_is_a_conflict_and_nothing_changes(db):
    load_version(db, WASTE)
    edited = WASTE.model_copy(
        update={
            "paragraphs": [Paragraph(anchor="p2", text="Garden waste is collected every week."), WASTE.paragraphs[1]]
        }
    )
    with pytest.raises(VersionConflict) as caught:
        load_version(db, edited)
    assert str(caught.value) == "POL-WST-002 version 1 is stored with other contents"
    assert passages(db, "POL-WST-002", 1) == [(p.anchor, p.text) for p in WASTE.paragraphs]


def test_a_missing_or_extra_paragraph_is_a_conflict(db):
    load_version(db, WASTE)
    with pytest.raises(VersionConflict):
        load_version(db, WASTE.model_copy(update={"paragraphs": WASTE.paragraphs[:1]}))
    extra = [*WASTE.paragraphs, Paragraph(anchor="p9", text="A paragraph added later.")]
    with pytest.raises(VersionConflict):
        load_version(db, WASTE.model_copy(update={"paragraphs": extra}))


def test_another_publication_date_is_a_conflict(db):
    load_version(db, WASTE)
    with pytest.raises(VersionConflict):
        load_version(db, WASTE.model_copy(update={"published_on": date(2025, 2, 11)}))


def test_a_bad_paragraph_leaves_nothing_behind(db):
    with pytest.raises(psycopg.errors.CheckViolation):
        load_version(db, BAD)
    assert counts(db) == (0, 0, 0)
    assert db.info.transaction_status == psycopg.pq.TransactionStatus.IDLE


def test_a_bad_new_version_of_a_known_document_keeps_the_document_as_it_was(db):
    load_version(db, HOUSING_2)
    broken = HOUSING_3.model_copy(
        update={"title": "A new title", "paragraphs": [*HOUSING_3.paragraphs, Paragraph(anchor="p0", text="Bad.")]}
    )
    with pytest.raises(psycopg.errors.CheckViolation):
        load_version(db, broken)
    assert db.execute("SELECT title FROM documents").fetchone() == ("Housing allocations policy",)
    assert passages(db, "POL-HSG-014", 3) == []
    assert current(db, "POL-HSG-014") is None


def test_a_new_version_updates_the_title_audience_and_groups(db):
    load_version(db, WASTE)
    renamed = WASTE.model_copy(
        update={"version": 2, "title": "Garden waste policy", "audience": "restricted", "allowed": ["service:waste"]}
    )
    load_version(db, renamed)
    assert db.execute("SELECT title, audience, allowed FROM documents").fetchone() == (
        "Garden waste policy",
        "restricted",
        ["service:waste"],
    )


def test_a_version_that_is_not_current_leaves_the_pointer_alone(db):
    load_version(db, HOUSING_2)
    assert current(db, "POL-HSG-014") is None
    load_version(db, HOUSING_3)
    assert current(db, "POL-HSG-014") == 3


def test_a_late_old_version_never_moves_the_pointer_back(db):
    load_version(db, HOUSING_3)
    late = HOUSING_2.model_copy(update={"current": True})
    assert load_version(db, late) == "loaded"
    assert current(db, "POL-HSG-014") == 3


def test_a_late_old_version_never_changes_who_may_see_the_document(db):
    # Version 3 narrows the paper to the Cabinet. Version 2, which was for all officers, arrives late or is retried.
    load_version(db, HOUSING_2.model_copy(update={"audience": "officers", "current": True}))
    narrowed = HOUSING_3.model_copy(update={"audience": "restricted", "allowed": ["committee:cabinet"]})
    load_version(db, narrowed)
    for late in (
        HOUSING_2.model_copy(update={"audience": "officers"}),
        HOUSING_2.model_copy(update={"audience": "public"}),
    ):
        load_version(db, late)
        assert db.execute("SELECT audience, allowed FROM documents").fetchone() == ("restricted", ["committee:cabinet"])
    assert current(db, "POL-HSG-014") == 3


def test_an_unchanged_reload_still_moves_the_pointer_forward(db):
    load_version(db, HOUSING_3.model_copy(update={"current": False}))
    assert current(db, "POL-HSG-014") is None
    assert load_version(db, HOUSING_3) == "unchanged"
    assert current(db, "POL-HSG-014") == 3


def test_an_audience_the_council_does_not_use_is_refused(db):
    with pytest.raises(psycopg.errors.CheckViolation):
        load_version(db, WASTE.model_copy(update={"audience": "Public"}))
    assert counts(db) == (0, 0, 0)


# load_batch: one transaction per version, and the batch goes on.


def test_the_delivery_loads_and_the_bad_version_fails_alone(db):
    outcomes = load_batch(db, DELIVERY.versions)
    assert outcomes == [
        Outcome(document="POL-HSG-014", version=2, status="loaded"),
        Outcome(document="POL-HSG-014", version=3, status="loaded"),
        Outcome(document="POL-WST-002", version=1, status="loaded"),
        Outcome(document="HR-POL-021", version=2, status="loaded"),
        Outcome(document="CAB-2026-11-07-06", version=1, status="loaded"),
        Outcome(document="LIC-FEES-2026", version=1, status="failed: CheckViolation"),
    ]
    assert counts(db) == (4, 5, 9)
    assert current(db, "LIC-FEES-2026") is None


def test_a_second_batch_is_unchanged(db):
    load_batch(db, DELIVERY.versions)
    statuses = [o.status for o in load_batch(db, DELIVERY.versions)]
    assert statuses == ["unchanged"] * 5 + ["failed: CheckViolation"]


def test_a_conflict_in_a_batch_is_named_by_its_class(db):
    load_version(db, WASTE)
    edited = WASTE.model_copy(update={"published_on": date(2026, 1, 1)})
    assert load_batch(db, [edited, HOUSING_3]) == [
        Outcome(document="POL-WST-002", version=1, status="failed: VersionConflict"),
        Outcome(document="POL-HSG-014", version=3, status="loaded"),
    ]


def test_a_failed_status_never_quotes_the_document(db):
    secret = DocumentVersion(
        id="CAB-2026-12-01-02",
        title="Disposal of land at Station Yard",
        audience="restricted",
        allowed=["committee:cabinet"],
        version=1,
        published_on=date(2026, 11, 20),
        current=True,
        paragraphs=[Paragraph(anchor="p1", text="Reserve price £2.4 million."), Paragraph(anchor="p1", text="Again.")],
    )
    [outcome] = load_batch(db, [secret])
    assert outcome.status == "failed: UniqueViolation"
    assert "£2.4" not in outcome.status and "Station Yard" not in outcome.status


def test_the_delivery_file_is_invented():
    assert "Invented" in DELIVERY.about
