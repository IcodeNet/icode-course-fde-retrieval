# Leaks around the passage

## Concept

Steps 2.2 to 2.4 make sure a forbidden paragraph never leaves the search. A search is more than its results, though. Around it sit a search box that suggests titles as you type, a page that says how many results there are or that nothing was found, a cache that keeps answers to save time, and logs that the people who run the service read. Each of them can tell a person something about a document they may not see, without ever showing a paragraph of it. Module 0's step 0.1 already kept titles out of its explanations for this reason; this step deals with the rest.

## Theory

**Titles are content.** "Disposal of land at Mill Lane depot" tells a resident that the council plans to sell the depot, which is exactly what the exempt paper is about. A search box that suggests titles as you type is a search, and it obeys the same filter: only titles of current documents the person may see. The person's typed prefix goes into a `LIKE` pattern, where `%` and `_` are wildcards; left as they are, a single `%` would list every title. They are escaped, so they match themselves ([pattern matching](https://www.postgresql.org/docs/current/functions-matching.html)).

**"Nothing found" must say nothing.** If the page says "No results" when nothing matched, and "Some results are hidden" or "3 results you cannot see" when matches were withheld, the person learns that something exists. So the search answers both cases the same way: "No document you can see answers this." The same rule covers counts (step 2.2), error messages and response times as far as they can be kept alike. It is also the right answer for the person: as the Azure AI Search labs' ["I don't know"](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/48/README.md) lesson argues, a confident answer with no evidence is the most expensive kind of wrong. A paragraph whose similarity is below a threshold, here 0.3, is not evidence; Module 7 chooses the threshold from the golden set.

**A cache keyed without the person.** Caching the results of a common question saves time. If the key is only the question, the first person to ask decides what everyone else gets: a property officer asks about the depot, and the next resident gets the officer's cached results. The key includes the person's groups (sorted, without repeats, so the same groups always share it) as well as the question, written one way, and the number of results. A cached answer also goes stale: when a document's audience narrows or a person leaves a group, an answer cached a minute ago can show what is no longer allowed. So cached answers live only a short time (a time to live of minutes, not days), and a change of permission clears them; [Module 4](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/docs/course-plan.md) applies permission changes before anything else.

**Logs are read by other people.** The team that runs the service reads its logs, and a log is kept for months. A resident's question can hold their own name and address. A title or a paragraph in a log is a document shown to the log's readers. So a log record holds who asked and with which groups, a fingerprint of the question, how many words it had, and the results by document id and anchor. The fingerprint is an HMAC, a hash made with a secret key that the service keeps and the log's readers do not have ([Python's hmac](https://docs.python.org/3/library/hmac.html)). A plain SHA-256 of a short question is not enough: anyone who guesses the question, "is the mill lane depot being sold", can hash the guess and compare. With the HMAC, two identical questions still have the same fingerprint, so the team can see what is asked often, and only someone with the key can test a guess. The log still says something: a document id such as `CAB-2026-11-07-06` names a meeting date and an agenda item. Keep the log to the people who run the service, for as long as they need it.

**Where else.** The same question, "what does this tell someone who may not see the document?", applies to error messages (Module 1's load report), autocomplete on people's names, "related documents" links, analytics dashboards, and the answer a language model writes from the paragraphs (Module 6 shows only what the person may see to the model). Azure AI Search's [tenant isolation and document ACLs](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/79/README.md) lesson applies the same thinking across organisations.

## Check questions

```question
id: titles-content
prompt: The search box suggests "Disposal of land at Mill Lane depot" to a resident who types "dis", and they cannot open it. Is that a leak?
options:
  - No, because the paper itself stays hidden
  - Yes, because the title tells them what the exempt paper is about
answer: Yes, because the title tells them what the exempt paper is about
explanation: >-
  A title is part of a document. Suggestions are searches, and they obey the same permission filter as the results.
```

```question
id: same-notice
prompt: Why does the search show "No document you can see answers this." both when nothing matched and when every match was withheld?
options:
  - Because it is shorter than two messages
  - Because two different messages would tell the person whether documents they may not see exist
answer: Because two different messages would tell the person whether documents they may not see exist
explanation: >-
  The difference between "nothing" and "something you cannot see" is itself information. One message for both keeps it
  from the person, and is still a true and useful answer.
```

```question
id: cache-key
prompt: Results are cached by question only. A property officer asks about the depot, then a resident asks the same question. What does the resident get?
options:
  - Their own results, because the search runs again
  - The officer's cached results, exempt papers included
answer: The officer's cached results, exempt papers included
explanation: >-
  A cache answers from what it kept, without running the search or its filter. Its key must include everything that
  changes the answer, and the person's groups do.
```

```question
id: log-fingerprint
prompt: In your own words, why does the log keep an HMAC of the question, made with a key the service keeps, instead of the question itself or a plain SHA-256 of it?
answer: >-
  A resident's question can hold their own personal details, and logs are read by more people, and kept longer, than
  the search's results. A plain SHA-256 of a short question can be reversed by hashing guesses. The HMAC still shows
  when two people asked the same thing, and how often, and only someone with the key can test a guess.
explanation: >-
  Logs are for running the service, not for reading what people asked. Ids for documents and a fingerprint for the
  question give the team what it needs.
```

## Hands-on

`main.py` holds `search_hits`, step 2.2's filtered search with titles and text, `normalise`, and the council from `council.py`. Write four functions, and read `test_main.py` first:

- `cache_key(groups, query, k)` returns the SHA-256 hex of the JSON of the sorted groups, the normalised question and k.
- `suggest_titles(conn, groups, prefix, limit=5)` returns the titles the person may see that start with the prefix, ignoring case, with `%`, `_` and `\` matched as themselves.
- `results_for(conn, groups, query, k=5)` returns the hits that are good enough, or no hits with the one notice.
- `log_record(person, groups, query, results, key)` returns the log record, with ids and an HMAC of the question only; an empty key is refused.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/28   # this step's folder: 28 is step 2.5
python main.py
```

A resident and a policy officer type the same prefix and ask the same question; compare what each is shown, and what is logged.

## Recap and next

Nothing around the search tells a person about a document they may not see: not a title, a count, a "nothing found", a cached answer or a log line. **Next:** the recap of Module 2.
