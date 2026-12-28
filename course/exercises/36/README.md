# From PDF and Word to cited paragraphs

## Concept

Steps 3.2 and 3.3 deliver documents with who may see them. What they deliver is a file: the housing allocations policy is a PDF, the garden waste policy a Word document. The index of Module 1 stores paragraphs, each with an anchor such as `p4`, so that an answer can cite the exact paragraph. Between the file and the paragraphs there is a step that is easy to get wrong and hard to notice: the words come out with the page header glued to them, a paragraph cut in two by a page break, a word broken by a hyphen, a table lost, and anchors that shift by one when someone adds a paragraph near the top.

This step turns both kinds of file into clean paragraphs, and gives each paragraph an anchor that stays the same as long as the paragraph does.

## Theory

**A PDF has no paragraphs.** A PDF says where to draw each piece of text on a page, and nothing about what the pieces mean. [pypdf's guide to extracting text](https://pypdf.readthedocs.io/en/stable/user/extract-text.html) says so plainly: there is no single correct output for headers, footers, page numbers and line breaks, and a scanned page with no text layer gives nothing, because pypdf does no OCR (optical character recognition, reading text from an image). So the rules below are rules for the council's PDFs, checked by tests on files like theirs, not a general solution:

- **Layout mode.** `extract_text(extraction_mode="layout")` keeps the text close to where it sits on the page, and keeps blank lines where the page has space between lines. A blank line separates paragraphs.
- **Running headers.** A line on every page of a document of more than one page, "Acme Vale District Council | Housing allocations policy", was added by the word processor, not written by the author. It is removed.
- **Page numbers.** A line that is only "Page 1 of 2", "Page 2" or "2" is removed.
- **Broken words.** A line that ends in "-" before a line that starts in lower case is one word broken in two: "on-" and "line." make "online.". "Acme Vale -" before "Council" stays as it is.
- **Paragraphs over a page break.** When a page ends in the middle of a sentence and the next page starts in lower case, the two halves are one paragraph, joined by the same rule as two lines, so a word broken at the foot of a page is mended too. A heading at the foot of a page is never joined to the next page.
- **Headings.** The council numbers its headings "2. How we decide" and its paragraphs "2.1 ...". A short line in the first form is a heading. Each paragraph keeps the heading it sits under, which helps a person reading a citation.
- **A limit on pages.** A PDF of a few megabytes can hold thousands of pages, and each is laid out. More than 500 pages, far beyond any council paper, is refused before a page is read. pypdf also caps how far each compressed stream may expand, but not the total over all of them, so on the council's server the parser runs in a separate process with a time limit, as step 3.5 says.
- **No text at all is an error.** A scan without OCR gives no text. `pdf_blocks` refuses it, because an empty document in the index looks like one with nothing to say, and nobody would notice.

**A Word file has paragraphs, and more.** A `.docx` file is a zip of XML files in which the body is a list of paragraphs and tables, each paragraph with a style. [python-docx](https://python-docx.readthedocs.io/en/latest/api/document.html) reads it:

- `iter_inner_content()` gives the paragraphs and tables of the body in the order they come. `document.paragraphs` alone would skip every table, and a table of collection days is exactly what a resident asks about. Each row becomes one paragraph, its cells joined with " | ".
- A paragraph's style says what it is. "Title" and "Heading 1", "Heading 2" and so on are headings.
- Page headers and footers live in their own parts of the file, outside the body, so they never appear.
- Empty paragraphs, which authors use for spacing, are left out.

**Anchors that survive an edit elsewhere.** Step 1.2 made an anchor the short name of a paragraph, such as `p4`, and step 0.1 promised that it stays the same while the paragraph does. Numbering paragraphs 1, 2, 3 in each version breaks that promise: add one paragraph at the top of version 2 and every anchor below it moves, so a link to `p4` now opens the paragraph that used to be `p3`. `anchor_passages` keeps the promise. It compares the new version with the last one, `{anchor: text}`:

- a paragraph whose text is word for word in the last version keeps its anchor, with white space ignored;
- any other paragraph, new or changed, gets the next number after the highest anchor any version has used, so an anchor never moves to different words, even after its paragraph is deleted. The last version alone does not know that number when its highest paragraph was removed, so the caller passes it as `highest`, which has no default so that it cannot be forgotten; the index knows it from its passages.

The anchors no longer follow the reading order: version 2 of the housing policy reads `p1`, `p2`, `p5`, `p3`, `p6`. The order of the paragraphs is the order of the list; [Module 4](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/docs/course-plan.md) stores it beside the anchors when it loads a version, and re-embeds only the changed paragraphs. A paragraph is the right chunk for citations; the RAG course compares other ways to cut a document in [chunking compared](https://github.com/IcodeNet/icode-course-rag-search/blob/main/course/exercises/13/README.md).

## Check questions

```question
id: header-in-text
prompt: Without the running-header rule, what would a resident see in a cited paragraph of the housing policy?
options:
  - Nothing different, because the header is on its own line
  - The header's words in the middle of the policy's words, wherever a page begins
answer: The header's words in the middle of the policy's words, wherever a page begins
explanation: >-
  The header is drawn on every page, so the extracted text has it on every page. It also makes every page look alike
  to the embedding model, which hurts the search.
```

```question
id: anchor-shift
prompt: Version 2 adds paragraph 1.3 near the top of the policy. With anchors numbered 1, 2, 3 in each version, what happens to a saved link to p3 of the policy?
options:
  - It still opens paragraph 2.1
  - It opens paragraph 1.3, which says something else
answer: It opens paragraph 1.3, which says something else
explanation: >-
  Counting moves every anchor after an insertion. Keeping the anchor of every unchanged paragraph, and giving new ones
  new numbers, keeps p3 on paragraph 2.1.
```

```question
id: tables
prompt: Why does docx_blocks read the body with iter_inner_content() instead of document.paragraphs?
options:
  - Because it is faster
  - Because document.paragraphs leaves out tables, and their rows hold answers
answer: Because document.paragraphs leaves out tables, and their rows hold answers
explanation: >-
  python-docx's paragraphs are the body's paragraphs only. iter_inner_content() gives paragraphs and tables in the
  order they come, so a table's rows land under the right heading.
```

```question
id: scanned
prompt: In your own words, why does pdf_blocks raise an error for a PDF with no text instead of returning an empty list?
answer: >-
  An empty list would load as a document with no paragraphs, which search simply never finds. Nobody would notice that
  a whole paper is missing. An error stops the load and tells someone that the file needs OCR first.
explanation: >-
  Silent loss is the failure a customer finds months later. A loud failure at ingestion costs a minute.
```

## Hands-on

`main.py` holds `Block` and `Passage`, `normalise`, `join_lines`, which joins the lines of one paragraph, and the patterns `PAGE_NUMBER` and `HEADING`. `papers.py` builds the invented papers in memory: two versions of the housing policy as PDF, the garden waste policy as Word, and a scan with no text. Write three functions, and read `test_main.py` first:

- `pdf_blocks(data)` returns the headings and paragraphs of a PDF.
- `docx_blocks(data)` returns those of a Word file, tables included.
- `anchor_passages(blocks, previous, highest=...)` returns the passages of a new version, keeping the anchors of unchanged paragraphs.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/36   # this step's folder: 36 is step 3.4
python main.py
python papers.py   # writes the three files, to open in a PDF reader or a word processor
```

Compare the anchors of the two versions of the housing policy.

## Recap and next

Each file the connectors bring becomes clean paragraphs under their headings, and each paragraph keeps its anchor for as long as its words stay the same. **Next:** step 3.5 checks what arrives before any of it is stored, because a file from a connector is written by someone outside the search, and anything can be in it.
