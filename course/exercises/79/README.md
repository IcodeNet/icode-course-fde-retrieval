# Recap: what we learned

Module 7 turns the search of Modules 1 to 6 into numbers the council can sign off: a golden set per audience, judged by the council and checked so that it can never reward a leak; recall@5 and MRR per audience, with the leak rate and stale rate as gates of zero; and settings chosen by a rule written first and confirmed on questions held back. This recap goes back over each step: the problem, our approach, and what a team does at work.

There is no hands-on in this step. `notes.md` is yours to fill in.

## What each step solved

### 7.1 · A golden set per audience

- **The problem.** Without judged questions, "the search is good" is an opinion, and the same words need different answers for a resident and for the policy team.
- **Our approach.** Questions per audience, each judged for the paragraphs that answer it; checks that refuse a duplicate, an empty case, a paragraph the index does not hold, and above all a paragraph the audience may not see; one split by a hash of each id, fixed before any score.
- **In production?** Yes, with the council's officers judging and signing the set off, every unanswered question from the live service added to it, and the set kept in the repository beside the code.

### 7.2 · The numbers that decide

- **The problem.** A single score hides who is served badly, and a good score can hide a leak.
- **Our approach.** Recall@5 and MRR per audience; the leak rate and stale rate measured from the results, with no target but zero; latency measured and not gated on PGlite; the gates as sentences agreed before the build.
- **In production?** Yes, with the gates run on every change in CI and the numbers watched after release, which is course 5's work, [eval gates and production monitoring](https://github.com/IcodeNet/icode-course-fde-evals), and latency measured on the full server in the capstone.

### 7.3 · Tuning by the numbers

- **The problem.** With many settings and few questions, one setting always looks best by chance, and a team can find a reason for its favourite.
- **Our approach.** A rule written first: no leaks, then recall@5, then MRR, then the cheapest; applied on the tuning half; kept only if the held-out half confirms it against the default.
- **In production?** Yes, with `ef_search` added on the council's server, the golden set grown before each round of tuning, and the held-out half refreshed now and then, so that it is never tuned on by accident.

## Check questions

```question
id: recap-public
prompt: Which check of step 7.1 keeps the numbers from rewarding a leak?
options:
  - Every paragraph a case expects must be one its audience may see
  - Every case must have a different question
answer: Every paragraph a case expects must be one its audience may see
explanation: >-
  A golden set that expects an officers' paragraph for a resident scores a leaking search higher.
```

```question
id: recap-gates
prompt: Which of step 7.2's numbers can a better recall@5 never make up for?
options:
  - The leak rate and the stale rate, whose gates are zero
  - The latency
answer: The leak rate and the stale rate, whose gates are zero
explanation: >-
  They are gates of their own, not part of a score. Latency is measured on the full server in the capstone.
```

```question
id: recap-held-out
prompt: In step 7.3, every setting tied on the tuning half. What stopped the cheapest one from shipping?
options:
  - The held-out half, on which it found less than the default
  - The rule's preference for the default
answer: The held-out half, on which it found less than the default
explanation: >-
  The rule took the cheapest of the tied settings, as it should. Only the questions held back could show what that
  cost.
```

## Further reading

- The Azure AI Search labs: [Precision@k, Recall@k, MRR and NDCG](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/42/README.md), [a labelled evaluation set](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/43/README.md), [groundedness, relevance and citation fidelity](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/44/README.md) and [a retrieval bake-off](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/33/README.md)
- Course 5, [eval gates and production monitoring](https://github.com/IcodeNet/icode-course-fde-evals), which turns this golden set and these gates into CI

**Next:** Module 8, the capstone, builds acme-council's policy and committee paper search end to end, and the evidence pack the council signs. It starts with [step 8.1, the council's brief and its success criteria](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/course/exercises/80/README.md).
