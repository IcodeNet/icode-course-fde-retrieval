# Tuning by the numbers

## Concept

Step 7.2 measures the search as Module 5 built it, with settings chosen by hand: a candidate pool of 20, the fusion constant 60 and a rerank depth of 10. This step asks whether other settings would do better, and answers the way a team that a customer trusts does: a rule written before any number is seen, applied on one half of the golden set, and a change kept only if the other half, never looked at while choosing, confirms it.

The Azure AI Search labs run [a retrieval bake-off](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/33/README.md) on a cloud service. What is new here is the discipline around it: the rule first, and a held-out half that can say no.

## Theory

**Why a rule written first.** With 18 settings and 21 tuning questions, one of them will look best by chance. A team that picks after seeing the numbers can always find a reason for the one it likes. Writing the rule first, `RULE` in `main.py`, takes that choice away: the numbers decide, in an order agreed beforehand.

**The rule.** Among the settings that leak nothing, take the highest recall@5 on the tuning split, then the highest MRR (step 7.2), then the cheapest: the smallest rerank depth, because each reranked paragraph costs one pass of the model (step 5.3), then the smallest pool, then the fusion constant nearest 60. A setting that leaks is never chosen, however well it finds. The rule does not look at stale results: they come from the index falling behind its stores (Module 4), not from the search's settings, so no setting can cause or cure them, and step 7.2's stale gate already stops a sign-off on any. Every mean the rule compares is unrounded, so a setting at 0.9995 never ties with one at 1.0.

**Confirm on the held-out split.** The chosen setting is then measured, with the default, on the held-out half that step 7.1 set aside. It is kept only if it leaks nothing and is no worse than the default there, in recall@5 and in MRR; otherwise the default stays. The held-out half is measured only for those two settings, and only after the choice, so it cannot steer it.

**What the council's numbers show.** On the tuning split every one of the 18 settings scores the same, recall@5 0.833 and MRR 0.857: these 21 questions cannot tell them apart. So the rule takes the cheapest, a pool of 1 with no reranking. On the held-out split that setting finds clearly less, recall@5 0.868 against the default's 1.0, so it is not confirmed and the default stays. That is the held-out split doing its job: without it, the cheapest setting would have shipped, and residents would have found less.

**What this step does not tune.** The plan names `ef_search` too, the number of candidates the HNSW index looks at (step 1.5). The council's library here has no HNSW index and a few paragraphs, so `ef_search` changes nothing and is left out rather than tuned on noise; on the council's server, with thousands of paragraphs, it is the next setting to add, by the same rule. And a golden set of 40 questions shows the method, not the council's final settings: the tuning grows with the set.

## Check questions

```question
id: rule-first
prompt: Why is the rule written before any setting is measured?
options:
  - So that the numbers decide in an agreed order, and no one can pick a favourite after seeing them
  - So that the tuning runs faster
answer: So that the numbers decide in an agreed order, and no one can pick a favourite after seeing them
explanation: >-
  With many settings and few questions, one setting always looks best by chance. A rule written first takes the
  choice away from whoever is looking at the numbers.
```

```question
id: held-out-no
prompt: The rule chooses a pool of 1 with no reranking on the tuning split. On the held-out split it finds less than the default. What happens?
options:
  - The default stays, because the held-out split did not confirm the choice
  - The choice is kept, because the rule chose it
answer: The default stays, because the held-out split did not confirm the choice
explanation: >-
  The tuning split could not tell the settings apart, so the cheapest won. The held-out split showed what it cost.
```

```question
id: leak-never
prompt: A setting has the best recall@5 on the tuning split but returned one paragraph an audience may not see. Can the rule choose it?
options:
  - No, a setting that leaks is never chosen
  - Yes, if its recall is high enough
answer: No, a setting that leaks is never chosen
explanation: >-
  As in step 7.2, a leak is not traded against finding.
```

## Hands-on

`main.py` holds `RULE`, `Setting`, `DEFAULT`, `SETTINGS`, `Measured`, `Decision`, step 7.1's `split` and `measure`, which scores one setting on a set of cases. Write three functions, and read `test_main.py` first:

- `choose(measured)` applies the first half of the rule.
- `confirm(chosen, default)` applies the second half, on the held-out split.
- `tune(conn, cases, settings)` applies the whole rule once.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/74   # this step's folder: 74 is step 7.3
python main.py
```

It prints the rule, the choice on the tuning split, both settings on the held-out split, and what is kept.

## Recap and next

Settings chosen by a rule written first, on one half of the golden set, and kept only when the other half confirms them. **Next:** step 7.4 sums up Module 7.
