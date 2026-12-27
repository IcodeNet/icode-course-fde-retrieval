# Exact or approximate

## Concept

Step 1.4 finds the nearest paragraphs by comparing the question with every vector in the table. That is exact, and on the council's few hundred paragraphs it is quick. A county council, or a law firm with twenty years of files, has millions, and comparing with every one of them on every question is too slow. An index makes it fast by not looking at everything, and so it can miss. A forward deployed engineer measures how much it misses, and chooses the settings with numbers.

There is a second problem, which matters for Module 2. When a search also filters, "only what a resident may see", an index that looks at a few candidates can find that none of them pass the filter, and return fewer results than asked for, or none.

## Theory

**HNSW in pgvector.** HNSW (Hierarchical Navigable Small World) is a graph: each vector is linked to some of its nearest neighbours, in layers, and a search walks the graph towards the query. [Vector fields, HNSW and profiles](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/27/README.md) in the Azure AI Search labs explains the idea; this step does it in PostgreSQL. pgvector creates one with:

```sql
CREATE INDEX bench_embedding_hnsw ON bench USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);
```

- `vector_cosine_ops` builds it for cosine distance, the `<=>` operator; an index serves the operator it was built for.
- `m` is how many links each vector keeps (pgvector's default is 16); `ef_construction` is how many candidates the build considers for each vector (default 64), and pgvector requires it to be at least twice `m`. Larger values give a better graph, a slower build and a bigger index.

**`ef_search`: the setting you tune.** When a search runs, `hnsw.ef_search` (default 40) is how many candidates it keeps as it walks the graph. It is also the most results one pass of the index can return. Higher finds more of the true nearest vectors and takes longer. It is set per transaction with `SELECT set_config('hnsw.ef_search', '100', true)`, where `true` means "for this transaction only", so one search's setting never leaks into the next one on the same connection. [pgvector's README](https://github.com/pgvector/pgvector) lists every setting.

**Recall: what the index gives up.** Recall@k is the share of the true top k, from an exact search, that the indexed search also returns. The RAG course's [BM25 lesson](https://github.com/IcodeNet/icode-course-rag-search/blob/main/course/exercises/11/README.md) measures recall@k against a golden set of right answers; here the "right answers" are the exact search's own results, so the number measures the index alone, not the embedding model. An exact search is forced by turning off index scans for the transaction (`enable_indexscan`), and an indexed one by turning off sequential scans (`enable_seqscan`), because on a table of 2,000 rows PostgreSQL's planner may rightly decide that reading everything is quicker. On millions of rows it chooses the index by itself. `EXPLAIN` shows which plan a query gets.

**A filter cuts the results short.** With `ef_search` 10, the index returns its 10 best candidates and then PostgreSQL applies `WHERE audience = 'public'`. If one row in ten is public, about one candidate survives: on this step's table a search for ten results returns about 0.8 rows on average, often one and sometimes none. Nothing is wrong with the data: the index ran out of candidates. In Module 2 the filter is "what this person may see", and a resident who gets one result, or none, when twenty public paragraphs match, gets a worse answer than an officer for no reason.

**Iterative index scans fix it.** pgvector 0.8.0 added `hnsw.iterative_scan`: when the filter leaves too few rows, the index goes back for more candidates until it has enough, or reaches a limit (`hnsw.max_scan_tuples`). `strict_order` returns them in exact distance order; `relaxed_order` is quicker and can return them slightly out of order, so the query sorts them again in an outer query. The `MATERIALIZED` keyword on the common table expression stops PostgreSQL from merging the two queries back into one. PGlite's pgvector is 1.0.0 and has iterative scans, so this step runs them on PGlite.

**Settings as parameters, never as text.** `set_config` takes the setting's name and value as parameters, and the code checks them against the allowed values first. A setting built by joining strings is a way in for SQL injection; one of the tests tries it.

## Check questions

```question
id: ef-search-trade
prompt: Recall@10 is 0.79 with ef_search 10 and 1.00 with ef_search 100. Why not always use 1000?
options:
  - Because ef_search above 100 returns wrong rows
  - Because each search keeps more candidates and takes longer; the right value is the smallest that reaches the recall the customer needs
  - Because PostgreSQL ignores values above 100
answer: Because each search keeps more candidates and takes longer; the right value is the smallest that reaches the recall the customer needs
explanation: >-
  ef_search trades speed for recall. Step 7.3 chooses it with numbers, against a target agreed with the customer, and
  measures latency on a full server, because PGlite's timings are not production timings.
```

```question
id: why-short
prompt: A search for 10 public paragraphs, with ef_search 10 and no iterative scan, returns 1. What happened?
options:
  - Only one public paragraph exists
  - The index returned its 10 best candidates, the filter kept about one in ten, and the index had no more to give
  - The filter is wrong
answer: The index returned its 10 best candidates, the filter kept about one in ten, and the index had no more to give
explanation: >-
  The filter is applied to what the index returns, and one pass returns at most ef_search rows. Iterative scans let the
  index go back for more until the filter has enough.
```

```question
id: recall-measures-what
prompt: This step's recall compares the indexed search with an exact search. What does that number measure?
options:
  - How good the embedding model is
  - How much the index misses compared with checking every row
  - How often the answer is right
answer: How much the index misses compared with checking every row
explanation: >-
  Both searches use the same vectors, so the model's quality cancels out. Recall against a golden set of right answers
  measures the model and the index together; Module 7 does that.
```

```question
id: set-local
prompt: In your own words, why does every setting in this step last for one transaction only?
answer: >-
  A connection is used for one search after another, and in a pool by one person after another. A setting made for one
  search, such as a low ef_search or an exact scan, must not change the next search on the same connection.
  set_config with true undoes itself when the transaction ends.
explanation: >-
  The same rule keeps a person's groups from leaking to the next request in step 2.4.
```

## Hands-on

`main.py` fills a table, `bench`, with 2,000 synthetic vectors of 32 numbers (one row in ten `public`, the rest `officers`), gives `queries()` for probe vectors, `Setting` for how a search runs, and `uses_index`, which reads `EXPLAIN`. Write four functions, and read `test_main.py` first:

- `create_hnsw_index(conn, m=16, ef_construction=64)` checks the two settings, builds the index for cosine distance, and returns its name.
- `apply_setting(conn, setting)` checks the setting, then sets `hnsw.ef_search`, `hnsw.iterative_scan`, and `enable_indexscan` or `enable_seqscan` for the current transaction, with parameters.
- `search(conn, query, k, setting, audience=None)` returns the ids of the nearest rows, nearest first, filtered by audience in the same query, sorted again in an outer query.
- `recall(conn, probes, k, setting, audience=None)` returns the average share of the exact top `k` that the search finds.

Press **Run tests**. Red at the start is normal. The tests build an index several times, so they take longer than the others in this module.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/18   # this step's folder: 18 is step 1.5
python main.py
```

It prints recall at three values of `ef_search`, and how many of ten public rows a filtered search returns with each iterative mode. **Experiment:** build the index with `m=4` and `ef_construction=8`, and see what happens to recall at `ef_search` 40.

## Recap and next

The search is fast with an index, you can say what it gives up as a number, and a filtered search returns as many rows as it should. **Next:** the recap of Module 1, then Module 2 puts "who may see what" into that filter, and adds a second lock behind it.
