# Reranking with a cross-encoder

## Concept

Step 5.2 finds the right paragraphs, but not always in the right order. A resident types "my wheelie bin was not emptied", and the fused search puts the paragraph about bin sizes first, because it says "wheelie bin": the vector search ranks it first, and the word search finds nothing, because no paragraph has every word of the question. The paragraph that answers, the missed collections procedure, comes third. A *reranker* reads the question and each of the best candidates together, and puts them in a better order.

The Azure AI Search labs teach [the semantic ranker](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/32/README.md), a reranker that the cloud service runs for you. Here the reranker is an open model that you run yourself, over candidates that the permission filter has already passed.

## Theory

**Two ways to compare a question with a paragraph.** The embedding model of Module 1 is a *bi-encoder*: it turns the question and each paragraph into a vector separately, so the paragraphs' vectors can be computed once, stored and searched with an index. A *cross-encoder* reads the question and one paragraph as a single input and gives one score for the pair. The [Sentence Transformers documentation](https://sbert.net/docs/cross_encoder/usage/usage.html) says it generally gives better results than a bi-encoder, and is slower, because it needs a pass of the model "for each pair rather than each text". Nothing can be computed ahead of time: every question needs a new pass over every paragraph it scores. So a cross-encoder never searches the whole library. It reorders the few candidates that the fast search found.

**Rerank depth.** The reranker reads the first `depth` fused candidates, 10 here, and puts them in its order. The candidates after them follow in their fused order, with no score. A paragraph that the fused search ranked seventh can come up into the top five, as "garden waste collected" shows in the tests; a paragraph the fused search never brought cannot. More depth finds more and costs one more pass of the model for each extra candidate. [Module 7](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/docs/course-plan.md) chooses the depth from the golden set, with the time it costs.

**Equal scores keep the fused order.** When the reranker cannot tell two paragraphs apart, the fused order decides. For a bare reference number such as `POL-WST-002`, this step's reranker reads no words at all and every score is the same, so the paragraph that step 5.1 found by its number stays first.

**The filter first.** The reranker reads only the candidates of step 5.2's query, which has `may_see` in both branches. A paragraph the person may not see is never sent to the reranker at all, so its words never leave the database for that person, even to a model that the council runs itself. The test checks what the reranker was asked, not only what came back.

**The reranker of this course, and a real one.** The tests must run offline and give the same answer every time, so this step uses a stand-in, `acme-overlap-reranker` in `search_store.py`, clearly labelled as one, just as `acme-thesaurus-384` stands in for an embedding model. It reads the question and the paragraph together: one point for each word of the question (or its group in the council's thesaurus) that the paragraph has, and half a point more for each pair of the question's words that the paragraph has side by side, in the same order. A real cross-encoder learns what makes a paragraph answer a question from training data. One open model is [`cross-encoder/ms-marco-MiniLM-L6-v2`](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2), trained on the passage ranking task of [MS MARCO](https://microsoft.github.io/msmarco/), Microsoft's public collection of real, anonymised search questions, each with web passages marked as containing its answer, and licensed Apache-2.0; its scores are raw model outputs, not probabilities, and only their order means something. Its model card reports 1,800 documents a second on a V100 GPU; on a laptop's processor it is slower.

**Scores played from a recording.** The tests do not call the reranker: `recorded_scorer` plays scores from `scores.json`, and a question and paragraph that were not recorded raise an error instead of getting a made-up score. `record_scores.py` writes that file. With `--stand-in`, it records the stand-in's scores, and a test checks that every score in the file is the stand-in's own and that the file names the stand-in as its model. With `--model`, on a computer that has the `sentence-transformers` package, it records a real cross-encoder's scores into another file, named with `--out` (it refuses to overwrite `scores.json`), which names that model: `python record_scores.py --model cross-encoder/ms-marco-MiniLM-L6-v2 --out scores-minilm.json`. The course does not install `sentence-transformers`, and no test needs it. To try it, install PyTorch first, with the command that [PyTorch's own selector](https://pytorch.org/get-started/locally/) gives for your computer with "Compute Platform: CPU", so that the GPU build is not downloaded, then `uv pip install sentence-transformers`, in the course's virtual environment.

## Check questions

```question
id: why-not-search-all
prompt: Why does the cross-encoder reorder 10 candidates instead of scoring every paragraph in the library?
options:
  - Because it can only read 10 paragraphs at a time
  - Because it needs a pass of the model for every question and paragraph pair, and nothing can be computed ahead of time
answer: Because it needs a pass of the model for every question and paragraph pair, and nothing can be computed ahead of time
explanation: >-
  A bi-encoder's paragraph vectors are computed once and searched with an index. A cross-encoder reads the question
  with each paragraph, so its cost grows with every paragraph it scores, for every question.
```

```question
id: depth
prompt: The answer to a question is the fused search's 14th candidate, and the reranker reads 10. Can reranking bring it into the top 5?
options:
  - Yes, the reranker reads every candidate
  - No, it follows in its fused place after the 10 the reranker read
answer: No, it follows in its fused place after the 10 the reranker read
explanation: >-
  Only the first `depth` candidates are read again. A deeper rerank would find it, at the cost of four more passes of
  the model for every question.
```

```question
id: filter-before
prompt: Why does the permission filter run before the reranker, and not on the reranker's results?
options:
  - Because the reranker is too slow to read forbidden paragraphs as well
  - So that a paragraph the person may not see is never sent to the reranker at all
answer: So that a paragraph the person may not see is never sent to the reranker at all
explanation: >-
  Filtering afterwards can leave too few allowed results, or none, when the best candidates are ones the person may
  not see, as step 2.2's test shows; and even when enough are left, the forbidden paragraph's words have already gone
  to the model for that person, and a later change could let one through. The filter belongs where the candidates
  are chosen.
```

```question
id: recorded
prompt: A test asks the recorded scorer about a question that was never recorded. What happens?
options:
  - It raises an error, so that no score is ever made up
  - It gives the paragraph a score of zero
answer: It raises an error, so that no score is ever made up
explanation: >-
  A zero would quietly push the paragraph down and the test would pass for the wrong reason. The fix is to add the
  question to record_scores.py and record it again.
```

## Hands-on

`main.py` holds step 5.1's column, step 5.2's search as `fused_candidates` (with the text of each paragraph), `DEPTH`, `Candidate`, `Reranked` and `create_index`. `search_store.py` holds the stand-in reranker, and `scores.json` its recorded scores. Write three functions, and read `test_main.py` first:

- `rerank(question, candidates, scorer, depth)` puts the first `depth` candidates in the scorer's order and the rest after them.
- `recorded_scorer(path)` plays the recorded scores, and refuses a pair that was not recorded.
- `search_and_rerank(conn, groups, question, scorer, k, depth)` searches, reranks and keeps the first k.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/54   # this step's folder: 54 is step 5.3
python main.py
```

It shows the fused order and the reranked order for two of a resident's questions. To record the stand-in's scores again after changing a question, run `python record_scores.py --stand-in` in the same folder.

## Recap and next

A reranker reads the question with each of the best candidates and puts them in a better order, after the permission filter and within a depth that Module 7 will choose. **Next:** step 5.4 sums up Module 5.
