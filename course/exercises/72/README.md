# The numbers that decide

## Concept

Step 7.1 gave the council a golden set it trusts. This step turns it into the numbers the council signs off: for each audience, how much of what the set expects the search finds, how high the first right answer comes, whether anything leaked or was stale, and how long each search took. Two of those numbers are gates of their own, with no target but zero: a search that leaks one paragraph to a resident fails, however well it finds.

The Azure AI Search labs teach [Precision@k, Recall@k, MRR and NDCG](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/42/README.md) on a cloud service, and the RAG course's lesson on retrieval metrics is still to build ([the RAG course](https://github.com/IcodeNet/icode-course-rag-search)). What is new here is the report per audience, with the leak rate and stale rate beside the scores.

## Theory

**Recall@5: did it find what answers the question?** For one case, recall@5 is the share of its relevant paragraphs that are among the first 5 results: 1 when all are there, 0.5 when one of two is. The audience's recall@5 is the mean over its cases. Five is the number of results the service shows; a paragraph at place 6 is one that nobody reads.

**MRR: how high did the first right answer come?** The reciprocal rank of a case is 1 divided by the place of the first relevant result: 1 at the top, 0.5 second, 0 when none is found. Its mean over the cases, the mean reciprocal rank, rewards putting the answer first, which recall@5 does not see.

**The leak rate and the stale rate, as gates.** The leak rate is the share of cases whose results hold any paragraph the audience may not see, and the report names those paragraphs. A case that shows two such paragraphs is still one case. The stale rate is the share whose results hold a paragraph whose words in the index differ from what the store says now (Module 4). Both are measured from the results, not trusted from the code: a search that forgets its filter, or an index that stopped syncing, shows up here even when every unit test passed.

**Gates, agreed before the build.** `TARGETS` holds the recall@5 that the council agreed per audience, 0.85 here. `gate_failures` turns the report into the sentences that stop a sign-off: any leak, any stale result, recall below its target, or an audience with no cases, because a number from no questions proves nothing. The council's search passes them all; the tests show each gate failing on a search made worse on purpose. Running these gates on every change is course 5's work, [eval gates and production monitoring](https://github.com/IcodeNet/icode-course-fde-evals).

**Compared as they are, never rounded first.** One leak in 2,001 cases is a leak rate of about 0.0005, which is 0 when rounded to three decimal places; a recall@5 of 0.8496 rounds to the agreed 0.85. So `Scores` keeps every number unrounded, the gates compare them as they are, and only what is printed is shortened. `shown`, given, writes up to 6 significant figures and cuts off the rest, rather than rounding them, in the direction away from the pass. A number that must be at least its target is cut down, so a recall@5 of 0.8499999 is written 0.849999, never the 0.85 it is below. A number that must be at most its target is cut up (`shown(rate, "at_most")`), so a leak rate of 1 in 2,001 is written 0.000499751, and a time of 500.0009 against at most 500 would be 500.001, never 500. A miss never reads as equal to its target or better. It never writes powers of ten, so a rate of 1 in 200,001 is written 0.00000499998, not 4.99998e-06.

**What the numbers teach.** The report is more than a pass mark. A resident who types `POL-PKG-010` gets nothing, though `POL-WST-002` is found: a bare reference number is found only when the paragraph's own words quote it (step 5.1), and most of the council's paragraphs do not. That is a finding for the council: index each document's id beside its words, or tell residents to search by title.

**Latency, measured but not gated.** Each search is timed, and the report gives the 95th percentile, the time that 95% of searches stay within, in milliseconds. On PGlite, PostgreSQL in WebAssembly serving one session, the times show the shape and not production numbers (step 1.1), so there is no gate on them here; the capstone measures them on the full server. The tests pass a stand-in clock, so every time in them is exact.

## Check questions

```question
id: recall-vs-mrr
prompt: Two searches both find every relevant paragraph in their first 5 results, one at place 1 and one at place 4. Which number tells them apart?
options:
  - MRR, because it rewards the first right answer coming higher
  - Recall@5, because it counts what is found
answer: MRR, because it rewards the first right answer coming higher
explanation: >-
  Recall@5 is 1 for both. The reciprocal rank is 1 for the first and 0.25 for the second.
```

```question
id: leak-gate
prompt: A change raises residents' recall@5 from 0.90 to 0.95 and leaks one officers' paragraph in one case of 18. Does it pass?
options:
  - No, because the leak rate must be 0 whatever the recall
  - Yes, because recall went up and the leak rate is only 0.056
answer: No, because the leak rate must be 0 whatever the recall
explanation: >-
  A leak is not traded against finding. It has a gate of its own, and the gate is zero.
```

```question
id: measured-not-trusted
prompt: Why measure the leak rate from the results, when the search has a permission filter in every query?
options:
  - Because a change can break the filter, or the index, while every unit test still passes
  - Because the filter is slow
answer: Because a change can break the filter, or the index, while every unit test still passes
explanation: >-
  The report checks what the person would actually have been shown, on the questions people really ask.
```

```question
id: no-latency-gate
prompt: Why does this report measure latency but set no gate on it?
options:
  - Because PGlite's timings are not production numbers, so the capstone measures them on the full server
  - Because latency does not matter to residents
answer: Because PGlite's timings are not production numbers, so the capstone measures them on the full server
explanation: >-
  A gate on a number that does not mean what it says would pass or fail for the wrong reason.
```

## Hands-on

`main.py` holds `K`, `TARGETS`, `Scores` and `p95`. Write four functions, and read `test_main.py` first:

- `recall_at_k(found, relevant, k)` and `reciprocal_rank(found, relevant)` score one case.
- `scores_for(conn, cases, audience, run, k, clock)` gives one audience's numbers.
- `gate_failures(report)` lists what stops the sign-off.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/72   # this step's folder: 72 is step 7.2
python main.py
```

It prints each audience's numbers and the gates.

## Recap and next

Recall@5 and MRR per audience, the leak rate and stale rate as gates of zero, latency measured, and the sentences that stop a sign-off. **Next:** step 7.3 tunes the search's settings by a rule written first, and keeps a change only if the held-out half confirms it.
