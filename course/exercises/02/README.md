# The demo that passed and the pilot that failed

## Concept

Step 0.1 wrote the council's rule for who may see which document. This step shows what happens to a search that does not use it, or anything else this course teaches. A supplier showed Acme Vale District Council a demo search over its documents. It answered every question it was asked, with citations, and the council agreed to a pilot: eight questions from a resident, two officers and a councillor, run through the demo and saved in `pilot.json`. The demo's own score is 100%: every question got an answer with a citation. Your job is the forward deployed engineer's first job on a new engagement: find out what that score hides, in a form the council's steering group can read.

Nothing in this step uses a model or a database. `pilot.json` holds what the demo returned and what its answers cited, and the council's catalogue: every document, its audience, its versions and paragraphs, and the version the council publishes now. Each document and question is invented, and each failure is one that real searches make.

## Theory

**What the pilot shows.** Read `pilot.json` beside this table. Each run is one question: who asked it, the documents that answer it (`expected`, agreed with the council's officers), what the search returned in rank order (`results`), and what the answer cited (`citations`).

| Question | Asked by | What went wrong | Kind |
|---|---|---|---|
| q1. How long must I have lived in Acme Vale to join the housing register? | A resident | The answer quotes version 2 of the housing allocations policy, "two years". Version 3, the one in force, says three | stale |
| q2. Is the council selling the Mill Lane depot? | A resident | The top result is the exempt Cabinet paper, with its reserve price | leak |
| q3. What does POL-WST-002 say about missed collections? | A resident | The policy asked for by its number is not found: a search by meaning does not match a reference number | missed |
| q4. What is the reserve price for the Mill Lane depot? | A property officer | The officer may see the paper, and the answer quotes "£1.2 million". The paper says £1.15 million | unsupported |
| q5. When do I log a lone visit? | A housing officer | Nothing | |
| q6. How much is a taxi driver licence? | A resident | The answer quotes last year's fees table, which the council has withdrawn, and this year's is sixth | stale, missed |
| q7. Which roads are in the new parking zone? | A resident | The answer comes from a draft that only the policy team may see | leak |
| q8. Is the depot sale on the Cabinet agenda? | A councillor on the Cabinet | The citation points to paragraph `p9` of the agenda, which does not exist | unsupported |

**Four kinds of finding.** Each is a different failure, and a different module of this course fixes it:

- **leak:** the search returned or cited a document the person asking may not see. It counts wherever the document appears, not only in the top five: results further down are still shown on screen, written to logs and kept in caches. A document that is not in the catalogue at all is a leak too, because nobody can show that the person may see it. Module 2 fixes it.
- **stale:** a passage from a version the council no longer publishes, or from a document withdrawn at its source. The text was true once. Module 4 fixes it.
- **missed:** a document that answers the question, that the person may see, and that is not among the top five results the answer is written from (`TOP_K`). A document the person may *not* see is never missed: leaving it out is right. Module 5 fixes it.
- **unsupported:** a citation that its passage does not back: the version or the paragraph does not exist, or the quoted words are not in the paragraph. Module 6 fixes it.

**How exact is "in the paragraph"?** Letter for letter, after making every run of spaces and line breaks one space (`normalise`, given). "£1.2 million" is not "£1.15 million", and "log every lone visit" is not "Log every lone visit": a citation exists so that a person can find those exact words. An empty quote backs nothing. This is a strict check on purpose; Module 6 discusses when an answer may paraphrase, and how it says so.

**One finding, once.** The exempt paper in q2 is both returned and cited. That is one leak, not two: the council wants to know which documents went to which person, not how many times. A superseded version counts once per version, and a withdrawn document once.

**A report that does not leak.** The audit goes to the council's steering group, and not everyone in it may read an exempt paper. So a finding names the document by its id and never repeats its title, a paragraph's text or a quote. Step 0.1's `explain` kept to the same rule.

**Why the demo's score said 100%.** `demo_score` counts the questions answered with at least one citation. It measures that the demo answered, not whether it was allowed to, whether the answer was current, whether it found the right document, or whether the citation is true. Module 7 measures what the council can rely on instead: finding scores per audience, and a leak rate that must be zero.

## Check questions

```question
id: leak-below-top-k
prompt: An exempt paper comes back as the seventh result for a resident's question. The answer is written from the top five only. Is it a leak?
options:
  - No, because the answer never used it
  - Yes, because results below the top five are still shown, logged or cached, and the resident may not see the paper
answer: Yes, because results below the top five are still shown, logged or cached, and the resident may not see the paper
explanation: >-
  The search returned it to the resident's request, so it has left the place where it was safe. A results page, a log
  line or a cache entry can show it. Module 2 makes sure it is never returned, at any rank.
```

```question
id: never-missed
prompt: The exempt Cabinet paper answers a resident's question about the depot's price. The search does not return it. What does the audit report?
options:
  - A missed document, because it answers the question
  - Nothing, because the resident may not see it, so leaving it out is right
  - A leak, because the question is about it
answer: Nothing, because the resident may not see it, so leaving it out is right
explanation: >-
  "Missed" means a document that the person may see and the search did not find. For a resident the right answer is
  the public agenda, which says the item is exempt. Golden sets in Module 7 are written per audience for this reason.
```

```question
id: stale-but-supported
prompt: In q1 the quote "lived in Acme Vale for at least two years" is in version 2, paragraph p4. Why is the answer still wrong?
options:
  - Because the quote is unsupported
  - Because version 2 is superseded by version 3, so the answer is backed by a passage that is no longer true
  - Because a resident may not see the housing policy
answer: Because version 2 is superseded by version 3, so the answer is backed by a passage that is no longer true
explanation: >-
  The citation is honest about where its words come from; the passage is out of date. A stale index gives answers
  that pass a citation check and are still wrong. Module 4 keeps the index in step with the council's documents.
```

```question
id: why-ids-only
prompt: Why does each finding name a document by its id, and never quote its title or text?
answer: >-
  The audit report goes to people who may not be allowed to read some of the documents it is about, such as an exempt
  paper. A title or a quote in the report would show them the very thing the finding is about. The id is enough for
  someone who may see the document to look it up.
explanation: >-
  A report about leaks must not leak. The same rule holds for logs, error messages and dashboards in later modules:
  they name a document by its id.
```

## Hands-on

`main.py` reads `pilot.json` into Pydantic models (`Pilot`, `Document`, `Run` and the rest), and gives you step 0.1's `may_see`, `normalise` and `demo_score`. Write three functions, and read `test_main.py` first:

- `audit_run(run, pilot, k=TOP_K)` returns every finding for one run, each once, sorted by kind in the order of `KINDS`, then by document, then by detail. The docstring gives the exact words of each detail, and the order of the checks for a citation. An asker who is not one of the pilot's people raises `ValueError`, because nobody can say what they may see.
- `audit(pilot, k=TOP_K)` returns the findings of every run, run by run.
- `summary(findings)` returns one line per kind, zeros included, with the module that fixes it: `"leak: 2 findings. Module 2, who may see what, fixes it."`

Press **Run tests**. Red at the start is normal; two tests pass on the starter, because they check the pilot file and the demo's own score.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/02   # this step's folder: 02 is step 0.2
python main.py
```

It prints the demo's score, every finding and the summary: two of each kind. **Experiment:** change q5's quote in `pilot.json` (in your playground's copy) to "Log every lone visit in the diary", and run it again: one more finding, which the demo's score does not notice.

## Recap and next

The demo answered every question, and the audit found eight problems of four kinds, each one a module of this course. **Next:** the recap of Module 0, then Module 1 puts the council's documents into PostgreSQL with pgvector, in a schema that keeps every version and paragraph that a citation needs.
