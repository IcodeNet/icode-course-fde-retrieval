# Not found, partly found, superseded

## Concept

Step 6.1 shows only answers whose every quote checks out. Two kinds of honest answer are still missing. Some questions the council's documents do not answer at all, or answer only in part, and a resident is better served by "I could not find this" than by a confident guess. And policies change: the garden waste charge was 48 pounds a year in version 1 and is 52 pounds in version 2, so an answer must say which version and date it quotes, and must never quote one that has been replaced.

The Azure AI Search labs teach [empty results and "I don't know"](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/48/README.md) on a cloud service. Here the same rule is code that checks the model's reply, with the version of every source.

## Theory

**Found, partly found, not found.** The reply says, in `found`, whether the paragraphs answer the question in full (`all`), in part (`partly`) or not at all (`none`), and lists in `missing` what they do not answer. Each is checked against the rest of the reply:

- with no paragraphs at all, the answer is "not found" without asking the model: there is nothing it could cite;
- `none` with no sentences is shown as `NOT_FOUND`, a plain sentence; `none` with sentences contradicts itself, and is held back;
- `all` or `partly` with no sentences is held back: it claims an answer and gives none;
- `partly` is shown with what is missing said in plain words after it, "I could not find: ...", and is held back when it names nothing missing (a blank item counts as nothing), because a partial answer that hides its gap reads like a full one.

The wording of `NOT_FOUND` is careful: "I could not find this in the council's published documents." It does not say the answer does not exist, only that the published documents do not give it.

**Versions and dates.** Each source is named under the answer with its title, id, version, the day it was published, and the paragraph: "Garden waste collection policy (POL-WST-002), version 2, published 1 December 2026, paragraph p2". A resident who prints the answer, or an officer who checks it months later, can tell which text it came from.

**A replaced version is never quoted.** Module 4's search returns current versions only, so a resident's answer normally never sees an old one. But an answer can be built from older text on purpose, for an officer looking at history, or by mistake, from a cache or a connector that lags. So the answer checks every source's version itself: a quote from a version that has been replaced is held back, with the reason. The quote checks of step 6.1 come first, so an invented quote is reported as invented, whatever its version.

## Check questions

```question
id: partly
prompt: The policies say what garden waste costs but nothing about a second bin. What should a resident's answer to "what does garden waste cost and can I have a second bin" say?
options:
  - The cost, with its source, and that a second bin could not be found
  - The cost only, since that part is certain
answer: The cost, with its source, and that a second bin could not be found
explanation: >-
  A partial answer that hides its gap reads like a full one. Saying what is missing tells the resident to ask
  elsewhere.
```

```question
id: none-with-sentences
prompt: A reply says found is "none" but also gives a sentence with a citation. What happens?
options:
  - The sentence is shown, because it has a citation
  - It is held back, because the reply contradicts itself
answer: It is held back, because the reply contradicts itself
explanation: >-
  Either the documents answer the question or they do not. A reply that says both cannot be trusted with either.
```

```question
id: superseded
prompt: Why check the version of every source, when Module 4's search already returns current versions only?
options:
  - Because an answer can still be built from older text, from a cache, a lagging connector or a search over history
  - Because old versions are always wrong
answer: Because an answer can still be built from older text, from a cache, a lagging connector or a search over history
explanation: >-
  The check costs nothing and closes the gap where it would hurt most: a resident told last year's charge.
```

## Hands-on

`main.py` holds `HELD_BACK`, `NOT_FOUND`, `Response`, `held`, and step 6.1's `normalise`, `parse_reply` and `quote_problems`, given. Write three functions, and read `test_main.py` first:

- `superseded_citations(answer, passages)` finds the quotes from replaced versions.
- `source_line(passage)` names a source with its version and date.
- `respond(question, passages, model)` gives the answer a person sees, in the order of checks in its docstring.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/62   # this step's folder: 62 is step 6.2
python main.py
```

It shows a question the documents do not answer, a partial answer that says what it could not find, and an answer from version 1 held back.

## Recap and next

An answer says what it cannot find, names the version and date of every source, and never quotes a replaced version. **Next:** step 6.3 links each source to its exact paragraph, on the right site for each person.
