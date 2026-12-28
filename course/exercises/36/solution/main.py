"""Step 3.4: from PDF and Word to cited paragraphs. The text of the council's papers, cleaned, as the paragraphs the
index stores, with anchors that stay the same while a paragraph does.

Run it with `python main.py`: it reads two versions of the housing allocations policy as PDF and the garden waste
policy as Word, and shows the paragraphs and their anchors.
"""

import io
import re
from typing import Literal

import docx
from docx.table import Table
from papers import garden_waste_docx, housing_policy_pdf
from pydantic import BaseModel, ConfigDict
from pypdf import PdfReader

# A line that is only a page number: "Page 3 of 7", "Page 3" or "3".
PAGE_NUMBER = re.compile(r"^(?:Page )?\d+(?: of \d+)?$")
# A numbered heading in the council's PDFs: "2. How we decide". Paragraphs are numbered "2.1 ...", so they never match.
HEADING = re.compile(r"^\d+\. \S.*$")
MAX_HEADING = 80
# No council paper comes near this. A file of a few megabytes can hold thousands of pages, and every page is laid out.
MAX_PAGES = 500
# A paragraph that ends with one of these is finished; one that does not may go on over the page break.
SENTENCE_END = (".", ":", ";", "?", "!")


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Block(Frozen):
    kind: Literal["heading", "paragraph"]
    text: str


class Passage(Frozen):
    """One paragraph as the index stores it: its anchor, the heading it sits under (None before the first heading),
    and its text."""

    anchor: str
    heading: str | None
    text: str


def normalise(text: str) -> str:
    """The text with every run of white space made one space, and none at the ends. Given."""
    return " ".join(text.split())


def join_lines(lines: list[str]) -> str:
    """The lines of one paragraph as one line of text. Given.

    A line that ends with "-" before a line that starts with a lower-case letter is a word broken at the end of the
    line: "on-" and "line." make "online.". Any other two lines are joined with a space.
    """
    text = lines[0]
    for line in lines[1:]:
        if text.endswith("-") and line[:1].islower():
            text = text[:-1] + line
        else:
            text = f"{text} {line}"
    return normalise(text)


def is_heading(text: str) -> bool:
    """Whether a paragraph of a PDF is a heading: it matches HEADING and is at most MAX_HEADING characters. Given."""
    return HEADING.match(text) is not None and len(text) <= MAX_HEADING


def pdf_blocks(data: bytes) -> list[Block]:
    """The headings and paragraphs of a PDF, in reading order, without its running headers, footers and page numbers.

    0. A PDF of more than MAX_PAGES pages raises ValueError("the PDF has more than <MAX_PAGES> pages"), before any
       page is read.
    1. Each page's text with pypdf's layout mode (`page.extract_text(extraction_mode="layout")`), which keeps blank
       lines where the page has space between lines. Each line has its spaces at both ends removed.
    2. With more than one page, a line that is on every page, such as a running header, is removed from all of them.
       A line that matches PAGE_NUMBER is removed too.
    3. On each page, blank lines separate paragraphs; join_lines makes each paragraph one line.
    4. Over a page break: when a page's last paragraph is not a heading (is_heading) and does not end with
       SENTENCE_END, and the next page's first paragraph starts with a lower-case letter, they are one paragraph,
       joined by join_lines, so a word broken at the foot of a page is mended too.
    5. A paragraph for which is_heading is true is a heading; the rest are paragraphs.

    A PDF with no text at all, such as a scan without OCR, raises ValueError("the PDF has no text layer: it needs
    OCR"), because a silent empty document would look like a document with nothing to say.
    """
    reader = PdfReader(io.BytesIO(data))
    if len(reader.pages) > MAX_PAGES:
        raise ValueError(f"the PDF has more than {MAX_PAGES} pages")
    pages = [
        [line.strip() for line in page.extract_text(extraction_mode="layout").splitlines()] for page in reader.pages
    ]
    on_every_page = set.intersection(*(set(lines) for lines in pages)) - {""} if len(pages) > 1 else set()
    paragraphs: list[str] = []
    for number, lines in enumerate(pages):
        kept = [line for line in lines if line not in on_every_page and not PAGE_NUMBER.match(line)]
        groups: list[list[str]] = [[]]
        for line in kept:
            if line:
                groups[-1].append(line)
            elif groups[-1]:
                groups.append([])
        page_paragraphs = [join_lines(group) for group in groups if group]
        if (
            number > 0
            and paragraphs
            and page_paragraphs
            and not is_heading(paragraphs[-1])
            and not paragraphs[-1].endswith(SENTENCE_END)
            and page_paragraphs[0][:1].islower()
        ):
            paragraphs[-1] = join_lines([paragraphs[-1], page_paragraphs.pop(0)])
        paragraphs.extend(page_paragraphs)
    if not paragraphs:
        raise ValueError("the PDF has no text layer: it needs OCR")
    return [Block(kind="heading" if is_heading(p) else "paragraph", text=p) for p in paragraphs]


def docx_blocks(data: bytes) -> list[Block]:
    """The headings and paragraphs of a Word file, in document order (python-docx's `iter_inner_content()`, which
    gives paragraphs and tables as they come in the body).

    - A paragraph whose style name is "Title" or starts with "Heading" is a heading; any other is a paragraph. Its
      text is normalised; an empty paragraph is left out.
    - A table gives one paragraph per row: the row's cells, each normalised, joined with " | ". A row whose cells are
      all empty is left out.

    Page headers and footers are not in the body, so they never appear.
    """
    blocks: list[Block] = []
    for part in docx.Document(io.BytesIO(data)).iter_inner_content():
        if isinstance(part, Table):
            for row in part.rows:
                cells = [normalise(cell.text) for cell in row.cells]
                if any(cells):
                    blocks.append(Block(kind="paragraph", text=" | ".join(cells)))
            continue
        text = normalise(part.text)
        if not text:
            continue
        style = part.style.name if part.style is not None else ""
        heading = style == "Title" or style.startswith("Heading")
        blocks.append(Block(kind="heading" if heading else "paragraph", text=text))
    return blocks


def anchor_passages(blocks: list[Block], previous: dict[str, str], *, highest: int) -> list[Passage]:
    """The paragraphs of a new version as passages, with anchors that survive an edit elsewhere in the document.

    `previous` is the last version's passages, {anchor: text} (empty for a first version). `highest` is the highest
    anchor number that any earlier version of the document has used, which the index knows from its passages (0 for
    a first version). It has no default, so that no caller can forget it. Each paragraph block, in order, becomes a
    Passage under the latest heading before it (None before any):
    - a paragraph whose normalised text is word for word one in `previous` keeps that anchor. When the same text is
      there more than once, each of its anchors is used once, lowest number first;
    - any other paragraph gets a new anchor: "p" and the next number after both `highest` and the highest anchor in
      `previous`, so a new paragraph never takes the anchor of one that was changed or removed, in this version or
      any before it.
    Headings are not passages.
    """
    unused: dict[str, list[str]] = {}
    for anchor in sorted(previous, key=lambda a: int(a[1:])):
        unused.setdefault(normalise(previous[anchor]), []).append(anchor)
    next_number = max([highest, *(int(a[1:]) for a in previous)]) + 1
    passages: list[Passage] = []
    heading: str | None = None
    for block in blocks:
        text = normalise(block.text)
        if block.kind == "heading":
            heading = text
            continue
        if unused.get(text):
            anchor = unused[text].pop(0)
        else:
            anchor = f"p{next_number}"
            next_number += 1
        passages.append(Passage(anchor=anchor, heading=heading, text=text))
    return passages


if __name__ == "__main__":
    first = anchor_passages(pdf_blocks(housing_policy_pdf(1)), {}, highest=0)
    second = anchor_passages(pdf_blocks(housing_policy_pdf(2)), {p.anchor: p.text for p in first}, highest=4)
    for name, passages in (("POL-HSG-014 version 1", first), ("POL-HSG-014 version 2", second)):
        print(f"\n{name}")
        for passage in passages:
            print(f"  {passage.anchor:4} [{passage.heading}] {passage.text}")
    print("\nPOL-WST-002")
    for passage in anchor_passages(docx_blocks(garden_waste_docx()), {}, highest=0):
        print(f"  {passage.anchor:4} [{passage.heading}] {passage.text}")
