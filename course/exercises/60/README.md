# Citations to the paragraph

## Concept

Module 5 finds the right paragraphs, in a good order, for the person who asks. Module 6 turns them into an answer. The council's rule for an answer is the same as its rule for an officer: say where it says so. Every sentence of an answer cites the paragraph it relies on and quotes its words, and the code checks every quote against that paragraph before anyone sees the answer. An answer that fails the check is not shown at all.

The Azure AI Search labs build [an evidence prompt with citations](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/47/README.md) and show that [a schema validates structure, not truth](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/49/README.md). Course 2 teaches answers in a shape you can check, and [rules the schema cannot hold](https://github.com/IcodeNet/icode-course-fde-models/blob/main/course/exercises/26/README.md). The RAG course's lesson on grounded answers is still to build ([the RAG course](https://github.com/IcodeNet/icode-course-rag-search)). What is new here is the check against the exact paragraph, with permissions and versions in the citation.

## Theory

**An answer in a shape the code can check.** The model is asked to reply in JSON, in the shape of `Answer` in `answers.py`: sentences, each with its citations, and each citation naming a paragraph and quoting it. A paragraph is named the way the index names it, document, version and anchor, such as `POL-WST-002/v2#p2`. The version is part of the name, so a quote from an old version can never pass under the new version's name (step 6.2 deals with old versions). A reply in any other shape, plain text with "Sure!" in front, or JSON with a field missing, is not read at all.

**The shape is not the truth.** A reply can be perfectly shaped and still wrong: a quote the paragraph does not contain, a sentence with no citation, or a citation of a paragraph the model was never given. The last one matters most here. The model is given only the paragraphs that Module 5's search returned for this person, after the permission filter; a citation of anything else is either invented or, worse, something the person may not see. So the code checks four things for every sentence: it says something, because a citation under empty words would be shown as an answer; it cites something; every paragraph it cites is one the model was given; and every quote is that paragraph's own words.

**What "the paragraph's own words" means.** The quote, with every run of spaces and line breaks made one space, must be a run of whole words of the paragraph it cites, made the same way: not of another paragraph the model was given, and not across two of them. Letter case counts, and so does every word: "50 pounds" is not "52 pounds", however close, and "charge is 5" is not part of "charge is 52", because it ends in the middle of a number. A quote of fewer than two words, such as "a", proves nothing and fails, and so does a reply with no sentences at all: there would be nothing to check. The check is deliberately literal. A paraphrase may be a fair reading, but code cannot tell a fair one from an unfair one, and the council's officers can always read the paragraph the link points to (step 6.3).

**Held back, not repaired.** When anything fails, the person sees `HELD_BACK`, a plain sentence that says no checked answer could be given, and no part of the reply: not the good sentences, not the sources. Showing the sentences that passed would show an answer the model never gave, and could drop the very sentence that made the rest true. The reasons are kept for the team, in `problems`, which go to the team's log and never to the screen, because a reason can name a paper the person may not see: "sentence 2 cites HR-POL-021/v3#p1" tells a resident that an officers' procedure exists.

**What the check does not prove.** The check proves that every quote is real: the paragraph says those words. It does not prove that the sentence says what its quote says. "The charge is 50 pounds a year", backed by the true quote "The garden waste charge is 52 pounds a year", passes every check here. Whether each sentence is faithful to its quotes is measured, on many answers, in [Module 7](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/docs/course-plan.md) and in course 5's gates, [eval gates and production monitoring](https://github.com/IcodeNet/icode-course-fde-evals); the Azure AI Search labs teach it as [groundedness, relevance and citation fidelity](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/44/README.md).

**The replies are written, not recorded.** `RecordedModel` plays replies from `replies.json`, written for the course in the shape the model is asked for, some wrong on purpose so that every check has something to catch. No reply came from a real model, and the file says so. `ReplyModel` is our own interface, in the shape of course 2's step 7.1, [An interface of our own](https://github.com/IcodeNet/icode-course-fde-models/blob/main/course/exercises/70/README.md): connecting a real model is that course's subject, and the checks here do not change with the model.

## Check questions

```question
id: why-check-quotes
prompt: The model's reply is valid JSON in exactly the agreed shape. Why check its quotes as well?
options:
  - Because valid JSON can still quote words the paragraph does not contain, or cite a paragraph the model was not given
  - Because the JSON might be too long to show
answer: Because valid JSON can still quote words the paragraph does not contain, or cite a paragraph the model was not given
explanation: >-
  A schema checks the shape. Only a check against the paragraph itself shows whether the words are really there.
```

```question
id: not-given
prompt: A resident's answer cites HR-POL-021, an officers' procedure, quoting it word for word. Why is it held back?
options:
  - Because the quote is too short
  - Because the model was not given that paragraph for this resident, so citing it is an invention or a leak
answer: Because the model was not given that paragraph for this resident, so citing it is an invention or a leak
explanation: >-
  The model only sees what the permission filter passed. A citation of anything else cannot be shown, whatever its
  words.
```

```question
id: held-back
prompt: Two sentences of an answer pass the checks and one fails. What does the resident see?
options:
  - The two sentences that passed
  - The held-back message, and no part of the answer
answer: The held-back message, and no part of the answer
explanation: >-
  The two sentences on their own are an answer the model never gave, and the failed one may have been the one that
  made the rest true. The reasons go to the team, not to the resident.
```

```question
id: paraphrase
prompt: Why does the check refuse a quote that says the same thing in other words?
options:
  - Because code cannot tell a fair paraphrase from an unfair one, and the paragraph's own words can be checked exactly
  - Because paraphrases are always wrong
answer: Because code cannot tell a fair paraphrase from an unfair one, and the paragraph's own words can be checked exactly
explanation: >-
  The sentence of the answer can be in plain words; the quote that backs it must be the paragraph's own.
```

```question
id: quote-not-sentence
prompt: An answer says "The charge is 50 pounds a year" and quotes, word for word, "The garden waste charge is 52 pounds a year". What does the check do?
options:
  - It shows the answer, because the quote is real; whether the sentence agrees with it is measured in Module 7 and course 5
  - It holds the answer back, because the sentence and the quote disagree
answer: It shows the answer, because the quote is real; whether the sentence agrees with it is measured in Module 7 and course 5
explanation: >-
  The code proves the quote, not the sentence. Faithfulness is measured on many answers, not checked in each one.
```

## Hands-on

`answers.py` holds the passages, the access rule, the answer's shape (`Answer`, `Sentence`, `Citation`), `ReplyModel` and `RecordedModel`. `main.py` holds `HELD_BACK`, `Checked` and `normalise`. Write three functions, and read `test_main.py` first:

- `parse_reply(raw)` reads the reply as an `Answer`, or gives None.
- `quote_problems(answer, passages)` lists everything that stops the answer being shown.
- `answer_question(question, passages, model)` asks the model once and shows only a checked answer.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/60   # this step's folder: 60 is step 6.1
python main.py
```

It answers three of a resident's questions: one answer is shown with its source, one is held back for an invented quote, and one for citing a paragraph the resident may not see.

## Recap and next

Every sentence cites a paragraph the person may see and quotes its words, and the code checks each quote before anything is shown. **Next:** step 6.2 answers questions that the documents answer only in part, or not at all, and keeps replaced versions out of answers.
