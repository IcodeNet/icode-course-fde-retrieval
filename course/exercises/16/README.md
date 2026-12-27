# Vectors in pgvector

## Concept

Step 1.3 loads the council's paragraphs whole and current. A resident still cannot find one: "how long must I live here to join the housing register" shares few words with "lived in Acme Vale for at least three years". The RAG course's [embeddings and similarity](https://github.com/IcodeNet/icode-course-rag-search/blob/main/course/exercises/12/README.md) lesson teaches the answer: turn each text into a list of numbers, an embedding, so that texts that mean similar things get lists that point the same way, and find the nearest. This course takes that idea as known.

What it adds is where the vectors live. In a demo they sit in a Python list or a separate vector database. In the customer's system they belong beside the paragraph they came from, in the same database, under the same rules: the same versions, the same permission checks in Module 2, the same deletes in Module 4. pgvector puts them there.

## Theory

**The `vector` column.** pgvector adds a column type, `vector(n)`, which holds exactly `n` numbers ([pgvector's README](https://github.com/pgvector/pgvector) documents it). The size is part of the column: a vector of any other size is refused. Each embedding model makes vectors of one size, so the column is tied to the models whose size it fits. This step's column is `vector(384)`, the size that `all-minilm:22m` makes.

**One row per passage and model.** `passage_embeddings` has the model's name in its primary key: `(document_id, version, anchor, model)`. Vectors from two models are not comparable, even when they have the same size, because each model puts meaning in different places. Keeping the model's name on every row, and filtering on it in every search, makes it impossible to compare a query from one model with paragraphs from another. It also lets a new model's vectors be built beside the old ones, which step 4.4 needs to change models without stopping the search. The foreign key to `passages`, with `ON DELETE CASCADE`, removes a paragraph's vectors when the paragraph goes.

**Distance operators.** pgvector compares vectors with three operators: `<->` is the straight-line (Euclidean) distance, `<#>` is the negative inner product, and `<=>` is the cosine distance, 1 minus the cosine similarity. The RAG course uses cosine similarity, and so does this course: `ORDER BY embedding <=> %s LIMIT 5` returns the five nearest, and `1 - distance` is the similarity. Ties are possible, so the query adds `document_id` and `anchor` to the order, and the same question always gives the same list.

**Only what the council publishes now.** The nearest paragraph can be from version 2 of the housing policy, or from the withdrawn fees table: Module 0's stale findings. The search joins `documents` and keeps only rows whose version is the document's `current_version`. A withdrawn document has `current_version` `NULL`, which matches no version, so it has no results.

**Check before storing.** A vector of the wrong size is refused by the column, but only after part of a batch may be written; a vector with `NaN` (not a number) or infinity is accepted by some versions and poisons every distance. A vector of zeros has no direction, so its cosine distance to anything is undefined; the stand-in makes one for a text with no words, such as "?!". The given `check_vector` refuses all three, and the code checks every vector first and stores the whole set in one transaction, so a bad vector stores nothing.

**Psycopg and pgvector together.** `conftest.py` registers [pgvector's psycopg adapter](https://github.com/pgvector/pgvector-python), so a numpy array passed as a parameter goes to PostgreSQL as a `vector`, and a `vector` comes back as pgvector's `Vector` type (`.to_list()` gives the numbers).

**The stand-in and the real model.** The tests use the course's stand-in, `acme-hash-384`: each word adds +1 or -1 at a place chosen by a hash of the word, and the vector is scaled to length 1. It is built in numpy, it is the same on every computer, it needs no download, and it is named as a stand-in, because it knows only shared words and nothing about meaning. A real model is optional and free: [Ollama](https://ollama.com/download) runs `all-minilm:22m` on your own computer. Install it, then run `npm run local-model` in the `course` folder: it checks that Ollama runs, starts it if it is stopped, and downloads the model (46 MB, once); if Ollama is missing, it prints how to install it and installs nothing. Then `python main.py --live "..."` stores real vectors under the model's own name, in the same column, because both make 384 numbers.

**What still needs a vector.** A new version arrives with paragraphs that have no vector yet. `missing_embeddings` lists the paragraphs of current versions that have none for a model, so that only those are sent to the model: Module 4's freshness job runs it after every load.

## Check questions

```question
id: model-in-key
prompt: The council changes from one embedding model to another of the same size, 384. Why does every row still carry the model's name?
options:
  - So that a query embedded by one model is only compared with paragraphs embedded by the same model
  - Because pgvector needs a name for each vector
  - To make the table smaller
answer: So that a query embedded by one model is only compared with paragraphs embedded by the same model
explanation: >-
  Two models of the same size put meaning in different places, so a distance between their vectors means nothing. The
  name in the key keeps them apart, and lets both sets exist at once while the new one is built.
```

```question
id: cosine-operator
prompt: Which pgvector operator gives the cosine distance, and how does the search turn it into a similarity?
options:
  - "<->, and the similarity is the distance itself"
  - "<=>, and the similarity is 1 minus the distance"
  - "<#>, and the similarity is the distance times -1"
answer: "<=>, and the similarity is 1 minus the distance"
explanation: >-
  <=> is cosine distance, 1 minus cosine similarity, so 1 minus the distance gives the similarity back: 1.0 for the
  same direction, 0 for nothing in common. <-> is Euclidean distance and <#> is the negative inner product.
```

```question
id: current-only
prompt: The paragraph nearest to a resident's question is in version 2 of the housing policy, and version 3 is current. What does nearest return?
options:
  - The version 2 paragraph, because it is the nearest
  - Only paragraphs of current versions, so version 3's paragraphs and never version 2's
answer: Only paragraphs of current versions, so version 3's paragraphs and never version 2's
explanation: >-
  The search joins documents and keeps rows whose version is current_version. Old versions stay in the database, so
  that old citations can still be checked, and never come back as answers.
```

```question
id: why-stand-in
prompt: In your own words, why do the tests use a stand-in embedding model, and what can they not show because of it?
answer: >-
  The stand-in is the same on every computer, needs no download and no network, and runs in an instant, so the tests
  check the storing, the distance, the version filter and the ordering exactly. It only knows shared words, so the
  tests cannot show how well a real model finds a paraphrase: that needs the real model, which is optional through
  Ollama, and a measurement, which Module 7 makes.
explanation: >-
  The tests check our code. How good the model is gets measured on its own, with a golden set.
```

## Hands-on

`main.py` holds the schema with `passage_embeddings`, a small part of the council (`COUNCIL`, with a superseded version and a withdrawn document), the two models (`STAND_IN` and `LIVE`), the stand-in `hash_embed`, `ollama_embed` for the optional live run, and `check_vector`. Write three functions, and read `test_main.py` first:

- `store_embeddings(conn, model, vectors)` checks every vector with `check_vector`, then stores them all in one transaction, replacing a passage's vector for the same model.
- `nearest(conn, model, query, k=5)` returns the `k` nearest paragraphs of current versions, for the same model, nearest first, ties by document and anchor, with `similarity` rounded to 6 places.
- `missing_embeddings(conn, model)` lists the paragraphs of current versions that have no vector for the model.

Press **Run tests**. Red at the start is normal; one test passes on the starter, because it only checks the stand-in.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/16   # this step's folder: 16 is step 1.4
python main.py "how long must I live here to join the housing register"
python main.py --live "how long must I live here to join the housing register"   # optional: needs Ollama
```

The plain run uses the stand-in; it finds the housing policy because the question shares its words. The live run uses `all-minilm:22m`: try a question with no words in common, such as "bins not emptied", and compare.

## Recap and next

Every paragraph can have a vector beside it, for each model, checked before it is stored, and the nearest paragraphs of current versions come back from one SQL query. **Next:** step 1.5 makes that search fast with an index, and measures what the index gives up.
