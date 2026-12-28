# Links a resident can follow

## Concept

Step 6.2 names every source with its version and date; a resident still cannot open one. A citation is only as useful as the link under it. A resident who reads "52 pounds a year" wants to click through to the paragraph that says so, on the council's public website. An officer wants the same paragraph in the system where the document lives, with its version. And a link must never become a way round the permission filter: no address, label or title of a paper a person may not see should ever reach them.

## Theory

**Two sites, one paragraph.** The council publishes policies at `https://www.acme-vale.example/policies` and public committee papers at `https://democracy.acme-vale.example/papers`. Staff open the source system at `https://intranet.acme-vale.example`. All three are invented: names ending in `.example` are reserved for examples and never reach a real site. A public link ends in the paragraph's anchor, `#p2`, so the browser opens the page at the exact paragraph; step 3.4 keeps anchors stable while the words around them change, so these links last.

**Which link for whom.**

- A resident gets the public link, and only for a paragraph that is public and current: the public site holds nothing else.
- Staff get the link into the source system, with the version in the address, for anything they may see. That includes an exempt committee paper for a cabinet member, and a replaced version for an officer checking what was published when.
- A person who may not see a paragraph gets no link for it at all: `link_for` gives None, and the label, which is the document's title, is never built.

**Addresses carry ids, never titles.** A title can be the secret: "Sale of the Mill Lane depot site" tells anyone that the council is selling the depot. Addresses end up in browser histories, server logs and links that people forward, so every address names the document by its id only, and the test checks every word of every title against every address. The title appears only in the label, and only for a person who may see the paper.

**Defence in depth.** Answers are built from passages that already passed the permission filter, so `link_for` should never meet a paragraph the person may not see. It checks anyway, because a link can also be built outside an answer, for a list of sources or an email, and the check costs one line.

## Check questions

```question
id: no-title
prompt: Why does a link name a paper by its id, and never by its title?
options:
  - Because ids are shorter
  - Because addresses end up in logs, histories and forwarded links, and a title can itself be exempt information
answer: Because addresses end up in logs, histories and forwarded links, and a title can itself be exempt information
explanation: >-
  "Sale of the Mill Lane depot site" is the secret. The title goes only in the label, for someone who may see the
  paper.
```

```question
id: resident-old-version
prompt: A resident's answer would cite version 1 of the garden waste policy. What link do they get?
options:
  - No link, because the public site holds only current versions, and step 6.2 holds such an answer back anyway
  - A link to version 1 on the public site
answer: No link, because the public site holds only current versions, and step 6.2 holds such an answer back anyway
explanation: >-
  Staff can open old versions in the source system, by the version in the address. Residents see only what is
  current.
```

```question
id: member
prompt: A cabinet member opens an answer that cites the exempt depot paper. Where does its link go?
options:
  - To the committee system, by its id and version, with its title as the label
  - To the public committee site
answer: To the committee system, by its id and version, with its title as the label
explanation: >-
  The member may see the paper, so they get it, in the system that holds exempt papers. The public site never does.
```

## Hands-on

`main.py` holds `PUBLIC_SITE`, `STAFF_SITE` and `Link`; `answers.py` the passages and `may_see`. Write three functions, and read `test_main.py` first:

- `public_link(passage)` gives the paragraph's address on the public site, or refuses.
- `staff_link(passage)` gives its address in the source system, with the version.
- `link_for(passage, groups)` gives the link a person gets, or None.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/64   # this step's folder: 64 is step 6.3
python main.py
```

It prints the link a resident, an officer and a cabinet member each get for every paragraph, or "no link".

## Recap and next

Every source links to its exact paragraph, on the public site for a resident and in the source system for staff, by id and never by title, and only for what the person may see. **Next:** step 6.4 sums up Module 6.
