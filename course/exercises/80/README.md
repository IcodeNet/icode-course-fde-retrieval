# The council's brief and its success criteria

## Concept

Modules 1 to 7 each solved one part of the council's search, and Module 7 measured the whole. What none of them did is the thing a customer asks for first: a written agreement, before the build, of what "good enough to switch on" means. Without one, the end of a project is an argument. The team shows recall, the council asks about leaks, and someone remembers that latency was never discussed.

This module is the capstone. It builds acme-council's policy and committee paper search end to end: the service (step 8.2), ingestion from two stores (step 8.3), search and cited answers (step 8.4), and the evidence pack the council signs (step 8.5). The same project, as a standalone repository a council can run, is [icode-council-policy-search](https://github.com/IcodeNet/icode-council-policy-search). It starts here, with the brief and its success criteria written as numbers.

The capstone is marked advanced because each step joins the work of several modules, and its lessons point back to the step that taught each part instead of teaching it again.

## Theory

**The brief.** Acme Vale District Council, an invented council, wants one search for its residents, officers and councillors over two stores: the policy library, on SharePoint, and the committee system, which holds agendas and papers. Residents see public documents. Officers also see officers' procedures. Councillors on the cabinet also see the papers that the law lets a council keep private for a time. In England these are exempt items under [Schedule 12A to the Local Government Act 1972](https://www.legislation.gov.uk/ukpga/1972/70/schedule/12A), which step 3.3 explains. Each answer quotes the paragraph it comes from, or says that nothing the person may see answers the question.

**Success criteria, as numbers.** `criteria.json` holds what the council and the team agreed, one number per line, each with its reason in the council's own words:

| Number | For | Agreed | What it means |
|---|---|---|---|
| `recall_at_5` | each audience | at least 0.85 | At least 85 in every 100 of the paragraphs the officers judged right for a question are among the first 5 results (step 7.2) |
| `mrr` | each audience | at least 0.6 | The mean reciprocal rank: 1 divided by the place of the first right paragraph, averaged over the questions. 0.6 means it usually comes first or second |
| `leak_rate` | each audience | at most 0 | The share of questions whose results hold a paragraph the person may not see |
| `stale_rate` | each audience | at most 0 | The share of questions whose results show words that the store has since changed |
| `p95_ms` | the whole service | at most 500 | 95 in every 100 searches come back within 500 milliseconds, half a second, on the council's PostgreSQL server |
| `freshness_minutes` | the whole service | at most 60 | Every store has synced within the last hour (step 4.5) |

**What makes a criterion fit to sign against.** Writing numbers down is not enough. Each must be one that the team can measure and the council can check, so `criteria_problems` refuses these:

- **A gate that is not zero.** A leak rate "at most 0.01" trades one resident in a hundred seeing a private paper against a better score. The leak rate and the stale rate are gates: at most 0, always (step 7.2).
- **A score that cannot be reached, or means nothing.** A recall@5 "at least 85" was meant as 85 in every 100, and as written can never be met. A target of 0 is always met. A score is at least a target above 0 and at most 1.
- **A number for the wrong people.** A leak rate for "all" hides that residents are the ones it leaks to. The scores and gates are per audience, and the times are for the whole service, because the council's server answers everyone.
- **A number agreed twice, or not at all.** Two different targets for one number leave the sign-off to whoever reads first. Every audience needs all four of its numbers, and the service needs both times.

**Not measured is not met.** Some numbers cannot be measured everywhere. On PGlite, PostgreSQL running in WebAssembly in one session, a search's time is not a production number (step 1.1). So `verdicts` gives three answers, not two: met, missed, or not measured. A number that was not measured is never met. A sign-off that skips what it could not measure tells the council something it does not know.

**One line that decides.** `sign_off` turns the verdicts into what the council reads first: "Ready to sign" only when every criterion is met and `criteria_problems` finds nothing wrong with the criteria themselves, and otherwise "Not ready to sign", with one line for each problem and each number that stops it. Each number is written by `number`, given, as step 7.2's `shown` writes it: up to six significant figures, cut off rather than rounded, in the direction away from the pass. `sign_off` passes each criterion's comparison to it. So a recall@5 of 0.8499999 reads "measured 0.849999, agreed at least 0.85", never "measured 0.85", and a p95 of 500.0009 milliseconds reads "measured 500.001, agreed at most 500", never "measured 500". Numbers that meet criteria with a leak target of 1, or with no leak criterion at all, prove nothing, so the sign-off checks the criteria it was given before it believes them. A sign-off with no criteria at all is not ready either, because agreeing to nothing proves nothing.

**What this step leaves out, on purpose.** A real brief also covers cost, support hours, accessibility and who owns the documents. Those are agreed in words. This step keeps to the numbers that the code can check, and names the rest as the brief's job. [Course 8, the field engagement capstone](https://github.com/IcodeNet/icode-course-fde-capstone), writes the whole brief with a customer.

## Check questions

```question
id: gate-not-target
prompt: The council's project lead asks for the leak rate to be "at most 0.01, to be realistic". What does criteria_problems say?
options:
  - That a gate is at most 0, because a leak is not traded against anything
  - Nothing, because 0.01 is between 0 and 1
answer: That a gate is at most 0, because a leak is not traded against anything
explanation: >-
  At 0.01, one question in a hundred may show a resident a private paper, and the sign-off would still pass. The leak
  rate has no target but zero.
```

```question
id: not-measured
prompt: On PGlite, p95_ms is not measured. Every other criterion is met. What does sign_off say?
options:
  - Not ready to sign, with a line saying that p95_ms is not measured
  - Ready to sign, because nothing was missed
answer: Not ready to sign, with a line saying that p95_ms is not measured
explanation: >-
  A number nobody measured is not met. The council signs only what was shown to it, so the latency is measured on its
  own server first (step 8.5).
```

```question
id: per-audience
prompt: Why is recall@5 agreed for each audience, and not once for everyone?
options:
  - Because one high number for everyone can hide one audience that is served badly
  - Because each audience has its own server
answer: Because one high number for everyone can hide one audience that is served badly
explanation: >-
  Officers ask more questions than councillors. A search that fails councillors can still score well over everyone.
```

```question
id: why-before
prompt: Why are the criteria written before the build?
options:
  - So that the end of the project checks an agreement, instead of starting an argument
  - So that the team can choose numbers its search already meets
answer: So that the end of the project checks an agreement, instead of starting an argument
explanation: >-
  Numbers chosen after the results are in tend to be the ones the results meet. Written first, they mean the same to
  both sides.
```

## Hands-on

`brief.py` holds the criteria's shape and loads `criteria.json`. `main.py` holds `number`, which writes a number as a report does. Write three functions, and read `test_main.py` first:

- `criteria_problems(criteria)` lists what makes the criteria unfit to sign against.
- `verdicts(criteria, measured)` compares each criterion with what was measured.
- `sign_off(report)` writes the line that decides.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/80   # this step's folder: 80 is step 8.1
python main.py
```

It checks the council's criteria and shows the sign-off for measurements made on PGlite: not ready, because latency is not measured there.

## Recap and next

The council's brief as numbers: scores per audience, leaks and stale results as gates of zero, the times for the whole service, and a sign-off that never counts what was not measured. **Next:** step 8.2 builds the service that residents, officers and councillors sign in to.
