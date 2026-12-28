# A golden set per audience

## Concept

Modules 1 to 6 built a search that finds the right paragraph, for the right person, and answers from it. Module 7 proves it, in numbers the council can sign off. Every number starts from the same thing: a **golden set**, questions that residents, officers and the policy team really ask, each judged by the council's own officers for the paragraphs that answer it. This step builds the golden set, checks it before it measures anything, and splits it once, so that step 7.3 can tune on one half and confirm on the other.

The idea of a golden set comes from the RAG course ([BM25 by hand](https://github.com/IcodeNet/icode-course-rag-search/blob/main/course/exercises/11/README.md) measures with one), and the Azure AI Search labs build [a labelled evaluation set](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/43/README.md). What is new here is the audience: a question is judged for the person who asks it.

## Theory

**One set per audience.** A resident and a policy officer can type the same words and need different answers: the policy team may see a draft that a resident must never get. So each case says who asks it (`resident`, `officer` or `policy`, with the groups in `search.AUDIENCES`) and lists the paragraphs that answer it for that person, as `<document>#<anchor>`. The council's set, `golden.json`, has 40 cases: 18 for residents, 11 for officers and 11 for the policy team. They are invented for the course, like the council, and the file says so.

**Check the set before trusting it.** A golden set with a mistake in it measures the mistake. `golden_problems` refuses:

- an id used twice, or the same question asked twice for one audience, which would count one case twice;
- a case with no relevant paragraph, which no search can pass or fail;
- a paragraph that is not in the index, a typo or a document since withdrawn;
- most important, a paragraph the audience may not see. A resident's expected answer must be public: a golden set that expects an officers' paragraph for a resident rewards the search for leaking it.

**Judged by the people who know.** The judgments are the council's, not the team's: an officer who answers residents every day knows which paragraph answers "my wheelie bin was not emptied". The team writes the questions down; the council's officers say what answers them and sign the set off. That is why the set is a file the council can read, not code.

**Split once, before anything is measured.** Step 7.3 tunes the search's settings, and a setting tuned and judged on the same questions always looks better than it is. So `split` divides each audience's cases into a tuning half and a held-out half. The split goes by a hash of each case's id, the same every time and whatever order the cases come in, and never by looking at a score. Each audience is split on its own, so both halves have residents, officers and the policy team.

**What a set of 40 cannot do.** Forty questions over a small library show the method, not the council's real numbers: one question changes a resident's recall by more than five points. A real golden set grows with every question the service cannot answer, and course 5, [eval gates and production monitoring](https://github.com/IcodeNet/icode-course-fde-evals), keeps it running in CI.

## Check questions

```question
id: residents-public
prompt: Why must every paragraph a resident's case expects be public?
options:
  - Because otherwise the golden set rewards the search for showing a resident something they may not see
  - Because public paragraphs are easier to find
answer: Because otherwise the golden set rewards the search for showing a resident something they may not see
explanation: >-
  The golden set says what a right answer is. If a right answer is a leak, a search that leaks scores higher.
```

```question
id: who-judges
prompt: Who should say which paragraphs answer a case?
options:
  - The council's officers who answer such questions, and sign the set off
  - The team that built the search, from its results
answer: The council's officers who answer such questions, and sign the set off
explanation: >-
  Judging from the search's own results only measures whether the search agrees with itself.
```

```question
id: split-first
prompt: Why is the set split before anything is measured, and by the hash of each id?
options:
  - So that no score can steer which questions are used to tune and which to confirm
  - Because a hash is faster than sorting
answer: So that no score can steer which questions are used to tune and which to confirm
explanation: >-
  A split chosen after seeing scores lets the easy questions drift into the held-out half, and the confirmation
  proves nothing.
```

## Hands-on

`golden.py` holds `Case` and `load_golden`; `search.py`, the search of Module 5 with `AUDIENCES`, `visible` and `indexed_text`. Write three functions, and read `test_main.py` first:

- `golden_problems(conn, cases)` lists everything wrong with a golden set.
- `counts(cases)` counts the cases of each audience.
- `split(cases)` divides them into a tuning set and a held-out set.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/70   # this step's folder: 70 is step 7.1
python main.py
```

It checks the council's golden set against the index, and prints the counts and the split.

## Recap and next

A golden set per audience, judged by the council, checked so that it can never reward a leak, and split once. **Next:** step 7.2 measures the search on it: what it finds, how high, whether anything leaked or was stale, and how long it took.
