# Recap: what we learned

Module 5 tunes search on the index that Module 4 keeps complete and current: PostgreSQL's own full-text search beside the vectors, both searches fused in one SQL query with the permission filter in each half, and a reranker that reads the question with each of the best candidates. This recap goes back over each step: the problem, our approach, and what a team does at work.

There is no hands-on in this step. `notes.md` is yours to fill in.

## What each step solved

### 5.1 · Full-text search in PostgreSQL

- **The problem.** Vector search finds paragraphs by what they mean, and has little to go on in a reference number such as `POL-WST-002`, which officers and residents type exactly.
- **Our approach.** A `tsvector` column that PostgreSQL generates from each paragraph, with a GIN index; queries read by `websearch_to_tsquery` the way people type them; the `english` configuration for prose; the permission filter in the same query.
- **In production?** Yes, with the configuration chosen per field (`simple` for codes and names that stemming would damage), and with the knowledge that `ts_rank` uses no statistics of the whole library, unlike BM25.

### 5.2 · Hybrid search in one query

- **The problem.** Full-text search misses a question in a person's own words; vector search misses a bare number. Each fails where the other succeeds.
- **Our approach.** Both searches in one SQL query, `may_see` in each branch, fused by reciprocal rank (`1 / (60 + rank)` summed over the lists), a candidate pool for each branch, and no vector branch for a query that gives the model no words.
- **In production?** Yes, with step 2.2's iterative index scans, which fill the filtered vector branch up to the limit `hnsw.max_scan_tuples`: when almost nothing the person may see is near the question it can still come back short, a smaller answer and never a leak; and with the pool and the fusion constant chosen from the golden set in [Module 7](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/docs/course-plan.md).

### 5.3 · Reranking with a cross-encoder

- **The problem.** The fused search finds the right paragraphs but not always in the right order: "my wheelie bin was not emptied" puts the paragraph about bin sizes before the missed collections procedure.
- **Our approach.** A reranker reads the question with each of the first `depth` fused candidates and reorders them; equal scores keep the fused order; the reranker only ever sees what the permission filter passed; the tests play a stand-in's recorded scores, and a scorer refuses a pair that was not recorded rather than make up a score.
- **In production?** Yes, with an open cross-encoder run by the team, such as [`cross-encoder/ms-marco-MiniLM-L6-v2`](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2), its scores recorded with `record_scores.py` for the tests, and the depth chosen in Module 7 against the time each extra candidate costs.

## Check questions

```question
id: recap-why-hybrid
prompt: A resident types POL-WST-002. Which half of the hybrid query finds the policy?
options:
  - The vector half, because the model reads the reference number
  - The full-text half, because the paragraph quotes the number and the stand-in model drops words with digits
answer: The full-text half, because the paragraph quotes the number and the stand-in model drops words with digits
explanation: >-
  A bare reference number gives the model nothing to read, so the vector half brings nothing (step 5.2). The
  full-text half matches the number as a phrase (step 5.1), and fusion keeps it first.
```

```question
id: recap-filter
prompt: Where does the permission filter sit in this module's search?
options:
  - In both halves of the hybrid query, before fusion and before the reranker
  - After the reranker, on the final results
answer: In both halves of the hybrid query, before fusion and before the reranker
explanation: >-
  A paragraph the person may not see never enters the fusion and is never sent to the reranker, so it cannot be
  returned, ranked or read for that person.
```

```question
id: recap-rerank-cost
prompt: Why does the reranker read only the first 10 fused candidates and not the whole library?
options:
  - Because a cross-encoder needs a pass of the model for every question and paragraph pair, computed for each question
  - Because PostgreSQL can only return 10 rows to Python
answer: Because a cross-encoder needs a pass of the model for every question and paragraph pair, computed for each question
explanation: >-
  Nothing can be computed ahead of time for a cross-encoder, so its cost grows with every paragraph it reads. The
  fast hybrid search narrows the library first.
```

## Further reading

- PostgreSQL: [controlling text search](https://www.postgresql.org/docs/16/textsearch-controls.html), for `websearch_to_tsquery` and the ranking functions
- Reciprocal rank fusion: [the paper that introduced it](https://cormack.uwaterloo.ca/cormacksigir09-rrf.pdf) (Cormack, Clarke and Büttcher, SIGIR 2009), and [Azure AI Search's page on RRF](https://learn.microsoft.com/en-us/azure/search/hybrid-search-ranking)
- [pgvector](https://github.com/pgvector/pgvector): its section on hybrid search, with full-text search and reciprocal rank fusion or a cross-encoder
- Sentence Transformers: [cross-encoders](https://sbert.net/docs/cross_encoder/usage/usage.html), how they differ from embedding models and why they rerank a few candidates
- The Azure AI Search labs: [hybrid search and reciprocal rank fusion](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/31/README.md) and [the semantic ranker](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/32/README.md), the same ideas on a cloud service

**Next:** Module 6, answers with citations, turns the best paragraphs into an answer that quotes and links the exact paragraph, or says it cannot find one. It is coming soon, as described in [the course plan](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/docs/course-plan.md).
