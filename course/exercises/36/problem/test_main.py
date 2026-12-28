"""Tests for step 3.4. Invented PDF and Word papers built in memory by papers.py; no network, no files to download."""

import pytest
from papers import HEADER, garden_waste_docx, housing_policy_pdf, pdf_from_lines, scanned_pdf

from main import Block, Passage, anchor_passages, docx_blocks, join_lines, pdf_blocks


def texts(blocks, kind="paragraph"):
    return [block.text for block in blocks if block.kind == kind]


@pytest.fixture(scope="module")
def v1():
    return pdf_blocks(housing_policy_pdf(1))


# pdf_blocks: the words of the paper, without what the printer added.


def test_the_pdf_gives_its_headings_and_paragraphs_in_order(v1):
    assert v1 == [
        Block(kind="heading", text="1. Who can apply"),
        Block(
            kind="paragraph",
            text="1.1 To join the housing register you must have lived in Acme Vale for at least three years, "
            "or work in the district.",
        ),
        Block(kind="paragraph", text="1.2 Applications are made online. We help anyone who cannot apply online."),
        Block(kind="heading", text="2. How we decide"),
        Block(
            kind="paragraph",
            text="2.1 We place each applicant in one of four bands, from band A for the most urgent need to band D "
            "for the least urgent.",
        ),
        Block(kind="paragraph", text="2.2 We review every band each year."),
    ]


def test_the_running_header_and_page_numbers_are_gone(v1):
    every = " ".join(block.text for block in v1)
    assert HEADER not in every and "Page 1 of 2" not in every and "Page 2" not in every


def test_a_paragraph_over_the_page_break_is_one_paragraph(v1):
    assert sum("band D" in text for text in texts(v1)) == 1
    assert not any(text.startswith("need to") for text in texts(v1))


def test_a_finished_paragraph_is_not_joined_to_the_next_page():
    pdf = pdf_from_lines(
        [["First page ends here.", None, "Page 1"], ["second page starts in lower case.", None, "Page 2"]]
    )
    assert texts(pdf_blocks(pdf)) == ["First page ends here.", "second page starts in lower case."]


def test_a_line_on_one_page_only_is_kept():
    pdf = pdf_from_lines([["Shared line", None, "Only on page one."], ["Shared line", None, "Only on page two."]])
    assert texts(pdf_blocks(pdf)) == ["Only on page one.", "Only on page two."]


def test_a_heading_at_the_foot_of_a_page_is_not_joined_to_the_next_page():
    pdf = pdf_from_lines([["1. Eligibility", None, "Page 1"], ["residents can apply.", None, "Page 2"]])
    assert pdf_blocks(pdf) == [
        Block(kind="heading", text="1. Eligibility"),
        Block(kind="paragraph", text="residents can apply."),
    ]


def test_a_word_broken_over_the_page_break_is_mended():
    pdf = pdf_from_lines([["Apply on-", None, "Page 1"], ["line, or by phone.", None, "Page 2"]])
    assert texts(pdf_blocks(pdf)) == ["Apply online, or by phone."]


def test_a_one_page_pdf_keeps_every_line_but_its_page_number():
    pdf = pdf_from_lines([["Acme Vale District Council", None, "One short notice.", None, "3"]])
    assert texts(pdf_blocks(pdf)) == ["Acme Vale District Council", "One short notice."]


def test_a_long_numbered_line_is_a_paragraph_not_a_heading():
    long = "3. " + "This numbered line is far too long to be a heading of the policy, so it is read " * 2
    assert pdf_blocks(pdf_from_lines([[long.strip()]]))[0].kind == "paragraph"


def test_a_pdf_with_too_many_pages_is_refused_before_it_is_read():
    with pytest.raises(ValueError, match="more than 500 pages"):
        pdf_blocks(pdf_from_lines([["A short page."]] * 501))
    assert texts(pdf_blocks(pdf_from_lines([["A short page."], ["Another page."]] * 250)))[:2] == [
        "A short page.",
        "Another page.",
    ]


def test_highest_must_be_given():
    with pytest.raises(TypeError):
        anchor_passages([Block(kind="paragraph", text="New.")], {})


def test_a_scan_without_text_is_refused():
    with pytest.raises(ValueError, match="no text layer"):
        pdf_blocks(scanned_pdf())


def test_join_lines_mends_a_broken_word_only_before_lower_case():
    assert join_lines(["apply on-", "line."]) == "apply online."
    assert join_lines(["Acme Vale -", "Council"]) == "Acme Vale - Council"


# docx_blocks: the body of the Word file, tables included, headers not.


def test_the_word_file_gives_headings_paragraphs_and_table_rows_in_order():
    assert docx_blocks(garden_waste_docx()) == [
        Block(kind="heading", text="Garden waste collection policy"),
        Block(kind="heading", text="1. Collections"),
        Block(kind="paragraph", text="Garden waste is collected every two weeks from March to November."),
        Block(kind="paragraph", text="Months | Collections"),
        Block(kind="paragraph", text="December to February | None"),
        Block(kind="heading", text="2. Missed collections"),
        Block(kind="paragraph", text="If we miss your garden waste collection, report it within two working days."),
    ]


def test_the_word_page_header_never_appears():
    assert not any("Acme Vale District Council" in block.text for block in docx_blocks(garden_waste_docx()))


# anchor_passages: anchors that stay the same while the paragraph does.


def test_a_first_version_numbers_its_paragraphs_from_p1(v1):
    passages = anchor_passages(v1, {}, highest=0)
    assert [p.anchor for p in passages] == ["p1", "p2", "p3", "p4"]
    assert passages[0].heading == "1. Who can apply" and passages[3].heading == "2. How we decide"


def test_a_paragraph_before_any_heading_has_none():
    assert anchor_passages([Block(kind="paragraph", text="Intro.")], {}, highest=0) == [
        Passage(anchor="p1", heading=None, text="Intro.")
    ]


def test_an_edit_elsewhere_keeps_every_unchanged_anchor(v1):
    first = anchor_passages(v1, {}, highest=0)
    second = anchor_passages(pdf_blocks(housing_policy_pdf(2)), {p.anchor: p.text for p in first}, highest=4)
    assert [(p.anchor, p.text[:3]) for p in second] == [
        ("p1", "1.1"),
        ("p2", "1.2"),
        ("p5", "1.3"),
        ("p3", "2.1"),
        ("p6", "2.2"),
    ]


def test_a_new_anchor_never_reuses_one_that_was_removed():
    previous = {"p1": "Kept.", "p2": "Removed.", "p7": "Changed."}
    passages = anchor_passages(
        [Block(kind="paragraph", text="Kept."), Block(kind="paragraph", text="New.")], previous, highest=7
    )
    assert [p.anchor for p in passages] == ["p1", "p8"]


def test_an_anchor_removed_in_an_earlier_version_is_never_given_again():
    first = anchor_passages(
        [Block(kind="paragraph", text="Kept."), Block(kind="paragraph", text="Removed.")], {}, highest=0
    )
    second = anchor_passages([Block(kind="paragraph", text="Kept.")], {p.anchor: p.text for p in first}, highest=2)
    third = anchor_passages(
        [Block(kind="paragraph", text="Kept."), Block(kind="paragraph", text="New.")],
        {p.anchor: p.text for p in second},
        highest=2,
    )
    assert [p.anchor for p in first] == ["p1", "p2"]
    assert [p.anchor for p in third] == ["p1", "p3"]


def test_the_same_text_twice_keeps_each_of_its_anchors_once():
    previous = {"p10": "See the table.", "p2": "See the table.", "p3": "Other."}
    blocks = [Block(kind="paragraph", text="See the table.")] * 3
    assert [p.anchor for p in anchor_passages(blocks, previous, highest=10)] == ["p2", "p10", "p11"]


def test_white_space_does_not_count_as_an_edit():
    passages = anchor_passages(
        [Block(kind="paragraph", text="Garden  waste\tis collected. ")], {"p4": "Garden waste is collected."}, highest=4
    )
    assert passages == [Passage(anchor="p4", heading=None, text="Garden waste is collected.")]


def test_anchors_keep_the_schema_rule():
    passages = anchor_passages(docx_blocks(garden_waste_docx()), {}, highest=0)
    assert all(p.anchor[0] == "p" and p.anchor[1] != "0" and p.anchor[1:].isdigit() for p in passages)
