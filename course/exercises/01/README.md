# Start here: the goal, the terms and the path

## Concept

A search over a customer's own documents is easy to demonstrate. Load the documents, turn each passage into numbers, find the passages closest to a question, and ask a model to answer from them: it works on the questions the demo was built for. Inside a real organisation the same search meets what the demo never saw. Some documents are for some people only. Documents change every day, and some are withdrawn. They live in several systems that the search does not own. People ask for a policy by its reference number, not in the words of its text. And an answer that quotes a document must say exactly where, so that someone can check it. This course teaches the engineering that makes such a search safe to give a customer's staff and the public.

**The goal.** By the end of this course, you build retrieval for an organisation the way production teams do, in Python: answers from the customer's documents that cite the exact paragraph and say when they cannot find one; results that each person is allowed to see, enforced in the query and again by the database; documents stored and searched in PostgreSQL with pgvector; connectors that bring documents and their permissions from the customer's systems; an index that keeps up as documents change or disappear; hybrid search and reranking, so that a reference number and a paraphrase are both found; and numbers that show the customer how well it finds, and that it shows nobody what they may not see. Every test runs offline and at no cost. The capstone builds the first version of a policy and committee paper search for a synthetic council, [icode-council-policy-search](https://github.com/IcodeNet/icode-council-policy-search). Why: a council's search must find the right paragraph and never show anyone a paper they may not see; at the end you can show the numbers that prove both.

**Who it is for.** You have finished [RAG and semantic search, on a laptop](https://github.com/IcodeNet/icode-course-rag-search), or you already know what it teaches: keyword search with BM25, embeddings and similarity, and cutting documents into chunks. Step 1.7 of [LangChain and LangGraph](https://github.com/IcodeNet/langchain-langgraph-course), [Retrieval and RAG](https://github.com/IcodeNet/langchain-langgraph-course/blob/main/course/exercises/07/README.md), gives the same start through a framework. This course uses those ideas and links back to them rather than teaching them again. You also write Python the way [Production Python for AI engineers](https://github.com/IcodeNet/icode-course-fde-python), course 1 of the track, teaches it (uv, Pydantic, pytest, ruff, mypy, FastAPI), and call models the way [Calling frontier models in production](https://github.com/IcodeNet/icode-course-fde-models), course 2, teaches it (structured output, recorded replies). You need no database experience beyond simple SQL: `SELECT`, `WHERE`, `JOIN`.

**How it runs.** Every example follows Acme Vale District Council, part of acme-council, an invented council. Every resident, officer, councillor, document and figure is made up. The council publishes its policies and most committee papers on its website, keeps some papers back from the public by law, and keeps staff procedures for its own officers. `npm run setup` installs the course's Python packages into its own environment, and the modules that use a database add PostgreSQL in a form that `npm run setup` installs too, so you install no database server yourself.

```text
Module 0   start here: the goal, the terms, and a pilot that failed
Module 1   PostgreSQL and pgvector as the store: a schema for passages you can cite, loading, vectors, exact and approximate search
Module 2   who may see what: the access model as data, the filter inside the query, row-level security, identity per request
Module 3   connectors: a contract, SharePoint through Microsoft Graph, the committee system's export, PDF and Word to paragraphs
Module 4   keeping the index fresh: what changed, deletes and permission changes first, a queue, a new embedding model
Module 5   hybrid search and reranking: full-text search in PostgreSQL, fusion in one query, a cross-encoder
Module 6   answers with citations: quotes checked against the paragraph, "not found", links a resident can follow
Module 7   measuring retrieval for the customer: a golden set per audience, the leak rate, tuning by the numbers
Module 8   capstone (advanced): acme-council's policy and committee paper search
```

Modules 0 to 8 are written. Module 8, the capstone, is also a standalone project a council can run: [icode-council-policy-search](https://github.com/IcodeNet/icode-council-policy-search). Each module starts with what the module before it leaves unsolved.

**New to Icode Workshop?** Watch how it works before you go on: the [short video](https://cdn.jsdelivr.net/gh/IcodeNet/Icode-workshop@bd0797be1fec09676fd2e42664b6fc4026d1062d/docs/video/workshop-how-it-works-90s.mp4) (1 minute 24 seconds) or the [full tour](https://cdn.jsdelivr.net/gh/IcodeNet/Icode-workshop@bd0797be1fec09676fd2e42664b6fc4026d1062d/docs/video/workshop-how-it-works-3min.mp4) (3 minutes 20 seconds). Both show how to read a lesson, run the tests, reset your code and compare it with the solution. They are filmed in another iCode course, so the lessons look different and the buttons are the same. The voice is AI-generated, and [captions](https://github.com/IcodeNet/Icode-workshop/tree/main/docs/video) are available.

## Theory

**The main terms.** These come up in every module.

| Term | What it means | At Acme Vale District Council |
|---|---|---|
| Enterprise retrieval | Finding the passages that answer a question in one organisation's own documents, for its staff or the public, under its rules | The council's policies, committee papers and staff procedures |
| Passage and anchor | A passage is the piece of a document that the search returns, here one paragraph. Its anchor is a short name for it, such as `p4`, that stays the same while the paragraph does | Paragraph `p4` of version 3 of the housing allocations policy, `POL-HSG-014` |
| Citation | An answer's pointer to the passage it comes from, with the words it quotes, so that a person can check it | "lived in Acme Vale for at least three years" from `POL-HSG-014` version 3, paragraph `p4` |
| Permission-aware retrieval | A search that returns only what the person asking may see. Azure AI Search calls the same idea security trimming | A resident never gets an exempt committee paper, even as the tenth result |
| Row-level security | A PostgreSQL feature: rules on a table, kept by the database, about which rows each user may read. A query that forgets its filter still gets only the allowed rows | The second lock behind the search's own filter |
| pgvector and HNSW | pgvector adds a `vector` column type and distance operators to PostgreSQL. HNSW is an index that finds the closest vectors fast by giving up a little accuracy: an approximate nearest-neighbour search | Each paragraph's embedding stored beside its text, searched with an HNSW index |
| Connector | Code that reads documents, their versions and their permissions from a system the customer owns, and reports what changed | The council's document library in SharePoint, and its committee management system |
| Freshness | How closely the index follows the documents at their source. A stale index answers from a version that has changed, or a document that is gone | A withdrawn fees table still found a week after it was taken down |
| Hybrid search and reranking | Hybrid search runs a keyword search and a vector search together and merges their lists. Reranking then scores the best few again with a slower, more careful model, a cross-encoder | `POL-WST-002` found by its number, "bin not emptied" found by its meaning |
| Golden set and leak rate | A golden set is a list of questions with the passages that answer them, judged by people. The leak rate is the share of answers that show someone a passage they may not see | 40 questions from residents, officers and councillors; a leak rate that must be 0 |

How they differ:

- A **passage** is what the search finds. A **citation** is what the answer says about it. A search can find the right passage and the answer still cite it wrongly; step 0.2 shows both.
- The **search's filter** and **row-level security** keep the same rule in two places. The filter makes the search correct and fast; row-level security makes a mistake in the filter harmless. Module 2 builds both, and tests each without the other.
- **Freshness** is about time: the index against the source. **Permissions** are about people. A change of permission is also a change, and Module 4 applies it before any change of content.
- **Hybrid search** finds more of the right passages. **Reranking** puts the best of them first. Neither makes a passage visible to someone who may not see it: the permission filter runs inside both.
- The **golden set** measures finding. The **leak rate** measures safety, and it is not averaged with anything: one leak is a failure, however good the other numbers are.

**Where this course fits.** It is course 4 of the **forward deployed AI engineer** track: engineers who build AI systems inside a customer's organisation and stay until the customer's team runs them. Courses 1 and 2 build the engineering and the model calls under every AI system; this course gives the system the customer's own documents, safely.

| Course | What it adds | Status |
|---|---|---|
| 1. [Production Python for AI engineers](https://github.com/IcodeNet/icode-course-fde-python) | Projects, checks, validation, tests, calls to other systems and a service | Written |
| 2. [Calling frontier models in production](https://github.com/IcodeNet/icode-course-fde-models) | Calling hosted models safely: shapes, tools, streams, failures, cost and a switch of provider | Written up to Module 7 |
| 3. [MCP servers and agent skills for customer systems](https://github.com/IcodeNet/icode-course-fde-agents) | Giving agents safe access to a customer's systems | [Repository](https://github.com/IcodeNet/icode-course-fde-agents) |
| **4. Retrieval in the enterprise (this course)** | Finding the right passage in a customer's own documents, for the right person, and proving it | Written |
| 5. [Eval gates and production monitoring](https://github.com/IcodeNet/icode-course-fde-evals) | Measuring an AI system before release, and watching it after | [Repository](https://github.com/IcodeNet/icode-course-fde-evals) |
| 6. [Data pipelines for AI](https://github.com/IcodeNet/icode-course-fde-data) | Moving and preparing a customer's data for AI | [Repository](https://github.com/IcodeNet/icode-course-fde-data) |
| 7. [Ship it in the customer's environment](https://github.com/IcodeNet/icode-course-fde-ship) | Containers and deployment where the customer runs things | [Repository](https://github.com/IcodeNet/icode-course-fde-ship) |
| 8. [The field engagement capstone](https://github.com/IcodeNet/icode-course-fde-capstone) | A whole engagement, from first meeting to handover | [Repository](https://github.com/IcodeNet/icode-course-fde-capstone) |

The ideas under this course come from two others, and this course does not teach them again:

- [RAG and semantic search, on a laptop](https://github.com/IcodeNet/icode-course-rag-search) teaches [BM25 by hand](https://github.com/IcodeNet/icode-course-rag-search/blob/main/course/exercises/11/README.md), [embeddings and similarity](https://github.com/IcodeNet/icode-course-rag-search/blob/main/course/exercises/12/README.md) and [chunking compared](https://github.com/IcodeNet/icode-course-rag-search/blob/main/course/exercises/13/README.md), with lessons on hybrid search, grounded answers, access rights, metrics and changing documents still to build there. It is the course before this one on the track.
- [Azure AI Search for Apps and Agents](https://github.com/IcodeNet/senior-ai-engineer-labs) runs the same ideas on a cloud search service, in TypeScript: [per-user security trimming](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/37/README.md), hybrid search with rank fusion, the semantic ranker, and retrieval metrics. This course does the same jobs in PostgreSQL, with open-source libraries, and adds what a cloud service does for you: connectors, freshness and the database's own permission rules.

After this course, [course 5, Eval gates and production monitoring](https://github.com/IcodeNet/icode-course-fde-evals) turns Module 7's golden set and leak test into gates that every change to the search must pass, and watches the search in production.

**What it costs: nothing.** No step needs a cloud account or an API key. In every test, the embedding model and the language model are played by **recorded** vectors and replies, saved once in the step's folder, as in [course 2](https://github.com/IcodeNet/icode-course-fde-models) so the tests run offline, give the same answer every time and cost nothing. Trying a real model is optional, and free with Ollama, below. A step that can use a paid provider's key is marked **paid-optional**, reads the key from the environment, never from a file, and its tests still pass without it.

**The database.** Modules 1 to 8 store everything in PostgreSQL with pgvector. The tests run on PGlite, PostgreSQL built to run inside Node.js, which `npm run setup` installs, so the tests need no server and no Docker. Module 1 explains it, and shows how to run the same SQL on a full PostgreSQL server, which is optional. PGlite serves one session at a time, so the few tests that need several sessions at once, such as a pool of connections, run on the full server and are skipped, with the reason, without it. A GitHub codespace starts the full server for you, at no extra cost. On your own computer, [Docker](https://docs.docker.com/get-started/get-docker/) runs it: `npm run database` checks Docker and starts the server on this computer only, prints how to install Docker if it is missing, installs nothing and deletes nothing.

**Try a real embedding model for free (optional).** [Ollama](https://ollama.com/download) is a free program that runs open models on your own computer. No test needs it. To turn the council's paragraphs into real vectors at no cost, install it, then run `npm run local-model` in the `course` folder: it checks that Ollama runs, starts it if it is installed and stopped, and downloads the course's embedding model, `all-minilm:22m` (46 MB, once), the same one the RAG course uses. If Ollama is missing, it prints how to install it, and installs nothing itself. Module 1 is the first to use it.

**A step.** Each step is a folder with a lesson (this page), a starter (`problem/`, shown as **Starter**), tests and a reference solution (`solution/`, shown as **Solution**). You edit your own copy of the starter in **Your code**, and the tests run with **Run tests**. A starter fails with `Not implemented: <function>` until you write the function. The tests are the specification: read them before you write code. [Step 0.1 of course 1](https://github.com/IcodeNet/icode-course-fde-python/blob/main/course/exercises/01/README.md) explains the workshop's buttons in full.

## Check questions

```question
id: filter-and-lock
prompt: The search already filters out what each person may not see. Why does Module 2 add row-level security as well?
options:
  - Because row-level security makes the search faster
  - Because it keeps the same rule in the database, so a query that forgets its filter still returns nothing the person may not see
  - Because the filter only works for residents
answer: Because it keeps the same rule in the database, so a query that forgets its filter still returns nothing the person may not see
explanation: >-
  The filter is written in the search's code, and code changes. A new query, a debugging script or a framework that
  builds its own SQL can leave it out. Row-level security is enforced by PostgreSQL for every query that the search's
  database role runs, so one mistake is not a leak. Module 2 tests each lock with the other one switched off.
```

```question
id: passage-or-citation
prompt: The search returns the right paragraph, and the answer quotes a figure that is not in it. Which part failed?
options:
  - Retrieval, because the paragraph was wrong
  - The answer, because its citation is not backed by the passage it points to
  - Neither, because the right paragraph was found
answer: The answer, because its citation is not backed by the passage it points to
explanation: >-
  Finding and citing are checked separately. Here the finding was right and the citation was not: the quote must
  appear in the cited paragraph, letter for letter. Step 0.2 checks it in code, and Module 6 makes every answer pass
  the check before anyone sees it.
```

```question
id: leak-not-averaged
prompt: A new search finds the right passage for 95% of the golden set, against 80% before, and shows one resident one exempt paper. Is it better?
options:
  - Yes, because 95% is higher than 80%
  - No, because a leak is a failure on its own, and it is not traded against finding more
answer: No, because a leak is a failure on its own, and it is not traded against finding more
explanation: >-
  The council can explain a search that misses a document. It cannot take back an exempt paper shown to the public.
  Module 7 reports the leak rate apart from the finding scores, and a release needs it at zero.
```

```question
id: why-recorded
prompt: In your own words, why do this course's tests use recorded vectors and replies rather than a real model?
answer: >-
  Recorded vectors and replies give the same result every time, need no network, no key and no download, and cost
  nothing, so a failing test points at our code. They can also hold the hard cases on purpose, such as a paraphrase
  that a vector search finds and a keyword search misses.
explanation: >-
  A real model tests the model; its numbers change when it is updated, and it has to be downloaded or paid for. This
  course tests the retrieval code around it. A learner who wants to see real vectors runs the optional Ollama model.
```

## Hands-on

Before any database, write the council's first rule in code: who may see which document. The council's records manager gives every document one of three audiences:

- **public:** published on the website, for everyone;
- **officers:** for the council's own staff, the people in the group `officers`;
- **restricted:** for the people in at least one of the document's `allowed` groups, such as `committee:cabinet` (the members of the Cabinet) or `service:property` (the officers of the property service).

Councillors are elected members, in the group `members`; they are not officers. `main.py` holds `Person` and `Document`, frozen Pydantic models ([course 1, Module 2](https://github.com/IcodeNet/icode-course-fde-python) teaches them). Write three functions, and read `test_main.py` first:

- `may_see(person, document)` is `True` only when the rule above lets the person in. **Deny by default:** a restricted document with no allowed groups lets nobody in, and an audience the council does not use, such as `"Public"` with a capital letter, lets nobody in. A mistake in the data must never make a document more visible.
- `visible(person, documents)` keeps the documents the person may see, in their order.
- `explain(person, document)` says why, in the exact words its docstring gives. It never quotes the document's title: a title such as "Disposal of land at Mill Lane depot" can say more than its owner wants. Its reasons are for the information governance officer's log, and are never shown to the person asking: what the asker sees when something is withheld is the subject of step 2.5.

Press **Run tests**. Red at the start is normal.

**Then run it.** Leave the terminal that runs `npm start` open. Open a second one, go to the `course` folder in it, and run:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/01   # this step's folder: 01 is step 0.1
python main.py
```

On Windows, activate with `.venv\Scripts\activate`. It prints, for three people and three documents, who may see what and why. `npm run doctor` checks the course's packages and says whether Ollama is running.

## Recap and next

You know the goal of the course, its main terms and how they differ, where it sits on the forward deployed AI engineer track, that it costs nothing, and you have the council's first rule in code. **Next:** step 0.2, the pilot of a demo search that answered every question, and what it got wrong.
