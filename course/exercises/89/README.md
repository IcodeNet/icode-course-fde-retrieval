# Recap: what we learned

Module 8 builds acme-council's policy and committee paper search end to end: success criteria written as numbers before the build, a service where each person signs in and searches under both locks, an index fed from two stores and kept fresh, answers checked in code before anyone sees them, and an evidence pack the council can check line by line. The same project, as a standalone repository a council can run, is [icode-council-policy-search](https://github.com/IcodeNet/icode-council-policy-search). This recap goes back over each step: the problem, our approach, and what a team does at work.

There is no hands-on in this step. `notes.md` is yours to fill in.

## What each step solved

### 8.1 · The council's brief and its success criteria

- **The problem.** Without numbers agreed first, the end of a project is an argument, and a leak can be traded against a good score.
- **Our approach.** Scores per audience, the leak rate and stale rate as gates of zero, the times for the whole service; checks that refuse a criterion nobody can sign against; and a sign-off that never counts a number that was not measured.
- **In production?** Yes, with the criteria agreed in a meeting, kept in the repository and changed only by agreement, together with the parts of a brief that are agreed in words: cost, support hours, accessibility and who owns the documents.

### 8.2 · The service

- **The problem.** Each part works alone. The joins are where a broken sign-in becomes a resident's search, or a pooled connection runs as the database's own user.
- **Our approach.** One FastAPI route; a header read strictly, with a wrong one refused; a pooled connection per request; `as_person` for every request, a resident's too, so that row-level security stands behind a filter with a bug.
- **In production?** Yes, with a rate limit, an audit log of searches that names no private paper, a health check, the signing key from a secret store, and the service run where the council runs things ([course 7](https://github.com/IcodeNet/icode-course-fde-ship)).

### 8.3 · Ingestion

- **The problem.** Two stores feed one index, and a store that is down must not hold up a delete, while a paper must not become public before its new words arrive.
- **Our approach.** Each page in two parts: deletes and access taken away at once, then the content with the page's cursor in one transaction; a full sync when no cursor is stored or a cursor expires, started again from the beginning if one stopped part way, withdrawing what the store no longer lists; freshness alerts in a sentence.
- **In production?** Yes, with the real connectors of steps 3.2 and 3.3, step 4.3's queue between them and the index, a nightly full sync, tombstones for what was withdrawn, and the alerts sent to the team that runs the service.

### 8.4 · Search and answers

- **The problem.** A model can cite a paper the person was never given, and a check that names it leaks it.
- **Our approach.** Search as the person; no model call without paragraphs; every sentence cited, every citation to a paragraph given, every quote in its paragraph; a withheld answer, and a problem that names nothing private.
- **In production?** Yes, with a real model behind the same interface (course 2), answers from replaced versions where the council wants them (step 6.2), and the meaning of answers judged by people or a checked judge model (course 5).

### 8.5 · The evidence pack and the handover note

- **The problem.** Numbers the customer cannot check are numbers they have to take on trust.
- **Our approach.** Each case recorded with its own leaks and stale paragraphs; the numbers from the cases alone; leaks judged by the store, not the index; latency only on the full server; a note that says where it was measured and what it does not show.
- **In production?** Yes, with a golden set grown from the questions people ask, the pack made on the council's own server before sign-off, and the same numbers run on every change and watched after release ([course 5](https://github.com/IcodeNet/icode-course-fde-evals)).

## Check questions

```question
id: recap-not-measured
prompt: In step 8.1, why is a number that was not measured never met?
options:
  - Because a sign-off that skips it tells the council something nobody knows
  - Because unmeasured numbers are always bad
answer: Because a sign-off that skips it tells the council something nobody knows
explanation: >-
  Not measured is a third answer, beside met and missed. It stops the sign-off until the number is measured.
```

```question
id: recap-two-locks
prompt: Which part of step 8.2 makes row-level security apply to a resident who has not signed in?
options:
  - Running every search inside as_person, with no groups for a resident
  - Refusing a header that is there but wrong
answer: Running every search inside as_person, with no groups for a resident
explanation: >-
  Outside as_person the search runs as the database's own user, and row-level security does not apply to that user.
```

```question
id: recap-order
prompt: In step 8.3, what goes in a transaction of its own, before any content is fetched?
options:
  - Deletes and narrowings, the changes that only take access away
  - Widenings, so that new readers are not kept waiting
answer: Deletes and narrowings, the changes that only take access away
explanation: >-
  A widening waits for its content, so that nobody new sees the old words.
```

```question
id: recap-store
prompt: In step 8.5, what is a leak judged against?
options:
  - The store's access to the document now
  - The index's own rows
answer: The store's access to the document now
explanation: >-
  An index that missed a narrowing says, by its own rows, that it never leaks.
```

## Further reading

- [icode-council-policy-search](https://github.com/IcodeNet/icode-council-policy-search), this capstone as a standalone project a council can run
- [RFC 6750](https://www.rfc-editor.org/info/rfc6750/), bearer tokens in the Authorization header
- [FastAPI's documentation](https://fastapi.tiangolo.com/), and course 1, [Production Python for AI engineers](https://github.com/IcodeNet/icode-course-fde-python), for services in Python
- Microsoft Learn, [driveItem: delta](https://learn.microsoft.com/en-us/graph/api/driveitem-delta?view=graph-rest-1.0), for the delta query and its full sync
- [Schedule 12A to the Local Government Act 1972](https://www.legislation.gov.uk/ukpga/1972/70/schedule/12A), the exempt information behind the cabinet's private papers

**Next:** [course 5, Eval gates and production monitoring](https://github.com/IcodeNet/icode-course-fde-evals), turns the golden set and the leak test into gates on every change, and watches the freshness lag in production. [Course 7, Ship it in the customer's environment](https://github.com/IcodeNet/icode-course-fde-ship), deploys this service where the council runs things.
