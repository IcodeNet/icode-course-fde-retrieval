# Recap: what we learned

Module 0 sets the goal of the course and shows the problem it solves: a search over an organisation's documents that answers every question in a demo, and in a pilot shows people what they may not see, answers from old versions, misses documents asked for by number, and cites words its passages do not contain. This recap goes back over each step: the problem, our approach, and what a team does at work.

There is no hands-on in this step. `notes.md` is yours to fill in.

## What each step solved

### 0.1 · Start here: the goal, the terms and the path

- **The problem.** The words around enterprise retrieval (passage, citation, permission-aware retrieval, row-level security, freshness, hybrid search, reranking, leak rate) are easy to mix up, and the rule for who may see what usually lives in people's heads.
- **Our approach.** One table of terms with an example of each, and how they differ: a passage is found, a citation is claimed; the filter and row-level security keep one rule in two places; the leak rate is never averaged with finding scores. Then the council's rule as code: three audiences, deny by default, and a reason in words that never quotes a title.
- **In production?** Yes, with the rule in the database rather than in Python. Module 2 stores audiences, groups and memberships as tables, applies them inside every search query, and adds row-level security behind them. The rule's tests stay: a mistake in the data never makes a document more visible.

### 0.2 · The demo that passed and the pilot that failed

- **The problem.** The demo's score was 100%, because it counted answers. It did not see two leaks, two stale passages, two missed documents and two unsupported citations.
- **Our approach.** Audit every run against the council's catalogue: who asked, what they may see, which version is in force, what answers the question, and whether each quote is in its paragraph letter for letter. A document both returned and cited is one finding; a superseded version counts once per version, and a withdrawn document once. Each finding is named by id, never by title or text, and each kind is counted against the module that fixes it.
- **In production?** Yes, as the first thing a forward deployed engineer does with a customer's pilot. The pilot's questions become the start of the golden set in Module 7, written per audience, and the leak check becomes a test that runs on every change.

## Check questions

```question
id: recap-deny-by-default
prompt: A document's audience is "Officers", with a capital letter. What should the search do for an officer?
options:
  - Show it, because the officer is clearly meant to see it
  - Hide it from everyone, and report the bad value so the records manager can fix it
answer: Hide it from everyone, and report the bad value so the records manager can fix it
explanation: >-
  Guessing what a broken value means is how a mistake becomes a leak. Deny by default keeps the mistake safe; a report
  gets it fixed. Module 3's connectors check every audience as it arrives.
```

```question
id: recap-four-kinds
prompt: Which kind of finding can better retrieval and ranking fix on their own?
options:
  - leak
  - stale
  - missed
  - unsupported
answer: missed
explanation: >-
  Retrieval and ranking decide which of the passages a person may see are found, and which come first. It cannot make a forbidden passage safe (a
  leak), an old version current (stale), or a wrong quote true (unsupported). Each of those needs its own fix, in its
  own module.
```

```question
id: recap-demo-score
prompt: In your own words, what was wrong with the demo's score of 100%?
answer: >-
  It counted questions that got an answer with a citation. It did not check whether the person was allowed to see the
  passages, whether they were current, whether the right document was found, or whether the quoted words were in the
  cited paragraph.
explanation: >-
  A number that only measures that the system answered always looks good. Module 7 measures finding per audience,
  and keeps the leak rate and the stale rate as separate numbers that must be zero.
```

## Further reading

- [RAG and semantic search, on a laptop](https://github.com/IcodeNet/icode-course-rag-search), the ideas this course builds on: BM25, embeddings and chunking
- [Per-user security trimming](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/37/README.md), the same rule on Azure AI Search, from group claims in a sign-in token
- [PostgreSQL: row security policies](https://www.postgresql.org/docs/current/ddl-rowsecurity.html), the database feature Module 2 uses as the second lock
- [pgvector](https://github.com/pgvector/pgvector), the PostgreSQL extension Module 1 stores and searches vectors with
- [Pydantic: models](https://pydantic.dev/docs/validation/latest/concepts/models/), for the frozen models that read `pilot.json`

**Next:** Module 1 puts the council's documents into PostgreSQL with pgvector, in a schema that keeps every version and paragraph that a citation needs.
