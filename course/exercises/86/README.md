# Search and answers: hybrid search, reranking, cited answers

## Concept

Step 8.3 keeps the index true to the council's stores. A list of paragraphs is still not an answer, and the council's residents ask questions, not queries. Module 5 found the paragraphs and Module 6 wrote answers that cite them, each in its own step, with its own sample data. Here they run as one path, on the live index, as the person who asks. One new danger comes with that: the model may cite a paper the person was never given, because it was trained on text like it or because a prompt asked it to. The check in code has to catch that without telling the person what the paper is.

## Theory

**The path of one question.**

1. **Retrieve as the person.** `retrieve` runs `library.search` inside `as_person`: step 5.2's hybrid query, with the permission filter in both of its branches, then step 5.3's reranker over the first candidates, with row-level security behind it all. One change from Module 5: the full-text column holds each paragraph's document id beside its words, so `POL-PKG-010` finds that policy. Step 7.2 found the gap, and the capstone closes it.
2. **Nothing found, no model.** When the search returns nothing the person may see, the answer is "not found" at once. Calling the model with no paragraphs costs money and invites it to answer from what it remembers.
3. **The model writes an answer** in the shape of Module 6: `found` is `all`, `partly` or `none`, `missing` names what the paragraphs do not answer, and each sentence cites paragraphs by name, `<document>/v<version>#<anchor>`, with the words it quotes. The tests play recorded replies from `council_replies.json`, through `answers.py`'s `RecordedModel`, as step 6.1 does. Some of the replies are wrong on purpose. Connecting a real model is course 2's subject, [Calling frontier models in production](https://github.com/IcodeNet/icode-course-fde-models).
4. **The answer is checked in code** before anyone sees it (below). Any problem means the person sees "withheld", never the answer.
5. **Sources with links.** Each paragraph cited is listed once, in the order first cited, with its title, version, date and link: on the public site for a public paragraph, in the source system for any other (step 6.3).

**The checks, in order.** `answer_problems` refuses:

- an answer that says `none` but still has sentences, or `all` or `partly` with none;
- a sentence with no text, because a citation under nothing would be shown as an answer;
- a sentence with no citation, because a claim with no source cannot be checked;
- a citation to a paragraph that was not among those given to the model;
- a quote that is not in its paragraph. Runs of spaces and line breaks count as one space, so a quote copied across a line break still matches. A changed number never does: "50 pounds" is not in "52 pounds".

**A citation that was not given is not named.** A resident asks about the Mill Lane depot. The search gives the model public paragraphs only, and the recorded reply cites the cabinet paper anyway. The answer is withheld, and the problem says "cites a paragraph that was not given", without the paper's name. Problems go to the team's log, and step 2.5 showed that a log, a title or a count can leak as surely as a result. The same reply, for a cabinet member who was given the paper, is shown with a staff link.

**What this step leaves out.** The index holds current versions only, so an answer about an earlier charge cannot be given here. Step 6.2 shows how to answer from a replaced version and say so. And the checks prove that a quote is in its paragraph, not that the sentence says what the paragraph means. That needs people, or a judge model checked against people, which is [course 5's](https://github.com/IcodeNet/icode-course-fde-evals) subject.

## Check questions

```question
id: no-passages-no-model
prompt: A resident's question finds no paragraph they may see. Why is the model not called?
options:
  - Because with nothing to cite, any answer would come from the model's memory, and the call costs money
  - Because the model would see the private papers
answer: Because with nothing to cite, any answer would come from the model's memory, and the call costs money
explanation: >-
  The model never sees what the search did not give it. With nothing given, the only honest answer is "not found".
```

```question
id: unnamed-citation
prompt: The model cites CAB-2026-11-07-06 for a resident who was not given it. What does the team's log say?
options:
  - That a sentence cites a paragraph that was not given, without naming it
  - The paper's name, so the team can find the problem
answer: That a sentence cites a paragraph that was not given, without naming it
explanation: >-
  A log that names a private paper next to a resident's question tells anyone who reads the log what the paper is about.
```

```question
id: whitespace-not-numbers
prompt: Which of these quotes of "The garden waste charge is 52 pounds a year." passes the check?
options:
  - '"The garden waste  charge is 52 pounds" with a line break before "a year."'
  - '"The garden waste charge is 50 pounds a year."'
answer: '"The garden waste  charge is 52 pounds" with a line break before "a year."'
explanation: >-
  Runs of spaces and line breaks count as one space. Every word and number must match.
```

## Hands-on

`main.py` holds the shapes of a `Source` and a `Response`, step 6.3's `link` and `normalised`. `answers.py` holds Module 6's `Answer`, `Passage` and `RecordedModel`. Write three functions, and read `test_main.py` first:

- `retrieve(conn, groups, question, k)` searches as the person.
- `answer_problems(answer, passages)` lists what stops an answer being shown.
- `respond(conn, groups, question, model, k)` runs the whole path.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/86   # this step's folder: 86 is step 8.4
python main.py
```

It asks two questions as a resident and as a cabinet member, and prints each response with its sources.

## Recap and next

One question, one path: search as the person, no model without paragraphs, every sentence, citation and quote checked, and a withheld answer that names nothing. **Next:** step 8.5 measures the whole service on the council's judged questions and writes the evidence pack.
