A search over a customer's documents works in a demo, and inside a real organisation it shows people what they may not see, answers from old versions, misses a policy asked for by its number, and cites words its passage does not contain. This course teaches the retrieval engineering that a customer's staff and the public can trust, in Python, for a synthetic council, with every test offline and at no cost.

**The goal.** Answer from a customer's documents with citations to the exact paragraph, return only what each person may see, store and search in PostgreSQL with pgvector, bring documents and permissions in through connectors, keep the index fresh, find more with hybrid search and reranking, and prove it all with numbers.

**The main terms.**

| Term | The question it answers |
|---|---|
| Passage, anchor and citation | Which paragraph did the answer come from, and does it say that? |
| Permission-aware retrieval | Does each person get only what they may see? |
| Row-level security | What stops a query that forgets its filter? |
| pgvector and HNSW | How do we store vectors in PostgreSQL and find the closest fast? |
| Connector | How do documents and their permissions get here from the customer's systems? |
| Freshness | Does the index still match the documents at their source? |
| Hybrid search and reranking | How do we find a reference number and a paraphrase, and put the best first? |
| Golden set and leak rate | How well does it find, and did it ever show someone what they may not see? |

**Where this course fits.** It is course 4 of the forward deployed AI engineer track.

- Courses 1 and 2, [Production Python for AI engineers](https://github.com/IcodeNet/icode-course-fde-python) and [Calling frontier models in production](https://github.com/IcodeNet/icode-course-fde-models): the engineering and the model calls this course uses.
- [LangChain and LangGraph](https://github.com/IcodeNet/langchain-langgraph-course), then [course 3, MCP servers and agent skills for customer systems](https://github.com/IcodeNet/icode-course-fde-agents): agents on the same path. Step 1.7 of LangChain and LangGraph, [Retrieval and RAG](https://github.com/IcodeNet/langchain-langgraph-course/blob/main/course/exercises/07/README.md), is a first look at retrieval through a framework.
- [RAG and semantic search, on a laptop](https://github.com/IcodeNet/icode-course-rag-search): BM25, embeddings and chunking, which this course assumes and does not teach again.
- **This course, course 4:** retrieval inside an organisation, under its rules. Its capstone is acme-council's policy and committee paper search ([icode-council-policy-search](https://github.com/IcodeNet/icode-council-policy-search)).
- [Course 5, Eval gates and production monitoring](https://github.com/IcodeNet/icode-course-fde-evals): gates built from this course's golden set and leak test.

**What is ready:** Module 0, the opening, the council's first rule in code, and the audit of a pilot that failed; and Module 1, the council's documents in PostgreSQL with pgvector: a schema for citations, loads that are whole or nothing, vectors, and an index whose losses are measured; and Module 2, who may see what: the council's rule in every query, row-level security behind it, identity from a checked sign-in token, and no leaks around the results; and Module 3, connectors: one contract, SharePoint through Microsoft Graph, the committee system's export, PDF and Word to cited paragraphs, and checks on everything that arrives; and Module 4, keeping the index fresh: only changed paragraphs re-embedded, deletes and permission changes first, a queue in PostgreSQL, a new embedding model without downtime, and freshness the council can see; and Module 5, hybrid search and reranking: full-text search in PostgreSQL, both searches fused in one query with the permission filter in each, and a reranker after the filter; and Module 6, answers with citations: every quote checked against its paragraph, honest answers when the documents fall short, and links per audience; and Module 7, measuring retrieval for the customer: a golden set per audience, the numbers the council signs off with leaks as a gate of zero, and settings tuned by a rule written first; and Module 8, the capstone: acme-council's policy and committee paper search end to end, from success criteria written as numbers, through the service, ingestion and cited answers, to the evidence pack the council signs. The same project, as a standalone repository a council can run, is [icode-council-policy-search](https://github.com/IcodeNet/icode-council-policy-search).

**Before you start:** you need the RAG course, or the same ideas, and Python 3.12 or later from [python.org](https://www.python.org/downloads/) (`python3 --version` checks it). `npm run setup` installs the course's packages into its own environment, and `npm run doctor` checks them. The modules with a database run PostgreSQL inside Node.js, installed by `npm run setup`: no server, no Docker, no account. Step 0.1, **Start here**, explains everything in full.

**Optional, free: a full PostgreSQL server.** The tests run on PGlite. The few that need separate sessions at once use a full server, and skip, with the reason, without one. [Docker](https://docs.docker.com/get-started/get-docker/) runs it: `npm run database` checks Docker and starts PostgreSQL with pgvector on this computer only, or says how to install Docker. A codespace has one already.

**Optional, free: a real embedding model on your computer.** [Ollama](https://ollama.com/download) runs open models locally. No test needs it; Module 1 is the first to use it. `npm run local-model` checks it, starts it, and downloads the course's embedding model, `all-minilm:22m` (46 MB); if Ollama is missing, it says how to install it.

**Not sure what is set up?** Run `npm run help` in the `course` folder. It shows what is done, explains each step and gives the next command. It changes nothing.

**New to Icode Workshop?** Watch the [short video](https://cdn.jsdelivr.net/gh/IcodeNet/Icode-workshop@bd0797be1fec09676fd2e42664b6fc4026d1062d/docs/video/workshop-how-it-works-90s.mp4) (1 minute 24 seconds).
