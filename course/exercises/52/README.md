# Hybrid search in one query

## Concept

Step 5.1 finds `POL-WST-002` by its number and misses "how much is a residents permit". The vector search does the opposite: it finds the permit policy from the question's meaning, and has nothing to go on in a bare reference number. Each search fails where the other succeeds. Hybrid search runs both and fuses their results.

The RAG course's hybrid search lesson is still to build ([the RAG course](https://github.com/IcodeNet/icode-course-rag-search)); the Azure AI Search labs teach [hybrid search and reciprocal rank fusion](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/31/README.md) on a cloud service, with the fusion written in Python. What is new here is doing it inside PostgreSQL, in one SQL query, with the permission filter in both halves.

## Theory

**Reciprocal rank fusion.** The two searches score in different units: a cosine distance, and a `ts_rank` that has no fixed scale (step 5.1). Adding them would let one dominate by accident. Reciprocal rank fusion (RRF) uses only each paragraph's *rank* in each list: its score is the sum, over the lists it appears in, of `1 / (k + rank)`, counting ranks from 1. The constant `k`, 60 here, comes from [the paper that introduced RRF](https://cormack.uwaterloo.ca/cormacksigir09-rrf.pdf) (Cormack, Clarke and Büttcher, SIGIR 2009), which set it at 60 in a pilot and kept it; [Azure AI Search's page on RRF](https://learn.microsoft.com/en-us/azure/search/hybrid-search-ranking) gives the same formula and value. It is not the k of "the k best results". A paragraph that both searches find adds two shares and usually comes first.

**One query.** A common query, written with `WITH`, has two branches:

- the **vector branch**: the nearest paragraphs by `embedding <=> <the question's vector>`, numbered with `row_number()`;
- the **text branch**: the paragraphs that match `websearch_to_tsquery`, numbered by `ts_rank`.

A `FULL OUTER JOIN` puts a paragraph found by either side in one row, and the score is the sum of the two shares, with nothing for a branch that missed it. One query means one round trip, one snapshot of the data, and one place to check the filter.

**The filter in both branches.** `may_see` sits in the `WHERE` clause of each branch. A branch without it would bring a forbidden paragraph into the fusion, and from there into the results. The test runs a resident through many questions and checks that neither branch ever brings a draft or an officers' paper.

**Candidate pools.** Each branch brings at most `pool` candidates, here 20, before fusion. A pool too small loses a paragraph that one branch ranks low and the other ranks high; a pool too large costs time. With HNSW on the council's server, the vector branch also needs step 2.2's iterative scans, which keep scanning the index until enough rows pass the filter, or the filter can leave it short. They stop at limits: `hnsw.max_scan_tuples`, the most rows (PostgreSQL calls a row a *tuple*) one scan may visit, which [pgvector's README for version 0.8.1](https://github.com/pgvector/pgvector/blob/v0.8.1/README.md#iterative-index-scans), the version this course uses, calls approximate; and a memory limit, `hnsw.scan_mem_multiplier` times `work_mem`, the memory PostgreSQL gives each sort or hash before it spills to disk. So raising the tuple limit alone may not stop short results; that README suggests raising the memory multiplier when it does not help. [Module 7](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/docs/course-plan.md) chooses the pool and the constant from the golden set.

**No words, no vector.** A bare reference number gives the stand-in model nothing to read, and a vector of zeros has no direction, so every distance from it means nothing. `query_vector` gives None then, and the vector branch brings nothing: the text branch alone answers.

**What the tests cannot catch.** Three mistakes pass the tests: leaving out the text branch's tie-break by document and anchor, or the final one (PGlite happens to return equal ranks and scores in that order anyway, because it reads the paragraphs in the order they were stored), and leaving out the text branch's `LIMIT` (no question here finds more than 20 paragraphs, the pool). On the council's server, with thousands of paragraphs, all three matter: check your query against the docstring for them.

## Check questions

```question
id: why-ranks
prompt: Why does reciprocal rank fusion use ranks rather than adding the two searches' scores?
options:
  - Because ranks are faster to compute
  - Because the two scores are in different units with no common scale, and adding them would let one dominate by accident
answer: Because the two scores are in different units with no common scale, and adding them would let one dominate by accident
explanation: >-
  A cosine distance and a ts_rank cannot be compared. A rank means the same in both lists.
```

```question
id: filter-both
prompt: The permission filter is in the vector branch but was left out of the text branch. What can a resident get?
options:
  - Nothing more, because the vector branch is filtered
  - A restricted paragraph that the text branch matched, fused into their results
answer: A restricted paragraph that the text branch matched, fused into their results
explanation: >-
  The fusion takes whatever either branch brings. Each branch must keep the rule itself.
```

```question
id: rrf-k
prompt: In RRF, what is k = 60?
options:
  - The number of results returned
  - A constant in 1 / (k + rank) that keeps first place from counting for too much
answer: A constant in 1 / (k + rank) that keeps first place from counting for too much
explanation: >-
  With k = 60, first place scores 1/61 and second 1/62: close. Agreement between two lists matters more than winning
  one.
```

## Hands-on

`main.py` holds step 5.1's column (`TEXT_SEARCH_SQL`), `RRF_K`, `POOL`, `Fused`, `create_index`, `query_vector`, and each branch alone, `vector_ids` and `text_ids`, to compare with. Write three functions, and read `test_main.py` first:

- `fuse(ranked, rrf_k)` fuses ranked lists in Python, as a reference.
- `hybrid_search(conn, groups, query, k, pool, rrf_k)` does both searches and their fusion in one SQL query.
- `explain(hit)` says why a paragraph is where it is.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/52   # this step's folder: 52 is step 5.2
python main.py
```

## Recap and next

One query now finds a reference number by its number and a question by its meaning, with the permission filter in both halves. **Next:** step 5.3 reranks the fused candidates with a cross-encoder, which reads the question and each paragraph together.
