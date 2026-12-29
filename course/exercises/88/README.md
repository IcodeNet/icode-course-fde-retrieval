# The evidence pack and the handover note

## Concept

Step 8.4 answers one question well. The council signs off a service, not a question, against the numbers of step 8.1. Module 7 measured a search and reported the numbers. This step adds what a customer needs in order to trust them: a record of every case that someone outside the team can check line by line, the numbers worked out from that record alone, and a note that says where they were measured and what they do not show.

## Theory

**The pack has three parts.**

| Part | What it is | Who reads it |
|---|---|---|
| `cases.jsonl` | one line per judged question: who asked, what was found, the scores, what leaked, what was stale, how long it took, how fresh the index was, and on which server | the council's reviewer, who can check any number |
| the numbers | step 8.1's criteria, each met, missed or not measured | the person who signs |
| the handover note | the sign-off line, a table of the criteria, what leaked or was stale, and what the pack does not show | everyone, first |

**Each case carries its own evidence.** `record` searches one judged question as its person and keeps `leaked_documents` and `stale_passages` in the case itself. Each case also keeps `freshness_minutes`, how long ago the least recently synced store synced when the case was searched. So `measure` needs nothing but the cases, freshness included, and the reviewer needs no copy of the index or the stores as they were that day. A pack that needs a separate snapshot to be checked can only be checked by the team that made the snapshot.

**Leaks are judged by the store, not by the index.** A paragraph has leaked when the store, as it holds the document now, says the person may not see it. Checking against the index's own rows would miss exactly the failures that matter. An index that missed a narrowing (step 8.3) still says the paragraph is public, so by its own account it never leaks. In the tests, `library.json` stands for what the stores hold now, and a stale or wrongly opened row in the index shows up as a leak or a stale paragraph.

**Stale means different from the store.** A result is stale when its words differ from the store's paragraph at that anchor, or when the store no longer holds it at all. A withdrawn policy that is still in the index is stale even if its words never changed.

**Rates are shares of questions.** The leak rate is the share of an audience's questions whose results hold any leaked document, as in step 7.2. One question that leaks three papers is one question in the rate, and all three papers are named in the note. An audience with no questions gets no numbers at all, which step 8.1 reads as not measured, never as a pass.

**Nothing is rounded before the verdicts.** One leak in 2,001 questions is a leak rate of about 0.0005. Rounded to three decimal places it would be 0, and the gate of zero would pass. In the same way, a 95th percentile of 500.04 milliseconds is over a target of 500, and a store synced 60 minutes and 2.5 seconds ago, 60.04 minutes, is over the 60 the council agreed: step 8.3's alert counts it the same way. While any store has never synced, freshness is not measured at all. `measure` keeps every number as it is, and only the note shortens one when it writes it, with step 8.1's `number`: six significant figures, cut off rather than rounded, in the direction away from the pass, and never in powers of ten. So a recall@5 of 0.8499999 is written 0.849999, never the 0.85 it is below; a p95 of 500.0009 milliseconds is written 500.001, never the 500 it is above; and the resident's MRR of 11/12 is written 0.916666.

**Where latency is measured.** Each case records its server, read from the server itself with `SELECT version()` rather than typed by hand. `p95_ms` is measured only when every case ran on the full PostgreSQL server, because PGlite's times are not production numbers (step 1.1). On PGlite the pack is honest: every score and gate is measured, latency is not, and the sign-off says "Not ready to sign" with the reason. Run it again with `COURSE_DATABASE_URL` set (`npm run database` starts a server) and the same pack measures the latency the council agreed.

**The handover note.** `handover_note` writes Markdown, a plain-text format that GitHub and most editors show with headings and tables. It says, in order, where the numbers were measured and on how many questions per audience, the sign-off line, the table of criteria, the documents that leaked and the paragraphs that were stale, if any, and, on PGlite, why latency is missing. It ends by saying that every number comes from `cases.jsonl`. Cases from more than one server are refused, because a note cannot honestly say where they were measured.

**What the pack does not show.** Sixteen questions are enough to show the method and too few for a real sign-off: a council's golden set grows from the questions people actually ask (step 7.1). The pack measures retrieval, not the quality of the model's answers, which step 8.4 checks one answer at a time. And it is a snapshot of one day. Course 5, [Eval gates and production monitoring](https://github.com/IcodeNet/icode-course-fde-evals), runs these numbers on every change and watches them after release.

## Check questions

```question
id: store-not-index
prompt: An index missed a narrowing and still holds HR-POL-021 as public. Why does the pack still report the leak?
options:
  - Because a leak is judged by the store's access, not by what the index says about itself
  - Because HR-POL-021 is in the golden set
answer: Because a leak is judged by the store's access, not by what the index says about itself
explanation: >-
  By its own rows the index never leaks. The store is the council's source of truth.
```

```question
id: self-contained
prompt: Why does each recorded case carry its leaked documents and stale paragraphs?
options:
  - So that the council's reviewer can check every number from cases.jsonl alone
  - So that the file is smaller
answer: So that the council's reviewer can check every number from cases.jsonl alone
explanation: >-
  A pack that needs the team's snapshot of the index to be checked can only be checked by the team.
```

```question
id: pglite-pack
prompt: On PGlite, every score and gate is met. What does the handover note say?
options:
  - Not ready to sign, because p95_ms is not measured, and why
  - Ready to sign, with latency left out of the table
answer: Not ready to sign, because p95_ms is not measured, and why
explanation: >-
  Latency is one of the agreed numbers. It is measured on the council's server before anyone signs.
```

```question
id: rate-of-questions
prompt: One resident question shows two private papers, and the other seven show none. What is the residents' leak rate?
options:
  - 0.125, one question in eight, with both papers named in the note
  - 0.25, two papers in eight questions
answer: 0.125, one question in eight, with both papers named in the note
explanation: >-
  The rate counts questions that leaked. The note names every paper, so nothing is hidden by counting questions.
```

## Hands-on

`main.py` holds the shapes of a `Case` and a `Recorded` case, the readers and writer of the files, `server_of`, `freshness_minutes`, step 2.1's `may_see`, step 7.2's scores and step 8.1's `criteria_problems`, `verdicts` and `sign_off`. Write three functions, and read `test_main.py` first:

- `record(conn, case, store, now, clock)` searches one case as its person and records it.
- `measure(records)` works out the council's numbers from the cases alone.
- `handover_note(records, report)` writes the note.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/88   # this step's folder: 88 is step 8.5
python main.py
```

It writes `cases.jsonl` beside `main.py` and prints the handover note. With `COURSE_DATABASE_URL` set, it measures on that server, latency included.

## Recap and next

Every case recorded with its own evidence, the numbers from the cases alone, leaks judged by the store, latency only where it means something, and a note that says what it does not show. **Next:** step 8.6 sums up Module 8 and the course.
