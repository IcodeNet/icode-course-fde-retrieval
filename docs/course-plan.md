# Course plan: Retrieval in the enterprise

Course 4 of the forward deployed AI engineer track. This plan is written in the seven-part shape of [`AGENTS.md`](../AGENTS.md) ("Plan a course from these examples"). Modules 0 to 8 are written; the tables below give each step.

## The plan in seven parts

- **Problem:** a search over a customer's documents answers every question in a demo. Inside the organisation it shows people papers they may not see, answers from versions that have changed and documents that are gone, misses a policy asked for by its reference number, and cites words its passage does not contain. The demo's own score does not see any of it.
- **Goal:** build retrieval for an organisation the way production teams do, in Python: answers that cite the exact paragraph and say when nothing answers; results limited to what each person may see, by a filter in every query and by PostgreSQL row-level security behind it; passages and vectors in PostgreSQL with pgvector; connectors that bring documents and their permissions from the customer's systems; an index that keeps up with changes, deletes and permission changes; hybrid search and reranking; and numbers, per audience, that show how well it finds and that it leaks nothing. All of it tested offline, at £0.
- **Main terms:** enterprise retrieval; passage and anchor; citation; permission-aware retrieval (security trimming); row-level security; pgvector and HNSW (approximate nearest-neighbour search); connector and delta (a feed of what changed); freshness; hybrid search and reciprocal rank fusion; reranking with a cross-encoder; golden set and leak rate.
- **Before:** [RAG and semantic search, on a laptop](https://github.com/IcodeNet/icode-course-rag-search) for BM25, embeddings and chunking (assumed, linked, not taught again). Course 1, [Production Python for AI engineers](https://github.com/IcodeNet/icode-course-fde-python), for uv, Pydantic, pytest, httpx fakes, retries and FastAPI. Course 2, [Calling frontier models in production](https://github.com/IcodeNet/icode-course-fde-models), for structured output, recorded replies and provider adapters. Simple SQL. [Course 3, MCP servers and agent skills for customer systems](https://github.com/IcodeNet/icode-course-fde-agents) is on the same path and is not required.
- **Lessons:** Module 0, start here (written): the council's first rule in code, and the audit of a pilot that failed, whose four kinds of finding map to Modules 2, 4, 5 and 6 → 1, PostgreSQL and pgvector as the store → 2, who may see what → 3, connectors → 4, keeping the index fresh → 5, hybrid search and reranking → 6, answers with citations → 7, measuring retrieval for the customer → 8, capstone (advanced).
- **Ends with:** the first version of **[Councils 3, policy and committee paper search](https://github.com/IcodeNet/icode-council-policy-search)**, for acme-council: a FastAPI service where residents, officers and councillors sign in and search the council's policies and committee papers; PostgreSQL with pgvector and row-level security; two connectors played by recorded responses; a freshness job; hybrid search with reranking; answers that quote and link the exact paragraph, or say they cannot find one; and an evidence pack (golden-set report per audience, leak rate 0, stale rate 0, latency) the council can sign off.
- **Next:** [course 5, Eval gates and production monitoring](https://github.com/IcodeNet/icode-course-fde-evals) turns Module 7's golden set and leak test into CI gates and monitors the freshness lag in production. [Course 7, Ship it in the customer's environment](https://github.com/IcodeNet/icode-course-fde-ship) deploys the capstone. [Course 8, The field engagement capstone](https://github.com/IcodeNet/icode-course-fde-capstone) can start from it. The Forward Deployed newsletter's edition 7, "Enterprise retrieval" (Saturday 23 January 2027), links Module 2 if it is live and reviewed by Thursday 21 January.

## Why the modules are in this order

- **1 before 2:** row-level security and a filter inside the query need the tables and the vector index they protect.
- **2 before 3:** a connector brings permissions with every document, and needs the access model to map them into.
- **3 before 4:** freshness is about what connectors report: changes, deletes and permission changes.
- **4 before 5:** hybrid search and reranking are tuned on an index that is complete and current; tuning a stale index tunes the wrong thing.
- **5 before 6:** the answer cites what retrieval found; better retrieval first, then the answer.
- **6 before 7:** Module 7 measures the whole path, retrieval and citations, and needs both.
- **Measuring last, but not only last.** Each module measures its own change with recall@k on a small golden set from the RAG course's method. Module 7 adds what a customer signs off: judgments per audience, the leak rate and stale rate as separate gates, and tuning on one split confirmed on another.

## What's new here

Every lesson names the existing lesson it builds on, or says "new". "RAG" is [RAG and semantic search, on a laptop](https://github.com/IcodeNet/icode-course-rag-search); "Labs" is [Azure AI Search for Apps and Agents](https://github.com/IcodeNet/senior-ai-engineer-labs), whose step numbers are the ones its workshop shows. A RAG lesson marked (to build) is in that course's plan and not yet written; until it is, the FDE lesson gives the idea in two or three sentences and links the Labs lesson.

| Step | Lesson | Builds on | What is new here |
|---|---|---|---|
| 0.1 | Start here | RAG 0.1 (the terms of search and RAG) | The enterprise terms; the council's access rule in code, deny by default |
| 0.2 | The demo that passed and the pilot that failed | Labs 7.3 (citation checks in code) | The audit by kind, per person: leaks, stale passages, misses and unsupported citations, named by id |
| 0.3 | Recap | Steps 0.1 and 0.2 | New, no new content |
| 1.1 | A database on your laptop | New | PGlite and a full PostgreSQL from the same psycopg code; checks of the server and pgvector; what PGlite is not (one session; no pooling, no locks across sessions, no real performance or operations) |
| 1.2 | A schema for passages you can cite | RAG 1.3 (chunking compared) | Documents, versions and paragraphs with stable anchors; migrations applied once |
| 1.3 | Loading in transactions | Course 1 (Pydantic validation) | One transaction per document version, `executemany` for the paragraphs (`COPY` only on the full server, because PGlite's socket server does not support it), a document upsert that an older version cannot apply |
| 1.4 | Vectors in pgvector | RAG 1.2 (embeddings and similarity); Labs 4.3 (vector fields and HNSW) | The `vector` column sized for one model, the model's name in the key; distance operators; the course's stand-in embedding model in tests |
| 1.5 | Exact or approximate | Labs 4.3 (HNSW profiles) | HNSW in pgvector; `ef_search`; the index's recall measured against an exact scan; iterative index scans on PGlite |
| 2.1 | The access model as tables | Step 0.1; Labs 6.2 (per-user security trimming) | Groups, memberships and audiences in PostgreSQL; deny by default in SQL |
| 2.2 | The filter inside the query | Labs 5.1 (vector queries: k, filters, preFilter and postFilter; post-filtering returns fewer than k); Labs 6.1 (a server-built filter the caller cannot widen); RAG (to build: access rights) | The filter in pgvector's HNSW query; `ef_search` cutting filtered results short and iterative index scans fixing it; counts that leak |
| 2.3 | Row-level security, the second lock | New | Roles, `FORCE ROW LEVEL SECURITY`, policies on session settings; tests with the filter left out |
| 2.4 | One request, one identity, one pooled connection | Labs 6.2 (group claims); course 1 Module 5 (FastAPI dependencies) | `SET LOCAL` inside a transaction so a pooled connection never keeps the last person's groups; groups from a verified token. Its concurrency tests run on the full server |
| 2.5 | Leaks around the passage | Labs A2.1 (tenant isolation and document ACLs) | Titles, snippets, counts, caches and logs that leak without returning a passage; what the asker sees when something is withheld |
| 3.1 | A connector contract | Course 2 7.1 and 7.2 (an interface of our own; contract tests) | One `Protocol` for every document store: changes since a cursor, content, versions, permissions, deletes |
| 3.2 | SharePoint through Microsoft Graph | Course 1 Module 4 (httpx, retries) | Delta queries, paging, the delta link saved after the last page, deleted items, throttling, permissions mapped to groups; recorded Graph responses |
| 3.3 | The committee system's export | New | Meetings, agenda items, exempt items and the date an exemption ends |
| 3.4 | From PDF and Word to cited paragraphs | RAG 1.3 (chunking compared) | Text extraction, headers and page numbers removed, headings kept, anchors that survive an edit elsewhere |
| 3.5 | What arrives is untrusted | Labs 6.4 (prompt injection in retrieved text) | Limits and checks at ingestion: size, type, encoding, personal data flagged, instructions in text marked |
| 4.1 | What changed | RAG (to build: documents that change) | Content hashes per paragraph; re-embedding only what changed |
| 4.2 | Deletes and permission changes first | New | Tombstones; a withdrawn document gone from search within the agreed time; narrowings applied before content and widenings only with it; each page saved with its cursor; a full sync that withdraws what it does not list |
| 4.3 | A queue in PostgreSQL | New | `FOR UPDATE SKIP LOCKED`, retries with back-off, items that keep failing set aside. Its concurrency tests run on the full server |
| 4.4 | A new embedding model without downtime | New | A second model's vectors beside the first (rows under its own name; a column of its own size when the size differs), backfill, switch by a setting, switch back |
| 4.5 | Freshness you can show | New | The lag per source, and a check that alerts when it grows |
| 5.1 | Full-text search in PostgreSQL | RAG 1.1 (BM25 by hand) | `tsvector`, `websearch_to_tsquery`, the `english` and `simple` configurations, reference numbers; how `ts_rank` differs from BM25 |
| 5.2 | Hybrid search in one query | RAG (to build: hybrid search); Labs 5.2 (hybrid search and RRF) | One SQL query with the permission filter in both branches; candidate pool sizes |
| 5.3 | Reranking with a cross-encoder | Labs 5.3 (semantic ranker) | An open cross-encoder run by us; how many to rerank, at the cost of one pass of the model for each (the time is measured in Module 7); recorded scores in tests, from a clearly labelled stand-in |
| 6.1 | Citations to the paragraph | Course 2 Module 2 (structured output); Labs 8.1 and 8.3; Labs 7.3 (groundedness, relevance and citation fidelity); LangChain 1.7 (Retrieval and RAG); RAG (to build: grounded answers) | A structured answer with anchors and quotes; every quote checked in code against its passage before anyone sees it |
| 6.2 | Not found, partly found, superseded | Labs 8.2 (empty results and "I don't know"); LangChain 1.7 (Retrieval and RAG); RAG (to build: grounded answers) | Partial answers; dates and versions of policies in the answer |
| 6.3 | Links a resident can follow | New | Deep links to the paragraph on the public site, staff links to the source system, links that never reveal an exempt title |
| 7.1 | A golden set per audience | Labs 7.2 (a labelled evaluation set); RAG 1.1 (golden set) | Questions from residents, officers and councillors, judged per audience with the council's officers |
| 7.2 | The numbers that decide | Labs 7.1 (Precision@k, Recall@k, MRR, NDCG); RAG (to build: retrieval and answer metrics) | Finding scores per audience; leak rate and stale rate as gates of their own; latency timed on PGlite to show its shape, with no gate, because PGlite's times are not production numbers; step 8.5 measures it on the full server |
| 7.3 | Tuning by the numbers | Labs 5.4 (the retrieval bake-off) | Candidate pool, fusion constant and rerank depth chosen by a rule written first, on one split, confirmed on another; `ef_search` named as the next setting, because the council's small library here has no HNSW index for it to change |
| 8.1 | The council's brief and its success criteria | Step 0.2; Module 7 | Success criteria written as numbers before the build |
| 8.2 | The service | Course 1 Module 5 (FastAPI); Module 2 | Sign-in, row-level security and pooled connections in one service; concurrency tests on the full server |
| 8.3 | Ingestion | Modules 3 and 4 | Two connectors and the freshness job running together |
| 8.4 | Search and answers | Modules 5 and 6 | Hybrid search, reranking and cited answers, end to end |
| 8.5 | The evidence pack and the handover note | Module 7 | The pack the council signs: scores per audience, leak rate 0, stale rate 0, latency on the full server; each recorded output carries its `leaked_documents` and `stale_passages` |
| M9 | Recaps (steps 1.6, 2.6, 3.6, 4.6, 5.4, 6.4, 7.4, 8.6) | The module's steps | New, no new content |

"LangChain" is [LangChain and LangGraph](https://github.com/IcodeNet/langchain-langgraph-course); its step 1.7 is [Retrieval and RAG](https://github.com/IcodeNet/langchain-langgraph-course/blob/main/course/exercises/07/README.md).

## Modules and steps

Folder IDs follow the rule in [`authoring.md`](authoring.md): Module M owns `M0`–`M9`, its recap is `M9`. Learner numbers are in the first column.

### Module 0 · Start here (written)

| Step | ID | Title | The learner builds |
|---|---|---|---|
| 0.1 | `01` | [Start here: the goal, the terms and the path](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/01/README.md) | `may_see`, `visible` and `explain`: the council's three audiences, deny by default, reasons that never quote a title |
| 0.2 | `02` | [The demo that passed and the pilot that failed](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/02/README.md) | `audit_run`, `audit` and `summary` over `pilot.json`: two leaks, two stale passages, two misses and two unsupported citations, each named by id |
| 0.3 | `09` | [Recap: what we learned](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/09/README.md) | |

### Module 1 · PostgreSQL and pgvector as the store (written)

| Step | ID | Title | The learner builds | Libraries |
|---|---|---|---|---|
| 1.1 | `10` | [A database on your laptop](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/10/README.md) | A connection from settings, and a check of the server version and of pgvector, the same against PGlite and a full server | psycopg 3, pydantic-settings; PGlite (npm) |
| 1.2 | `12` | [A schema for passages you can cite](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/12/README.md) | Numbered migrations applied once; constraints that refuse a passage with no anchor or version | psycopg |
| 1.3 | `14` | [Loading in transactions](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/14/README.md) | A loader that writes a document version whole or not at all, and upserts | psycopg |
| 1.4 | `16` | [Vectors in pgvector](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/16/README.md) | A `vector(384)` column sized for `all-minilm:22m`, the model's name beside each vector, and nearest-passage queries | pgvector (Python), numpy |
| 1.5 | `18` | [Exact or approximate](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/18/README.md) | An HNSW index, and a measure of its recall against an exact scan as `ef_search` changes | pgvector |
| 1.6 | `19` | [Recap](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/19/README.md) | | |

### Module 2 · Who may see what (written)

| Step | ID | Title | The learner builds | Libraries |
|---|---|---|---|---|
| 2.1 | `20` | [The access model as tables](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/20/README.md) | Groups, memberships and audiences, and a SQL function that says who may see a document | psycopg |
| 2.2 | `22` | [The filter inside the query](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/22/README.md) | A vector search whose permission filter is in the same query, and a test that filtering afterwards loses results and leaks counts | pgvector |
| 2.3 | `24` | [Row-level security, the second lock](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/24/README.md) | A search role and policies, and tests that a query with no filter still returns nothing a resident may not see | psycopg |
| 2.4 | `26` | [One request, one identity, one pooled connection](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/26/README.md) | `SET LOCAL` of the person's groups per transaction from a pool, groups from a verified token, and a test that the next request does not inherit them | psycopg_pool, PyJWT |
| 2.5 | `28` | [Leaks around the passage](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/28/README.md) | Results, counts, titles and cache keys that reveal nothing outside the person's audience | |
| 2.6 | `29` | [Recap](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/29/README.md) | | |

### Module 3 · Connectors to the customer's document stores (written)

| Step | ID | Title | The learner builds | Libraries |
|---|---|---|---|---|
| 3.1 | `30` | [A connector contract](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/30/README.md) | A `Protocol` and contract tests, held by a connector over a folder of files | |
| 3.2 | `32` | [SharePoint through Microsoft Graph](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/32/README.md) | A delta-query connector played by recorded Graph responses: pages, the delta link, deleted items, 429 with Retry-After, permissions to groups | httpx |
| 3.3 | `34` | [The committee system's export](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/34/README.md) | A connector for meetings and agenda items, with exempt items restricted until the exemption ends | |
| 3.4 | `36` | [From PDF and Word to cited paragraphs](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/36/README.md) | Paragraphs with anchors from invented PDF and Word papers | pypdf, python-docx |
| 3.5 | `38` | [What arrives is untrusted](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/38/README.md) | Checks at ingestion that refuse, flag or mark what a connector brings | |
| 3.6 | `39` | [Recap](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/39/README.md) | | |

### Module 4 · Keeping the index fresh (written)

| Step | ID | Title | The learner builds |
|---|---|---|---|
| 4.1 | `40` | [What changed](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/40/README.md) | Hashes per paragraph; only changed paragraphs re-embedded |
| 4.2 | `42` | [Deletes and permission changes first](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/42/README.md) | Tombstones; narrowings before content, widenings with it; the page and its cursor in one transaction; content owed until it succeeds; a full sync that withdraws what it does not list |
| 4.3 | `44` | [A queue in PostgreSQL](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/44/README.md) | Workers that claim jobs with `SKIP LOCKED`, retry, and set aside what keeps failing |
| 4.4 | `46` | [A new embedding model without downtime](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/46/README.md) | A second model's vectors beside the first, a backfill, a switch and a switch back |
| 4.5 | `48` | [Freshness you can show](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/48/README.md) | The lag per source, and an alert when it passes the agreed limit |
| 4.6 | `49` | [Recap](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/49/README.md) | |

### Module 5 · Hybrid search and reranking (written)

| Step | ID | Title | The learner builds | Libraries |
|---|---|---|---|---|
| 5.1 | `50` | [Full-text search in PostgreSQL](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/50/README.md) | A `tsvector` column and queries that find `POL-WST-002` by its number | |
| 5.2 | `52` | [Hybrid search in one query](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/52/README.md) | Both searches, one permission filter in both branches, fused by reciprocal rank in SQL, with the candidate pool sizes as settings | |
| 5.3 | `54` | [Reranking with a cross-encoder](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/54/README.md) | A reranker over the best fused candidates, after the permission filter and within a rerank depth; the tests play the recorded scores of a stand-in, `acme-overlap-reranker` | none in the tests; `record_scores.py` uses sentence-transformers where it is installed |
| 5.4 | `59` | [Recap](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/59/README.md) | | |

A step that builds the same retriever through LlamaIndex is an option for the course, not part of Module 5: its packages would come in a pull request of their own, with a step that proves the permission filter in place.

### Module 6 · Answers with citations (written)

| Step | ID | Title | The learner builds |
|---|---|---|---|
| 6.1 | `60` | [Citations to the paragraph](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/60/README.md) | A structured answer (written replies played behind an interface in the shape of course 2's step 7.1) whose every quote is checked against its passage before anyone sees it |
| 6.2 | `62` | [Not found, partly found, superseded](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/62/README.md) | Answers that say what they cannot find, and give the version and date of a policy |
| 6.3 | `64` | [Links a resident can follow](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/64/README.md) | Links to the exact paragraph, per audience |
| 6.4 | `69` | [Recap](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/69/README.md) | |

### Module 7 · Measuring retrieval for the customer (written)

| Step | ID | Title | The learner builds |
|---|---|---|---|
| 7.1 | `70` | [A golden set per audience](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/70/README.md) | About 40 questions, judged per audience, with checks that a resident's expected answer is public |
| 7.2 | `72` | [The numbers that decide](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/72/README.md) | A report with finding scores per audience, the leak rate, the stale rate and latency (latency timed on PGlite to show its shape and not gated, because PGlite runs as 32-bit WebAssembly and its timings are not production numbers; the capstone's step 8.5 measures it on the full server) |
| 7.3 | `74` | [Tuning by the numbers](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/74/README.md) | A rule written first, applied on a tuning split, confirmed on a held-out split |
| 7.4 | `79` | [Recap](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/79/README.md) | |

### Module 8 · Capstone (advanced): policy and committee paper search (written)

The same project, as a standalone repository a council can run, is [icode-council-policy-search](https://github.com/IcodeNet/icode-council-policy-search).

| Step | ID | Title | The learner builds | Libraries |
|---|---|---|---|---|
| 8.1 | `80` | [The council's brief and its success criteria](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/80/README.md) | Checks that every criterion can be signed against (gates at most 0, scores above 0 and at most 1, every audience's four numbers and the service's two times), verdicts of met, missed or not measured, and the sign-off line | |
| 8.2 | `82` | [The service: sign-in, row-level security, pooled connections](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/82/README.md) | One FastAPI route; the Authorization header read strictly; a pooled connection and `as_person` for every request; a test of two requests at once on the full server | FastAPI, httpx2 (its test client) |
| 8.3 | `84` | [Ingestion: two connectors and the freshness job](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/84/README.md) | Each page in two parts (deletes and narrowings at once; content with its cursor in one transaction); a full sync that withdraws what it does not list; freshness alerts | |
| 8.4 | `86` | [Search and answers: hybrid search, reranking, cited answers](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/86/README.md) | Search as the person, no model call without paragraphs, every sentence, citation and quote checked, a withheld answer that names nothing private | |
| 8.5 | `88` | [The evidence pack and the handover note](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/88/README.md) | `cases.jsonl`, each recorded output with its `leaked_documents` and `stale_passages`, so the pack needs no separate catalogue snapshot; the numbers from the cases alone; the handover note | |
| 8.6 | `89` | [Recap](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/89/README.md) | | |

## Local and free

- **Database:** PGlite, PostgreSQL compiled to WebAssembly, run inside Node.js, which the workshop needs already. Its npm packages are added to `course/package.json` in Module 1, so `npm run setup` installs them, and each test starts its own database. Python connects with psycopg through PGlite's socket server, which speaks PostgreSQL's network protocol.
- **A full PostgreSQL server is optional:** the [`pgvector/pgvector`](https://github.com/pgvector/pgvector) image in [Docker](https://docs.docker.com/get-started/get-docker/). A codespace starts it beside the workshop at no extra cost (`.devcontainer/docker-compose.yml`). PGlite serves every connection from one session, one at a time, so the tests of concurrent sessions (steps 2.4, 4.1, 4.2, 4.3 and 8.2) run on the full server and are skipped, with the reason, on PGlite. Module 1 adds one command, `npm run database`, which checks Docker, starts a local container on this computer only, prints how to install Docker when it is missing, installs nothing itself and never deletes anything. Home page, Module 0 and step 1.1 name it then, as `AGENTS.md` asks.
- **Embeddings:** recorded vectors in every test. Live vectors are optional, free with Ollama (`npm run local-model`, `all-minilm:22m`, 46 MB).
- **Language model:** recorded replies in every test, as in course 2. Live answers are optional: Ollama, or a paid key in a step marked paid-optional.
- **Reranker:** recorded scores in every test, from a clearly labelled stand-in. A real cross-encoder is optional and not installed by `npm run setup`: step 5.3 points to PyTorch's own selector for the CPU-only build, then `sentence-transformers`, and `record_scores.py` records its scores into a file of their own.
- **Connectors:** recorded responses of Microsoft Graph and of an invented committee system; no tenant, no account.

## Facts checked for this plan, and how

- PGlite 0.6.4 with `@electric-sql/pglite-pgvector` runs `CREATE EXTENSION vector`, a `vector(3)` column, an HNSW index with `vector_cosine_ops`, the `<=>` operator, `CREATE ROLE`, `GRANT`, `ENABLE ROW LEVEL SECURITY`, a policy for one role, `SET ROLE` (the policy applied: a resident's role saw only the public row) and `ts_rank` with `websearch_to_tsquery('english', ...)`. Run on 27 December 2026 in this sandbox, Node.js 22.23; it reports PostgreSQL 19.0.
- `@electric-sql/pglite-socket` 0.3.5's `pglite-server` serves PGlite on a local port; psycopg 3.3 with `pgvector` 0.5.1 for Python connected, created the extension, stored and searched a vector. Same day, same sandbox. Every connection shares one session, served one at a time (see Decisions).
- The RAG course's written lessons are 0.1, 1.1 (BM25), 1.2 (embeddings) and 1.3 (chunking); hybrid search, grounded answers, access rights, metrics, changing documents and an Azure step are still to build there. Read from its README and `course/course.json` on 27 December 2026.
- The Labs lessons named above exist with those titles (read from its `course/course.json` and lesson files, 27 December 2026).

## Facts checked for Module 3, and how

Read on 27 December 2026 from the official pages, through the Microsoft Learn documentation server for Microsoft's pages:

- Microsoft Learn, [driveItem: delta](https://learn.microsoft.com/en-us/graph/api/driveitem-delta?view=graph-rest-1.0): `GET /drives/{drive-id}/root/delta`; pages carry `@odata.nextLink` until the last, which carries `@odata.deltaLink`; apply changes after all pages; deleted items carry the `deleted` facet and, in OneDrive for Business and SharePoint, no `name`; the same item may appear more than once, and the last occurrence counts; track items by id; an expired token gives `410 Gone` with a `Location` header that starts a fresh enumeration; `Prefer: deltashowremovedasdeleted, deltatraversepermissiongaps, deltashowsharingchanges` marks items that appear because of permission changes, and needs `Sites.FullControl.All`.
- Microsoft Learn, [list permissions](https://learn.microsoft.com/en-us/graph/api/driveitem-list-permissions?view=graph-rest-1.0) (effective permissions, `grantedToV2`, `inheritedFrom`, `link`), [sharePointIdentitySet](https://learn.microsoft.com/en-us/graph/api/resources/sharepointidentityset?view=graph-rest-1.0) (`group`, `user`, `siteGroup`, `siteUser`) and [sharingLink](https://learn.microsoft.com/en-us/graph/api/resources/sharinglink?view=graph-rest-1.0) (scopes `anonymous`, `organization`, `existingAccess`, `users`).
- Microsoft Learn, [throttling](https://learn.microsoft.com/en-us/graph/throttling): `429 Too Many Requests` with `Retry-After` in seconds; wait that long and retry; exponential back-off when the header is missing. Download content answers `302 Found` with a short-lived URL.
- [Schedule 12A to the Local Government Act 1972](https://www.legislation.gov.uk/ukpga/1972/70/schedule/12A), on legislation.gov.uk: Part 1's seven paragraphs (1, information relating to any individual; 3, financial or business affairs; 6, a proposed notice or order), and Part 2's "if and so long as" public interest test.
- [pypdf's text extraction guide](https://pypdf.readthedocs.io/en/stable/user/extract-text.html): layout mode, no single correct output for headers and footers, no OCR. Run with pypdf 7.4.2 on the course's own PDFs: layout mode keeps blank lines between paragraphs, the default mode does not.
- [python-docx's document objects](https://python-docx.readthedocs.io/en/latest/api/document.html): `Document` takes a path or a file-like object, `paragraphs` leaves out tables. Run with python-docx 1.2.0: `iter_inner_content()` gives paragraphs and tables in body order, and a section header's text is not in the body.
- HMRC's [NIM39110](https://www.gov.uk/hmrc-internal-manuals/national-insurance-manual/nim39110): two letters, six digits and a final A to D; `QQ 12 34 56 A` is the manual's example and not a real number. Ofcom's page "Numbers for drama" (on ofcom.org.uk, which answers automated link checks with HTTP 403, so it is not linked): 01632 960000 to 960999 and 07700 900000 to 900999.
- Microsoft Learn, [best practices for discovering files and detecting changes at scale](https://learn.microsoft.com/en-us/onedrive/developer/rest-api/concepts/scan-guidance): SharePoint throttles with 429 or 503, and apps must wait the Retry-After time before calling back; the delta response includes only items with direct changes to their content or metadata, and their parent hierarchy.
- Unicode's Default_Ignorable_Code_Point ranges in step 3.5's `IGNORABLE` were generated on 28 December 2026 with the `regex` package's `\p{Default_Ignorable_Code_Point}` (regex 2026.12.31), in a scratch environment: 4,174 code points in 17 ranges. unicode.org could not be reached from the sandbox.
- Not verified: the exact JSON body of Graph's `410 Gone` (the code reads only the status and the `Location` header); whether a permission change on a folder brings every file under it into the feed (so step 3.2 recommends a nightly full sync compared with the index); and whether the list-permissions endpoint pages its results (the connector follows `@odata.nextLink` if it does).

## Facts checked for Module 4, and how

- `FOR UPDATE SKIP LOCKED` in one `UPDATE ... WHERE id = (SELECT ... LIMIT 1)` on one connection, a partial unique index and `ON CONFLICT ... WHERE ... DO NOTHING` run on PGlite 0.6.4 (PostgreSQL 19.0). Run on 28 December 2026 in this sandbox.
- Step 4.3's two-worker test passed on PostgreSQL 16 with pgvector 0.8.1 (a local server started from the system's packages, not Docker): the second worker skipped the row the first held in an open transaction, and got the other job.
- [pgvector's README](https://github.com/pgvector/pgvector), Filtering: with approximate indexes, filtering is applied after the index is scanned; for a filter on a few values, a partial index (`CREATE INDEX ... USING hnsw (...) WHERE (...)`).
- Every test of Module 4 that needs separate sessions passed on PostgreSQL 16 with pgvector 0.8.1 (28 December 2026), and each skips on PGlite with the reason:
  - step 4.1, `test_a_second_writer_waits_for_the_first`: a second writer of one document waits at the row lock, never plans early, and then stores the next version with every hash and vector matching its words;
  - step 4.2, `test_a_withdrawal_waiting_for_a_publication_withdraws_what_was_published`, `test_a_delete_is_not_held_up_by_a_slow_model` and `test_two_stores_publishing_one_new_id_at_once_do_not_both_succeed`: the plan is made under the source's lock, the model is never called under it, and the second of two stores publishing one new id is refused;
  - step 4.3, `test_two_workers_never_claim_the_same_job`, `test_a_twin_queued_while_fail_runs_supersedes_it`, `test_a_twin_queued_while_release_stale_runs_supersedes_the_stale_job` and `test_a_second_reaper_never_revokes_a_fresh_claim`;
  - step 4.4, `test_a_switch_waits_while_its_model_is_retired`: with SHARE ROW EXCLUSIVE a switch waits for a retirement of its model; with SHARE, which does not conflict with itself, the same test fails, and the switch would leave the active model with no vectors.
- PostgreSQL's `percentile_cont` interpolates: for 3, 4, 5, 6 and 41 minutes the 0.95 quantile is 34 minutes, as step 4.5's test checks on PGlite.

## Facts checked for Module 8, and how

- FastAPI 0.170.1 with Starlette 1.11.2: `Query(min_length=..., max_length=...)` and `Query(ge=..., le=...)` answer 422 for a value out of range, and `HTTPException(401, headers=...)` sends its headers. Starlette's test client warns that running it on httpx is deprecated and asks for httpx2, so the course pins httpx2 2.18.4, and the warning is gone. Run on 29 December 2026 in this sandbox, Python 3.13.
- [RFC 6750](https://www.rfc-editor.org/rfc/rfc6750), section 3: a refused bearer request answers with the `WWW-Authenticate` header. HTTP's authentication schemes are matched without regard to case.
- `to_tsvector('simple', 'POL-PKG-010')` on PGlite 0.6.4 gives `pol-pkg`, `pol`, `pkg` and `010`, and `websearch_to_tsquery('english', 'POL-PKG-010')` matches them, so a resident who types the reference finds the policy (step 8.4).
- Every test of Module 8 that needs separate sessions or real timings passed on PostgreSQL 16 with pgvector 0.8.1, a local server started from the system's packages (29 December 2026), and each skips on PGlite with the reason: step 8.2's `test_two_requests_at_the_same_time_each_see_their_own`, and step 8.5's `test_on_the_full_server_latency_is_measured`. Step 8.5's `python main.py` on that server measured every criterion and wrote "Ready to sign".
- CodeRabbit's review of the portfolio port ([icode-council-policy-search#1](https://github.com/IcodeNet/icode-council-policy-search/pull/1), 29 December 2026) found edge cases that Module 8 handles, each with a test and a planted bug. Module 8 applies a change of access that both adds and takes away people as the access both sides share, before the content (step 8.3); runs a full sync whenever no cursor is stored, and marks a store whose full sync is under way so that one stopped part way starts again and still withdraws (step 8.3); refuses a token whose dates are text (step 8.2) and a sentence with no text (step 8.4); checks the criteria before a sign-off (steps 8.1 and 8.5); and keeps every number unrounded until the note, freshness included, with freshness carried in each recorded case (step 8.5). The independent review of the same day added two: step 8.3's freshness alert counts minutes exactly, as step 8.5's sign-off does, and step 8.2 refuses an empty Authorization header.
- Each Module 8 step's tests take about 5 seconds on PGlite in this sandbox (2 CPUs, shared), within the workshop's default limit of 15 seconds, so no step sets `testTimeoutSeconds`.

## Decisions

- **PGlite is the default database, with its limits taught.** PGlite's socket server serves one session, one connection at a time: the review measured the same backend process for two psycopg connections, a `SET` visible across them, three one-second queries taking 3.03 seconds, and `SKIP LOCKED` under an open transaction dropping the connection. So steps 2.4 (pooled connections), 4.1 and 4.2 (two writers of one document, two calls for one store), 4.3 (the queue) and 8.2 (the service) run their concurrency tests on the full server, and skip them with the reason on PGlite. Step 1.1 says plainly what PGlite is not: one session; no pooling, no locks across sessions, no real performance numbers, no operations work.
- **Filtered HNSW queries are taught on PGlite.** PGlite's pgvector is 1.0.0 and supports `hnsw.iterative_scan`. With `ef_search` 10 and a filter that keeps 10% of 2,000 rows, a filtered top 10 returned about 1 of 10 rows with iterative scans off and 10 with `relaxed_order` (measured in the review, and in step 1.5: 0.8 of 10 on average over 20 probes). Steps 1.5 and 2.2 teach the problem and its fix on PGlite.
- **Latency is measured on the full server, in the capstone.** PGlite runs as 32-bit WebAssembly, so its timings are not production numbers. Step 7.2 times each search on PGlite to show the shape of the report and sets no gate on it. The capstone's evidence pack, step 8.5, measures latency on the full server when it is present, and says so when it is not.
- **The reranker in the tests is a stand-in, clearly labelled.** Step 5.3's `acme-overlap-reranker` scores word and word-pair overlap, as `acme-thesaurus-384` stands in for an embedding model, and the tests play its scores from `scores.json`; a test checks that every recorded score is the stand-in's own. No score is invented and called real. `record_scores.py --model cross-encoder/ms-marco-MiniLM-L6-v2 --out scores-minilm.json` records a real cross-encoder's scores into a file of their own, on a computer that has sentence-transformers and PyTorch; the course does not install them.
- **LlamaIndex is not in Module 5.** It may be offered as an option later, with its dependency in a pull request of its own.
- **Module 6 names no provider.** Course 2's adapters are written for its hotel desk and need the anthropic, openai and httpx2 packages, which this course does not install. Module 6's given `answers.py` holds `ReplyModel`, an interface in the shape of course 2's step 7.1, with a header naming that step and the commit it was read at, and `RecordedModel`, which plays replies written for the course in `replies.json`. The checks of an answer do not change with the model; connecting a real one is course 2's subject.
- **The capstone's outputs record their own evidence.** Each recorded output in step 8.5 records `leaked_documents` and `stale_passages`, so `cases.jsonl` is checked without a separate `catalogue.json` snapshot.
- **The capstone joins what the modules built, and names what it leaves out.** Its connectors are played at step 3.1's contract (`feeds.json`), not through step 3.2's Graph code again; pages are applied as they come, without step 4.3's queue; a withdrawn document is deleted, not kept as a tombstone; the index holds current versions only; and the service has no rate limit, audit log or health check. Each lesson names these limits. The capstone has no MCP tool: [course 3](https://github.com/IcodeNet/icode-course-fde-agents) teaches MCP servers.
- **The capstone's full-text column holds the document id.** Step 7.2 found that a bare reference number is found only when a paragraph quotes it. The capstone's `library.py` indexes `to_tsvector('simple', document_id) || to_tsvector('english', body)`.
- **FDE 4 does not wait for the RAG course.** Its lessons still to build are named as "to build", with a link to the course; the newsletter's edition 7 (Saturday 23 January 2027) needs Module 2 live and reviewed by Thursday 21 January.

## To check before the module that needs it

Each item gates its module: the module's pull request records the check and its result.

- **Module 1:** a live Windows check that `useCourseVenv` puts `course/.venv` first for a child process when the environment spells the search path `Path`. Unit tests cover `Path`, `PATH` and empty environments; the check is recorded on the first Windows learner run.
- **Module 3 (checked 27 December 2026):** Microsoft Graph's delta query for drive items and its permissions endpoint, checked on Microsoft Learn: field names, paging, the delta link, deleted items, throttling headers. Recorded responses are built to those pages. The result is under "Facts checked for Module 3".
- **Module 5 (checked 28 December 2026):** `cross-encoder/ms-marco-MiniLM-L6-v2` on Hugging Face: Apache-2.0, trained on MS MARCO passage ranking, 90.9 MB of weights, 1,800 documents a second on a V100 GPU by its model card; Sentence Transformers' documentation on cross-encoders against bi-encoders; pgvector's README on hybrid search. Real scores from the model have not been recorded in this repository: `record_scores.py` does that on a computer that has the model.
- **A LlamaIndex step, if it is added:** how LlamaIndex's PostgreSQL vector store applies metadata filters (in the query or after it).

## Departures from fde-track.md

- The track's table names "PostgreSQL and pgvector" and this plan keeps them. It adds PGlite as the default way to run them, so that no learner and no CI run needs a server; a full server is optional.
- The capstone is the track's Councils 3, unchanged. The synthetic customer is Acme Vale District Council (acme-council).
- Regression gates in CI are course 5's, so Module 7 stops at a signed-off report and links course 5.
