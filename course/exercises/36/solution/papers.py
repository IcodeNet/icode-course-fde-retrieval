"""Given: the council's invented papers as PDF and Word files, built in memory. Nothing to write here.

The tests build the files each time rather than keep binary files in the repository, so that every word in them can be
read here. `python papers.py` writes them into this folder, to open in a PDF reader or a word processor.
"""

import io
from pathlib import Path

import docx

HEADER = "Acme Vale District Council | Housing allocations policy"

# Version 1 of the housing allocations policy, page by page. None is a blank line. The running header and the page
# number are on every page, as a word processor prints them; paragraph 2.1 runs over the page break.
HOUSING_V1: list[list[str | None]] = [
    [
        HEADER,
        None,
        "1. Who can apply",
        None,
        "1.1 To join the housing register you must have lived in Acme Vale for at least three",
        "years, or work in the district.",
        None,
        "1.2 Applications are made online. We help anyone who cannot apply on-",
        "line.",
        None,
        "2. How we decide",
        None,
        "2.1 We place each applicant in one of four bands, from band A for the most urgent",
        "Page 1 of 2",
    ],
    [
        HEADER,
        None,
        "need to band D for the least urgent.",
        None,
        "2.2 We review every band each year.",
        None,
        "Page 2 of 2",
    ],
]

# Version 2: a new paragraph 1.3, and paragraph 2.2 changed. Everything else is word for word the same.
HOUSING_V2: list[list[str | None]] = [
    HOUSING_V1[0][:9] + [None, "1.3 You can ask us to review a decision within 21 days."] + HOUSING_V1[0][9:],
    [
        HEADER,
        None,
        "need to band D for the least urgent.",
        None,
        "2.2 We review every band twice a year.",
        None,
        "Page 2 of 2",
    ],
]


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def pdf_from_lines(pages: list[list[str | None]]) -> bytes:
    """A PDF with one page per list: each string is a line of text in Helvetica, 14 points below the last, and each
    None a blank line. A page with no lines has no text at all, like a scanned page."""
    count = len(pages)
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(count))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {count} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    for i, lines in enumerate(pages):
        y = 800
        ops = ["BT", "/F1 11 Tf"]
        for line in lines:
            if line is not None:
                ops.append(f"1 0 0 1 72 {y} Tm ({_escape(line)}) Tj")
            y -= 14
        ops.append("ET")
        stream = "\n".join(ops).encode("cp1252")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> "
            f"/Contents {5 + 2 * i} 0 R >>".encode()
        )
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def housing_policy_pdf(version: int) -> bytes:
    """The housing allocations policy, POL-HSG-014, version 1 or 2, as a PDF."""
    return pdf_from_lines(HOUSING_V1 if version == 1 else HOUSING_V2)


def scanned_pdf() -> bytes:
    """A PDF whose one page has no text layer, as a scanner makes it without OCR."""
    return pdf_from_lines([[]])


def garden_waste_docx() -> bytes:
    """The garden waste collection policy, POL-WST-002, as a Word file: a header on every page, a title, headings,
    paragraphs, an empty paragraph, and a table of collection days."""
    document = docx.Document()
    document.sections[0].header.paragraphs[0].text = "Acme Vale District Council | Garden waste collection policy"
    document.add_paragraph("Garden waste collection policy", style="Title")
    document.add_heading("1. Collections", level=1)
    document.add_paragraph("Garden waste is collected every two weeks from March to November.")
    document.add_paragraph("")
    table = document.add_table(rows=2, cols=2)
    for row, cells in zip(table.rows, [("Months", "Collections"), ("December to February", "None")], strict=True):
        for cell, text in zip(row.cells, cells, strict=True):
            cell.text = text
    document.add_heading("2. Missed collections", level=1)
    document.add_paragraph("If we miss your garden waste collection, report it within two working days.")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    (here / "POL-HSG-014-v1.pdf").write_bytes(housing_policy_pdf(1))
    (here / "POL-HSG-014-v2.pdf").write_bytes(housing_policy_pdf(2))
    (here / "POL-WST-002.docx").write_bytes(garden_waste_docx())
    print("Wrote POL-HSG-014-v1.pdf, POL-HSG-014-v2.pdf and POL-WST-002.docx")
