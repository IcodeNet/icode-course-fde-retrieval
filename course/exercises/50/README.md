# Full-text search in PostgreSQL

## Concept

Module 4 keeps the index complete and current, so search can now be tuned on an index worth tuning. The vector search of Modules 1 and 2 finds paragraphs by what they mean. It is poor at what council officers and residents type most precisely: a reference number such as `POL-WST-002`, a planning application number, a street name. An embedding model gives a code like that little meaning: the stand-in model of this module, `acme-thesaurus-384`, drops words that contain digits altogether, and real models break them into fragments. Full-text search finds the exact words.

This step adds PostgreSQL's own full-text search beside the vectors, with the permission filter in the same query. The RAG course teaches the idea of word search with [BM25 by hand](https://github.com/IcodeNet/icode-course-rag-search/blob/main/course/exercises/11/README.md); here is how PostgreSQL does it.

## Theory

**tsvector and tsquery.** PostgreSQL turns a paragraph into a `tsvector`: its words as *lexemes*, normalised forms with their positions. With the `english` configuration, "collected" and "collection" both become `collect`, and common words such as "the" and "not" are dropped. A query becomes a `tsquery`, and `@@` asks whether a tsvector matches it. The `simple` configuration only lowers the case: no stems, no common words dropped. Choose `english` for prose, `simple` for codes or names that stemming would damage. The column and the query must use the same configuration. This step fixes both at `english`: with `simple` for the query and `english` for the column, "collected" in a question would stay "collected" while the paragraph's word became `collect`, and the two would no longer match.

**A column PostgreSQL keeps up to date.** The tsvector is stored in a generated column, `GENERATED ALWAYS AS (to_tsvector('english', body)) STORED`, so PostgreSQL rewrites it whenever the paragraph changes, and no loader can forget it or write it by hand. A GIN index on it, an *inverted index* from each lexeme to the paragraphs that contain it, means a search does not read every paragraph.

**Queries the way people type them.** [`websearch_to_tsquery`](https://www.postgresql.org/docs/16/textsearch-controls.html) reads a query as a search box does: text in quotes is a phrase, "or" means either, and a leading "-" means without. So `"garden waste" -charge` becomes `'garden' <-> 'wast' & !'charg'`. In a tsquery, `&` means and, `|` means or, `!` means not, and `<->` means "followed by", which makes a phrase. Every other word must be in the paragraph: "how much is a residents permit" finds nothing, because no paragraph says "much". That is the weakness the next step fixes.

**Reference numbers.** The `english` parser reads `POL-WST-002` as a hyphenated word and its parts, and the query becomes a phrase of them, `'pol-wst' <-> 'pol' <-> 'wst' <-> '002'`, which matches the paragraph that quotes the number and no other.

**The filter in the same query.** As in step 2.2, `may_see` sits in the same `WHERE` clause as the match. "bin not emptied" finds the policy team's draft on charging for bins, and finds nothing for a resident, who gets no hint that it exists (step 2.5).

**How `ts_rank` differs from BM25.** PostgreSQL's ranking functions look at how often the query's words appear in the paragraph, how close together they are (`ts_rank_cd`) and in which part. The documentation is plain that they "do not use any global information": unlike BM25, a word that is rare across the library counts no more than a common one. That is good enough to order the matches of one query, and it is one reason the next step fuses ranks rather than scores.

**What the tests cannot catch.** The council's few paragraphs leave three mistakes unseen: ranking with `ts_rank_cd` instead of `ts_rank`, leaving out the tie-break by document and anchor (PGlite happens to return equal ranks in that order anyway), and rounding the rank to 4 decimal places instead of 6. Check your query against the docstring for those three.

## Check questions

```question
id: why-generated
prompt: Why is body_tsv a generated column rather than one the loader fills in?
options:
  - Because generated columns are faster to search
  - Because PostgreSQL then rewrites it whenever the paragraph changes, so it can never be out of step with the words
answer: Because PostgreSQL then rewrites it whenever the paragraph changes, so it can never be out of step with the words
explanation: >-
  A column the loader must remember to fill is a column some loader will forget. A generated column cannot be written
  by hand at all.
```

```question
id: every-word
prompt: A resident types "how much is a residents permit". Why does full-text search find nothing?
options:
  - Because the permit policy is restricted
  - Because every word that is not a common word must be in the paragraph, and none says "much"
answer: Because every word that is not a common word must be in the paragraph, and none says "much"
explanation: >-
  websearch_to_tsquery joins the words with "and". A question in a person's own words rarely matches a policy's words
  one for one; step 5.2 adds the vector search back.
```

```question
id: bm25
prompt: How does ts_rank differ from BM25?
options:
  - It ignores how often a word appears
  - It uses no statistics of the whole library, so a rare word counts no more than a common one
answer: It uses no statistics of the whole library, so a rare word counts no more than a common one
explanation: >-
  BM25 weighs each word by how rare it is across the documents. PostgreSQL's ranking functions look only at the
  paragraph and the query.
```

## Hands-on

`main.py` holds `CONFIG` and `Hit`. `search_store.py`, given and the same in every step of this module, holds the council's documents, `may_see` and the stand-in model. Write three functions, and read `test_main.py` first:

- `text_search_migration()` returns the SQL for the generated column and its GIN index.
- `query_terms(conn, query)` returns what PostgreSQL searches for.
- `text_search(conn, groups, query, k)` returns the best matches the person may see.

Write `text_search_migration` first: every test's fixture applies it, so until it exists every test stops with an error. Then press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/50   # this step's folder: 50 is step 5.1
python main.py
```

## Recap and next

Paragraphs now carry their words as a tsvector that PostgreSQL keeps current, and a search finds a reference number by its number, for the people allowed to see it. Questions in a person's own words still fail. **Next:** step 5.2 runs the vector search and the full-text search together, in one query, and fuses them.
