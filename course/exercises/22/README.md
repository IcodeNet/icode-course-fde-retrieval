# The filter inside the query

## Concept

Step 2.1 put the council's rule into the database as `may_see`. The search does not use it yet. The obvious fix is to search as before and then drop what the person may not see, and it goes wrong in two ways. A resident who asks about the Mill Lane depot gets nothing at all, because all of the nearest paragraphs are exempt Cabinet papers. And every one of those paragraphs has already left the database and passed through the search's code, where one log line, one cache or one error message can keep it.

This step puts the filter where it belongs: in the same query as the vector search, so that the database returns only what the person may see, and returns enough of it.

## Theory

**Three ways to filter.** The step's `main.py` holds the first two, given, so that you can see what they do:

- **No filter** (`search_unfiltered`): the demo's search. A resident gets the exempt papers.
- **Filter after ranking** (`search_then_filter`): rank for everyone, keep the top k, then drop the forbidden ones in Python. Nothing forbidden is shown in the end, but the results come back short, and forbidden text has reached your code. Azure AI Search calls this post-filtering; its [vector queries](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/30/README.md) lesson shows the same problem with fewer than k results.
- **Filter inside the query** (`search`, yours): the `WHERE` clause of the vector search includes `may_see(d.audience, d.allowed, <groups>)`, beside the current-version and model filters. The database returns only rows the person may see.

**What "inside the query" guarantees with HNSW, exactly.** It is easy to claim more than is true here. pgvector's HNSW index, the approximate index of [step 1.5](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/18/README.md), finds candidate rows by walking its graph, and PostgreSQL applies the `WHERE` clause to each candidate the index returns. So a forbidden paragraph *is* compared with the question inside the database, as a candidate, and then dropped. What the filter guarantees is that a row the person may not see never leaves the query, except as a difference in how long the query takes: it is never returned, counted, logged or cached by your code. That difference is real: on this step's data the depot question takes measurably longer for a resident, because the index walks past the exempt papers first. Someone who can time many searches precisely can learn a little from it; [step 2.5](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/28/README.md) deals with the leaks around the results, and a customer who needs more pads response times. It does not guarantee that the row is never scored. For the council that is the guarantee that matters, because a leak is something that reaches a person or a log, and everything inside the query stays inside the database.

**Filtered results come back short, and iterative scans fill them.** Because the filter applies to the index's candidates, step 1.5's problem returns: with `hnsw.ef_search` 10 the index offers 10 candidates, all of them exempt Cabinet papers, and a resident gets none. Iterative index scans (`hnsw.iterative_scan`, pgvector 0.8.0 and later) send the index back for more candidates until the filter has enough, so the resident gets a full page. The search sorts the rows again in an outer query, because `relaxed_order` can return them slightly out of order. The index does not go back for ever: `hnsw.max_scan_tuples` caps how many rows one search may visit (20,000 by default), so when almost nothing a person may see is near the question, the page can still come back short. That is a correct, smaller answer, never a leak.

**Making PostgreSQL use the index.** On a table of a few hundred rows, PostgreSQL's planner prefers to read every row and sort them, which is exact and never short. On the customer's millions of rows it uses the index by itself. To see the index's behaviour here, the search turns off `enable_sort` for its transaction, so that the rows come in the index's order; step 1.5 did the same with `enable_seqscan`. The settings are set with `set_config(..., true)` and end with the transaction.

**The filter belongs to the server.** The groups in the query come from the person's checked identity, never from anything the person or their browser sends; step 2.4 takes them from a signed sign-in token. The search builds the filter itself, and nothing the caller sends can widen it, as Azure AI Search's [approved-only filter](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/36/README.md) lesson insists. The groups are a parameter of the query, never part of its text.

**Counts obey the filter too.** "About 180 results" shown to a resident who is given 31 tells them that about 149 paragraphs exist that they may not see, and a few searches narrow down what they are about. Every number the search shows, counts and totals included, comes from the same filtered query.

**The test the customer asks for.** When a customer asks "could someone see a paper they should not?", the answer is a test, not a promise. `leaks` runs every person's questions through a search and checks each result against the documents table with `may_see`, apart from the search itself. It reports a leak by person, document id and the question's number, never the question's words or the document's title. It runs on every change, and the eval gates of [course 5](https://github.com/IcodeNet/icode-course-fde-evals) make it a gate a release must pass.

## Check questions

```question
id: what-is-guaranteed
prompt: With the permission filter in the same query as pgvector's HNSW search, which statement is true?
options:
  - A paragraph the person may not see is never compared with the question
  - A paragraph the person may not see can be compared with the question inside the database, as a candidate, and is never returned
  - The filter runs in Python after the database returns its rows
answer: A paragraph the person may not see can be compared with the question inside the database, as a candidate, and is never returned
explanation: >-
  The HNSW index returns candidates and PostgreSQL applies the WHERE clause to them, so forbidden candidates are scored
  and then dropped. The guarantee is that they never leave the query: not returned, not counted, not logged.
```

```question
id: post-filter-empty
prompt: A resident asks about the depot. Ranking for everyone and then dropping forbidden results gives them nothing. Why?
options:
  - No public paragraph mentions the depot
  - The top results are all exempt Cabinet papers, so dropping them leaves none of the k places filled
  - The resident's groups are wrong
answer: The top results are all exempt Cabinet papers, so dropping them leaves none of the k places filled
explanation: >-
  31 public paragraphs answer the question, but 180 exempt ones are nearer. Filtering after ranking can only remove
  results, never fetch the next ones. Filtering in the query, with iterative scans, fills the page from what the
  resident may see.
```

```question
id: count-leak
prompt: The results page says "About 180 results" and shows a resident 31. What does the number tell them?
options:
  - Nothing, because they cannot open the other 149
  - That about 149 paragraphs they may not see match their question, which a few more searches can narrow down
answer: That about 149 paragraphs they may not see match their question, which a few more searches can narrow down
explanation: >-
  A count is a fact about the data. A count of forbidden rows is a leak, even with no paragraph shown. Counts come
  from the same filtered query as the results.
```

```question
id: leaks-test
prompt: In your own words, why does leaks check each result against the documents table instead of trusting the search's own filter?
answer: >-
  The test is there to catch a search that is wrong. If it used the search's own filter, a mistake in that filter
  would pass its own test. Checking every result with may_see against the documents table, apart from the search, finds
  any result the person may not see, whatever the search did.
explanation: >-
  A test that uses the code it tests proves nothing. leaks finds the unfiltered search's ten leaks per resident
  question and none in the filtered one.
```

## Hands-on

`main.py` holds `Hit` and the two given searches, and imports the council from `council.py`: five named documents (the garden waste and housing allocations policies, the lone working procedure, the draft parking policy and the Cabinet agenda of 7 November 2026), 60 exempt Cabinet papers about the depot sale, 15 public depot notices and 10 staff procedures, every paragraph embedded with the course's stand-in model, with an HNSW index. Write three functions, and read `test_main.py` first:

- `search(conn, groups, query, k=5, ef_search=40, iterative="relaxed_order")` returns the k nearest paragraphs the person may see, with the filter in the query, settings for one transaction, and an outer sort.
- `count_results(conn, groups, query, min_similarity)` counts what the person may see above a similarity.
- `leaks(conn, people, queries, run)` runs every person's questions through `run` and reports every result they may not see, by id and number.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/22   # this step's folder: 22 is step 2.2
python main.py
```

As a resident, the unfiltered search shows exempt papers, filtering afterwards shows nothing, and your search shows the public notices. **Experiment:** call `search` with `ef_search=10, iterative="off"` as a resident and count the results.

## Recap and next

The search returns only what the person may see, fills the page, and counts only what it shows, and a test proves it. But the rule is kept by one line of one query. **Next:** step 2.3 adds a second lock in the database, for the query that forgets that line.
