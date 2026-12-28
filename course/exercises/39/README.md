# Recap: what we learned

Module 3 brings the council's documents in from the systems where they live, with who may see each one. It writes one contract for every connector and a test of it, connects to SharePoint through Microsoft Graph and to the committee system's nightly export, turns PDF and Word files into paragraphs with anchors that last, and checks everything that arrives before it is stored. This recap goes back over each step: the problem, our approach, and what a team does at work.

There is no hands-on in this step. `notes.md` is yours to fill in.

## What each step solved

### 3.1 · A connector contract

- **The problem.** Each store says in its own way what changed and who may see an item; three connectors written three ways give three sets of bugs.
- **Our approach.** One `Protocol`: changes since an opaque cursor, each upsert with its access, deletes, content on request, and `ResyncRequired` for a cursor that cannot be used. A folder connector that works out changes by comparing snapshots, and never delivers a file without its permissions. `contract_problems`, six checks that any connector must pass.
- **In production?** Yes. The contract checks run against every connector in CI, with recorded responses, and against a test library in the customer's own tenant before go-live.

### 3.2 · SharePoint through Microsoft Graph

- **The problem.** Graph pages its changes, throttles busy callers, expires old delta links, and describes permissions as groups, people and links.
- **Our approach.** Every page read before the delta link is kept; the last occurrence of an item counts; Retry-After obeyed for 429 and for 503, never cut short; 410 Gone as a resync; permissions mapped only through the council's signed-off group map, with links, people, site groups and unknown groups reported and granting nothing; a cursor tied to the map, so a change to the map means a full sync.
- **In production?** Yes, with the app registration's permissions agreed with the council's administrators (`Sites.FullControl.All` for the sharing-change header), the delta link stored beside the index, the unmapped and duplicate reports sent to the records manager after each sync, and a full sync each night, compared with the index, because a permission change on a folder is not promised to bring every file under it into the feed.

### 3.3 · The committee system's export

- **The problem.** An export is a full copy with no change feed, an exempt item's audience depends on the date, and one id must never be two documents.
- **Our approach.** Documents built as of an explicit date, so an ending exemption is a change even when the export is not; the last day of an exemption inclusive; a public agenda that names exempt items only by their public title and the paragraph of Schedule 12A; a list of exemptions ending soon.
- **In production?** Yes, with `today` taken in Europe/London. The committee clerk owns the dates; the list of endings goes to them each week, and Module 4 makes sure the index runs on each date.

### 3.4 · From PDF and Word to cited paragraphs

- **The problem.** Extracted text comes with running headers, page numbers, broken words and paragraphs split by page breaks; tables go missing; anchors that count paragraphs move after an edit.
- **Our approach.** Rules for the council's own PDFs, tested on files like theirs; Word read in body order with tables; a scan without text refused; anchors kept for unchanged paragraphs and new numbers for everything else.
- **In production?** Yes, with a sample of each new kind of file checked by a person before it is trusted, and OCR for scans as a separate, reviewed step.

### 3.5 · What arrives is untrusted

- **The problem.** A file's size, type and words are chosen by someone outside the search.
- **Our approach.** Check the file before any parser sees it; refuse on size, type, bytes that do not match the type, zips that expand too far and members that cannot be read; flag personal data in a public document's title or text for a person; remove invisible format characters and mark paragraphs written for a model, without removing their words.
- **In production?** Yes, with the limits agreed with the customer, the parser in a separate process with time and memory limits, flagged documents in a review queue with an owner, and the patterns extended from what the reviews find.

## Check questions

```question
id: recap-deny-by-default
prompt: Across the module, what happens to a document whose permissions the connector cannot express in the council's terms?
options:
  - It is delivered as public, so that nothing is lost
  - It is delivered restricted to nobody, or not at all, and the reason is reported
answer: It is delivered restricted to nobody, or not at all, and the reason is reported
explanation: >-
  A file without metadata is never delivered (3.1); a file with no mapped group is restricted to nobody (3.2). Search
  shows a document to fewer people than its store may, never to more, and someone is told.
```

```question
id: recap-cursor
prompt: Which of these is the caller allowed to do with a cursor?
options:
  - Keep it and give it back
  - Read the token out of it to show the date of the last sync
  - Build one from a date when it has lost the last one
answer: Keep it and give it back
explanation: >-
  A cursor is opaque. A lost or broken cursor is a full sync, compared with the index, which ResyncRequired starts.
```

```question
id: recap-dates
prompt: Why do the committee connector and its tests take the date as an argument instead of reading the clock?
options:
  - Because reading the clock is slow
  - Because the same export means different audiences on different days, and tests must give the same answer every time
answer: Because the same export means different audiences on different days, and tests must give the same answer every time
explanation: >-
  Who may see an exempt paper changes at midnight. With the date as an argument, a test can check the last exempt day
  and the first public day, today and in ten years.
```

## Further reading

- Microsoft Graph: [driveItem delta](https://learn.microsoft.com/en-us/graph/api/driveitem-delta?view=graph-rest-1.0), [list permissions](https://learn.microsoft.com/en-us/graph/api/driveitem-list-permissions?view=graph-rest-1.0) and [throttling guidance](https://learn.microsoft.com/en-us/graph/throttling)
- [Schedule 12A to the Local Government Act 1972](https://www.legislation.gov.uk/ukpga/1972/70/schedule/12A), the descriptions of exempt information
- [pypdf: extract text from a PDF](https://pypdf.readthedocs.io/en/stable/user/extract-text.html) and [python-docx: document objects](https://python-docx.readthedocs.io/en/latest/api/document.html)
- [Prompt injection inside retrieved text](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/39/README.md) in the Azure AI Search labs

**Next:** Module 4, keeping the index fresh, takes the changes the connectors deliver and applies them: only changed paragraphs re-embedded, deletes and permission changes first, a queue in PostgreSQL and a lag the council can see. It is coming soon, as described in [the course plan](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/docs/course-plan.md).
