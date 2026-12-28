# Recap: what we learned

Module 6 turns the paragraphs that Module 5 finds into answers the council can stand behind: every sentence cites a paragraph the person may see and quotes its words, checked in code before anything is shown; an answer says what it cannot find and which version it quotes; and every source links to its exact paragraph, on the right site for each person. This recap goes back over each step: the problem, our approach, and what a team does at work.

There is no hands-on in this step. `notes.md` is yours to fill in.

## What each step solved

### 6.1 · Citations to the paragraph

- **The problem.** A model writes fluent answers whether or not the paragraphs say so, and can cite a paragraph it was never given.
- **Our approach.** A reply in a shape the code can read; every sentence cites a paragraph by document, version and anchor, and quotes it; every quote checked, whitespace aside, against that paragraph; a citation of anything the model was not given refused; any failure holds the whole answer back.
- **In production?** Yes, with the reasons for every held-back answer logged for the team, a real model behind the same interface (course 2), and the held-back rate watched as a number in [Module 7](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/docs/course-plan.md).

### 6.2 · Not found, partly found, superseded

- **The problem.** A confident answer to a question the documents do not answer, or an answer from last year's policy, misleads a resident more than no answer.
- **Our approach.** The reply says whether it found all, part or nothing, and what is missing; contradictions are held back; every source is named with its version and date; a quote from a replaced version is held back.
- **In production?** Yes, with the not-found questions collected and sent to the team that writes the policies, because they show what residents ask that the council has not written down.

### 6.3 · Links a resident can follow

- **The problem.** A citation without a link is hard to check, and a careless link can reveal an exempt paper's title.
- **Our approach.** Public links to the exact paragraph for residents, only for what is public and current; staff links into the source system, with the version; no link at all for what the person may not see; addresses by id, never by title.
- **In production?** Yes, with the public site's paragraph anchors kept in step with step 3.4's, and the link checks run against the live sites in a scheduled job.

## Check questions

```question
id: recap-order
prompt: In what order are an answer's checks made before a resident sees it?
options:
  - The shape of the reply, then its quotes and citations, then the versions of its sources
  - The versions first, then the shape
answer: The shape of the reply, then its quotes and citations, then the versions of its sources
explanation: >-
  A reply that cannot be read cannot be checked; an invented quote is reported as invented, whatever its version;
  and only then does the version of a real quote matter (steps 6.1 and 6.2).
```

```question
id: recap-held-back
prompt: What does a resident see when one sentence of an answer quotes words its paragraph does not contain?
options:
  - The held-back message, and none of the answer
  - The other sentences, with a warning
answer: The held-back message, and none of the answer
explanation: >-
  The remaining sentences would be an answer the model never gave. The reasons go to the team.
```

```question
id: recap-links
prompt: A cabinet member and a resident both get an answer citing the exempt depot paper and a public policy. What links do they get?
options:
  - The member gets both, the paper in the committee system; the resident's answer never cites the paper, and its policy link goes to the public site
  - Both get both links
answer: The member gets both, the paper in the committee system; the resident's answer never cites the paper, and its policy link goes to the public site
explanation: >-
  The resident's search never returns the paper, step 6.1 refuses a citation of it, and step 6.3 gives no link for
  it: three checks, each enough on its own.
```

## Further reading

- The Azure AI Search labs: [an evidence prompt with citations](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/47/README.md), [empty results and "I don't know"](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/48/README.md), [a schema validates structure, not truth](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/49/README.md) and [groundedness, relevance and citation fidelity](https://github.com/IcodeNet/senior-ai-engineer-labs/blob/main/course/exercises/44/README.md)
- Course 2: [rules the schema cannot hold](https://github.com/IcodeNet/icode-course-fde-models/blob/main/course/exercises/26/README.md) and [an interface of our own](https://github.com/IcodeNet/icode-course-fde-models/blob/main/course/exercises/70/README.md)

**Next:** Module 7, measuring retrieval for the customer, turns all of this into numbers the council signs off: a golden set per audience, the leak rate and tuning by the numbers. It is coming soon, as described in [the course plan](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/docs/course-plan.md).
