# Retrieval in the enterprise

A search over a customer's documents takes an afternoon to demonstrate. Inside a real organisation the same search shows people papers they may not see, answers from versions that have changed and documents that are gone, misses a policy asked for by its reference number, and cites words its passage does not contain. This course teaches the retrieval engineering around the search, so that a customer's staff and the public can trust it.

**The goal:** answer from a customer's documents with citations to the exact paragraph; return only what each person may see, with a filter in every query and [PostgreSQL row-level security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) behind it; store and search passages in PostgreSQL with [pgvector](https://github.com/pgvector/pgvector); bring documents and their permissions in through connectors; keep the index fresh as documents change and disappear; find more with hybrid search and reranking; and show with numbers, per audience, how well it finds and that it leaks nothing.

**Who it is for:** people who know what [RAG and semantic search, on a laptop](https://github.com/IcodeNet/icode-course-rag-search) teaches (BM25, embeddings, chunking), and who write Python the way [Production Python for AI engineers](https://github.com/IcodeNet/icode-course-fde-python) and [Calling frontier models in production](https://github.com/IcodeNet/icode-course-fde-models), courses 1 and 2 of the track, teach it. This course links back to them rather than teaching them again.

**What you build:** step by step, the first version of a policy and committee paper search for Acme Vale District Council, part of acme-council, an invented council. Residents, officers and councillors sign in and ask questions; each gets answers only from the documents they may see, with a quote and a link to the exact paragraph, or a plain "I cannot find this". The capstone adds the evidence the council signs off: finding scores per audience, a leak rate of zero and a stale rate of zero. It is the first version of [Councils 3, icode-council-policy-search](https://github.com/IcodeNet/icode-council-policy-search) in iCode's councils portfolio.

**Why:** residents and staff cannot find the policy that applies to them, and a search that shows a confidential paper to the public is a data breach. At the end you can show an employer or a customer a search whose every quote is checked and whose leak rate is measured.

**Free and offline.** There is no account, no API key and no charge. In every test the embedding model and the language model are played by recorded vectors and replies, so the tests run offline, give the same answer every time and cost nothing; CI never calls a provider. The database modules run PostgreSQL inside Node.js, installed by `npm run setup`, so no server is needed. Trying a real embedding model is optional and free with [Ollama](https://ollama.com/). Every council, person, document and figure is made up. `npm run setup` installs the packages the lessons use into the course's own Python environment, at the versions pinned in [`pyproject.toml`](pyproject.toml) and [`requirements.lock`](requirements.lock).

Every lesson connects a concept, the theory with links to official sources, check questions with explained answers, and a coding task with tests, in [Icode Workshop](https://github.com/IcodeNet/Icode-workshop), the course engine. The plan of the whole course, with the lesson each step builds on, is [`docs/course-plan.md`](docs/course-plan.md).

## The lessons

| # | Lesson | The idea | You build | Status |
|---|---|---|---|---|
| 0.1 | Start here | The goal, the main terms and the path, and why the course needs no key and no server | The council's access rule in code: three audiences, deny by default, a reason that never quotes a title | Written |
| 0.2 | The demo that passed and the pilot that failed | A demo's 100% hides leaks, stale passages, misses and citations their passages do not back | An audit of a pilot's eight questions that names each finding by id and counts it against the module that fixes it | Written |
| 0.3 | Recap | What Module 0 solved | | Written |
| 1.1 | A database on your laptop | PGlite, PostgreSQL with pgvector run inside Node.js, and what its tests cannot show; a full server in Docker when you want one | A readiness report, a connection string for logs with no password, and the reason a test of separate sessions skips | Written |
| 1.2 | A schema for passages you can cite | Documents, versions and paragraphs with stable anchors; constraints; numbered migrations that run once | The passages table, and migrations applied in order, each in its own transaction, never edited | Written |
| 1.3 | Loading in transactions | Whole or nothing; a retry that changes nothing; a published version never changes; a current version that only moves forward | A loader and a batch that goes on past a failure without quoting the document | Written |
| 1.4 | Vectors in pgvector | A `vector(384)` column beside each paragraph, the model's name in the key, cosine distance over current versions | Stored, checked vectors, the nearest paragraphs, and the list still to embed; a real model optional through Ollama | Written |
| 1.5 | Exact or approximate | HNSW, `ef_search` and recall against an exact scan; filtered searches that come back short, and iterative index scans | An index, settings for one transaction only, and recall measured with and without a filter | Written |
| 1.6 | Recap | What Module 1 solved | | Written |
| 2.1 | The access model as tables | Groups and memberships as tables; step 0.1's rule as a SQL function that never answers NULL | What each person may see, from the database, and a report of groups that do not exist | Written |
| 2.2 | The filter inside the query | The permission filter in the same query as the vector search: forbidden rows never leave it; iterative scans keep the page full; counts that obey the filter | A filtered search and the leak test a customer asks for | Written |
| 2.3 | Row-level security, the second lock | A search role that can only read, policies on every table for the person's groups in one transaction | A lock that holds when a query forgets its filter, and a check that every table is locked | Written |
| 2.4 | One request, one identity, one pooled connection | Groups only from a checked sign-in token, set for each request, and connections handed back clean | A request handler that never passes one person's access to the next | Written |
| 2.5 | Leaks around the passage | Titles, "nothing found", cache keys and logs | Suggestions, notices, cache keys and log records that reveal nothing withheld | Written |
| 2.6 | Recap | What Module 2 solved | | Written |
| 3.1 | A connector contract | One interface for every store: changes since an opaque cursor, who may see each document, deletes, content; contract tests | A connector over a folder of files, and six checks every connector must pass | Written |
| 3.2 | SharePoint through Microsoft Graph | Delta queries, paging, the delta link kept after the last page, 429 and Retry-After, 410 and a resync, permissions in Graph's terms | A connector played by recorded Graph responses, with permissions mapped only through the council's group map | Written |
| 3.3 | The committee system's export | Meetings, agenda items and papers; exempt information under Schedule 12A, and the day an exemption ends | Papers restricted until the day after their exemption, a public agenda that never names what is exempt, and the endings coming up | Written |
| 3.4 | From PDF and Word to cited paragraphs | Text from PDF and Word without running headers, page numbers or broken words; tables kept; scans refused | Paragraphs under their headings, with anchors that stay the same while the words do | Written |
| 3.5 | What arrives is untrusted | Size, type and zip bombs; personal data; words written for a model | Checks that refuse, flag for a person, or accept with paragraphs cleaned and marked | Written |
| 3.6 | Recap | What Module 3 solved | | Written |
| 4.1 | What changed | A hash of every paragraph; vectors reused where the words are the same; one call to the model, inside the transaction | A loader that sends only new and changed paragraphs to the model | Written |
| 4.2 | Deletes and permission changes first | Withdrawn papers and narrowed audiences before any content; tombstones; failures that hold nothing back | A batch that applies the urgent changes first, each in one statement | Written |
| 4.3 | A queue in PostgreSQL | `FOR UPDATE SKIP LOCKED`, priorities, back-off, leases and dead jobs; two workers tested on a full server | A jobs table that several workers share safely | Written |
| 4.4 | A new embedding model without downtime | A second model beside the first, a backfill that can stop and carry on, a switch at full coverage, a switch back | A model change with no moment when search is down | Written |
| 4.5 | Freshness you can show | Lag from the start of the last good sync; the 95th percentile of how long urgent changes take | A freshness report and alerts in plain words | Written |
| 4.6 | Recap | What Module 4 solved | | Written |
| 5.1 | Full-text search in PostgreSQL | A generated `tsvector` column with a GIN index; `websearch_to_tsquery`; reference numbers; how `ts_rank` differs from BM25 | A search that finds `POL-WST-002` by its number, with the permission filter in the same query | Written |
| 5.2 | Hybrid search in one query | The vector search and the full-text search in one SQL query, the permission filter in both, fused by reciprocal rank | A search that finds a reference number by its number and "bin not emptied" by its meaning | Written |
| 5.3 | Reranking with a cross-encoder | A reranker over the best fused candidates, after the filter; rerank depth; a stand-in's recorded scores, and a script to record a real cross-encoder's | Results in a better order, with nothing the person may not see ever sent to the reranker | Written |
| 5.4 | Recap | What Module 5 solved | | Written |
| 6.1 | Citations to the paragraph | Every sentence cites a paragraph the person may see and quotes it; every quote checked in code; anything that fails held back whole | Answers that are shown only when every quote is the paragraph's own words | Written |
| 6.2 | Not found, partly found, superseded | "Not found" said plainly; partial answers that name what is missing; the version and date of every source; replaced versions never quoted | Honest answers, with their sources' versions and dates | Written |
| 6.3 | Links a resident can follow | Public links to the exact paragraph; staff links with the version; no link for what a person may not see; ids, never titles, in addresses | Links per audience | Written |
| 6.4 | Recap | What Module 6 solved | | Written |
| 7.1 | A golden set per audience | Questions per audience, judged for the paragraphs that answer them; checks that a resident's expected answer is public; one split fixed by hash | The council's golden set of 40 cases, checked and split | Written |
| 7.2 | The numbers that decide | Recall@5 and MRR per audience; the leak rate and stale rate as gates of zero; latency measured, not gated on PGlite | A report and the gates the council signs off | Written |
| 7.3 | Tuning by the numbers | A rule written first; the tuning half chooses, the held-out half confirms or says no | Settings kept only when questions held back confirm them | Written |
| 7.4 | Recap | What Module 7 solved | | Written |
| 8.1 | The council's brief and its success criteria | Success criteria as numbers before the build: scores per audience, leaks and stale results as gates of zero, latency and freshness; not measured is never met | Checked criteria, verdicts and the one line that says whether the council can sign | Written |
| 8.2 | The service: sign-in, row-level security, pooled connections | One FastAPI route; the Authorization header read strictly; a pooled connection and `as_person` for every request, a resident's too | A service whose row-level security holds when its search forgets the filter | Written |
| 8.3 | Ingestion: two connectors and the freshness job | Two stores into one index; deletes and narrowings at once, content with its cursor; a full sync when a cursor expires | An index fed from the policy library and the committee system, and freshness alerts in a sentence | Written |
| 8.4 | Search and answers: hybrid search, reranking, cited answers | Search as the person; no model call without paragraphs; every sentence, citation and quote checked; a withheld answer that names nothing private | Answers end to end, with sources and links per audience | Written |
| 8.5 | The evidence pack and the handover note | Each case recorded with its leaks and stale paragraphs; numbers from the cases alone; leaks judged by the store; latency only on the full server | `cases.jsonl`, the council's numbers and a handover note | Written |
| 8.6 | Recap | What Module 8 solved | | Written |

The # column is the step number that the workshop shows: the module, a dot, and the step's place in the module. Module 8 is the capstone; the same project, as a standalone repository a council can run, is [icode-council-policy-search](https://github.com/IcodeNet/icode-council-policy-search).

## Where this course fits

It is course 4 of the **forward deployed AI engineer** track. A forward deployed engineer works inside a customer's organisation: they find the problem, build a working AI system, take it into production and stay until the customer's team has adopted it.

1. [Production Python for AI engineers](https://github.com/IcodeNet/icode-course-fde-python): the engineering under every AI system.
2. [Calling frontier models in production](https://github.com/IcodeNet/icode-course-fde-models): calling hosted models safely.
3. [MCP servers and agent skills for customer systems](https://github.com/IcodeNet/icode-course-fde-agents).
4. **This course:** retrieval in the customer's own documents, under its rules. Its capstone builds the first version of the policy and committee paper search, [icode-council-policy-search](https://github.com/IcodeNet/icode-council-policy-search), a project in iCode's councils portfolio.
5. [Eval gates and production monitoring](https://github.com/IcodeNet/icode-course-fde-evals), which turns this course's golden set and leak test into gates.
6. [Data pipelines for AI](https://github.com/IcodeNet/icode-course-fde-data).
7. [Ship it in the customer's environment](https://github.com/IcodeNet/icode-course-fde-ship).
8. [The field engagement capstone](https://github.com/IcodeNet/icode-course-fde-capstone).

On the track, [RAG and semantic search, on a laptop](https://github.com/IcodeNet/icode-course-rag-search) comes just before this course, and this course assumes its lessons on BM25, embeddings and chunking. [Azure AI Search for Apps and Agents](https://github.com/IcodeNet/senior-ai-engineer-labs) teaches security trimming, hybrid search, the semantic ranker and retrieval metrics on a cloud service; this course links those lessons and does the same jobs in PostgreSQL with open-source libraries.

## What you need

- **Python 3.12 or later**, from [python.org](https://www.python.org/downloads/).
- **Node.js 22.13 or later**, with npm. You write Python; Node.js runs Icode Workshop.
- **Git.**
- **Optional: [Ollama](https://ollama.com/download)**, to try a real embedding model for free. `npm run local-model` checks it and prepares the course's model. No test needs it.
- **Optional: [Docker](https://docs.docker.com/get-started/get-docker/)**, for a full PostgreSQL server. `npm run database` checks Docker and starts PostgreSQL 17 with pgvector on this computer only; it prints how to install Docker when it is missing and deletes nothing. The tests that need separate sessions use it when `COURSE_DATABASE_URL` is set, and skip, with the reason, without it.
- **No database server.** The modules with a database run PostgreSQL inside Node.js, installed by `npm run setup`. A full PostgreSQL server is optional, from Module 1.

## Start

```sh
git clone https://github.com/IcodeNet/icode-course-fde-retrieval.git
cd icode-course-fde-retrieval/course
npm run help     # shows the set-up step by step; it only looks, so run it whenever you are unsure
npm run setup    # installs the course engine and a private Python environment in course/.venv
npm run doctor   # checks the engine, Node.js, Python, the packages, and whether Ollama runs (optional)
npm start        # opens the workshop at http://127.0.0.1:5173
```

Run every `npm` command in the `course` folder. `npm run setup` installs the exact package versions from `requirements.lock` into a virtual environment, a private folder of Python packages, so nothing is installed system-wide. It then checks that the installed versions are the ones the lock pins (`icode/lock_check.py`); pip checks a package's hash, its fingerprint in the lock, only when it downloads it, so to reinstall everything from the lock, delete `course/.venv` and run `npm run setup` again.

**Updating a checkout you set up before?** Run `npm run setup` again after you pull: each module adds the packages it uses, and `npm run doctor` reports them missing until setup has run. `requirements.lock` holds a hash for every file, but pip checks hashes only for what it installs: a package already in `course/.venv` is kept as it is. For a fresh check of every file, delete `course/.venv` and run `npm run setup`.

Pick a lesson, edit **Your code**, then choose **Run tests**. Your work is saved in `course/.workshop/`, which git ignores. **Reset your code to the starter** brings the starter back and keeps a backup.

Each lesson has commands to run yourself, in the step's own folder:

```sh
cd course
source .venv/bin/activate                          # Windows: .venv\Scripts\activate
cd .workshop/tracks/python/playgrounds/02          # the step's folder: 02 for step 0.2
python main.py
```

The folder is the step's ID; [`docs/authoring.md`](docs/authoring.md#reserved-ids) lists every ID with its step number.

### Run it in the cloud (GitHub Codespaces)

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/IcodeNet/icode-course-fde-retrieval)

The dev container comes with Node.js 22, Python 3.12 and Git, and a full PostgreSQL server with pgvector beside the workshop ([`.devcontainer/docker-compose.yml`](.devcontainer/docker-compose.yml)): from the codespace's terminal it is at `127.0.0.1:5432`, database `council`, user `postgres`, with no password, and its port is never forwarded. The tests do not need it; the modules that test several sessions at once use it, and skip those tests, with the reason, where it is missing. It costs nothing beyond the codespace itself. When the codespace is created it runs `cd course && npm run setup`; each time a client attaches, the workshop starts and opens in a browser tab (port 5173). Keep the forwarded ports private, the default. A codespace runs under your own GitHub account and uses its monthly allowance ([how Codespaces use is measured](https://docs.github.com/en/billing/concepts/product-billing/github-codespaces)). Stop it when you take a break. Your progress in `course/.workshop/` lives in the codespace, not in git, so pushing does not save it, and deleting the codespace deletes your progress. Before you delete it, download that folder or copy the files you want to keep.

## Course commands

From `course/`:

| Command | What it does |
|---|---|
| `npm run help` | A set-up tutorial in the terminal: shows what is done, explains each step and gives the next command. It changes nothing |
| `npm run setup` | Installs the engine and the Python environment, with Pydantic, pytest, uv, ruff and mypy; each module adds the packages it uses |
| `npm run doctor` | Checks the engine, Node.js, Python, the packages and the uv, ruff and mypy commands, and says whether Ollama runs |
| `npm run database` | Optional: checks Docker and starts a full PostgreSQL server with pgvector on 127.0.0.1, and prints the `COURSE_DATABASE_URL` line to set. It installs no program and deletes nothing |
| `npm run local-model` | Optional: checks Ollama, starts it, and downloads the course's free embedding model, `all-minilm:22m` (46 MB). It installs no program itself |
| `npm start` | Starts the workshop |
| `npm run validate` | Checks the course structure and the check questions |
| `npm run typecheck` | mypy in strict mode on each solution's code, then `ruff check` and `ruff format --check` |
| `npm test` | Checks that every starter fails, every solution passes, and the learner journey works. Each step runs within its own time limit, the one a learner gets: 15 seconds, or the `testTimeoutSeconds` in its `lab.json` |
| `npm run test:tools` | Unit tests for the course's runner scripts, then the repository's own tests |
| `npm run test:browser` | The learner journey in the real workshop, in a headless browser (`npx playwright install chromium` once first) |
| `npm run certificate -- --name "Your name"` | Issues a certificate once every coding task passes |

The repository's own tests, in [`tests/`](tests/), check that the pins agree, that every step has the same tests and given files in its starter and solution, that every data file says it is invented, that no file holds anything that looks like a key or a password, and that each lesson's tests catch the bugs planted in copies of its solution.

## Continuous integration

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on every push and pull request: the link checker's unit tests and a JSON check of the manifests (`verify`), then set-up, the doctor, `typecheck`, the tooling and repository tests, `validate`, the engine acceptance and the browser acceptance (`course`). No step needs provider access, an API key, Ollama or a database server. Set-up and the browser install (`npx playwright install --with-deps chromium`) download packages, so they need the network; the tests after them do not. [`.github/workflows/links.yml`](.github/workflows/links.yml) checks external links in changed Markdown files on pull requests, and every link every night.

## Reporting a problem

In the workshop, the flag in each step header (**Report a problem with this step**) opens a new issue with the step and versions filled in. You can also open one from [Issues](https://github.com/IcodeNet/icode-course-fde-retrieval/issues/new/choose). Never include keys, tokens or personal data.

## Licence

[MIT](LICENSE), copyright iCode.net Limited.
