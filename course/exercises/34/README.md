# The committee system's export

## Concept

Step 3.2 brought the policy library in, change by change, with permissions mapped from SharePoint's groups. The council's committee papers live elsewhere: in the committee management system, which publishes agendas, reports and minutes for Cabinet, the Planning Committee and the Licensing Committee. It has no change feed and no groups. Each night it writes an export of every meeting, and in it a rule that SharePoint never had: some items are *exempt*. Their papers are kept from the public, for a reason the law names, and sometimes only until a date.

This step builds the connector for that export. Two things are new: the connector works out the changes itself, and a paper's audience depends on the date as well as on the paper.

## Theory

**Meetings, items and papers.** A meeting of a committee has an agenda: a numbered list of items. Each item has one or more papers, the reports the members read before the meeting. In the export, `CAB-2026-11-07` is the Cabinet meeting of 7 November 2026; its item 6 has one paper, `CAB-2026-11-07-06`.

**Exempt information.** A council meets in public, but [Schedule 12A to the Local Government Act 1972](https://www.legislation.gov.uk/ukpga/1972/70/schedule/12A) lets it keep some information from the public. Part 1 lists seven kinds, by paragraph: paragraph 1 is information relating to any individual, paragraph 3 information relating to the financial or business affairs of any particular person, paragraph 6 information that reveals the council proposes to give a notice or make an order, and so on. Part 2 says the information is exempt "if and so long as" the public interest in keeping it back outweighs the public interest in disclosing it. So an exemption can end: when a contract is signed, the prices that were sensitive during the negotiation may no longer be. Deciding that is the council's job, not the connector's. In acme-council's system the committee clerk records, for each exempt item, the paragraph, the last day the exemption applies (or none, until someone reviews it) and a public title, the words the public agenda shows instead. All of it is invented here, and none of it is legal advice.

**Exempt means restricted, to whom?** While an item is exempt, its papers are "restricted": allowed to the committee's members, `committee:cabinet` for Cabinet, and to the service that wrote the paper, such as `service:property`. That matches the exempt Cabinet papers of Module 2. On the day after the last day, they are public. The rule takes `today` as an argument, never the computer's clock, so a test can ask "who may see this on 31 January, and on 1 February?" and get the same answer every time. In production `today` is the council's own date, in Europe/London: a server whose clock is in a time zone ahead of the UK would reach 1 February first, and publish the paper while it is still exempt.

**The agenda is a document too, and the title is content.** The public agenda lists every item, including the exempt ones, because residents may know that the council discussed a property matter. It must not say which property. Step 2.5 showed that a title is content: "Disposal of land at Mill Lane depot" tells a resident what the exempt paper is about. So the agenda shows an exempt item by its public title, "Property matter in the east of the district", and the paragraph of Schedule 12A, and never the item's title or its papers' titles. When the exemption ends, the agenda shows the real title, and its revision changes with it.

**From a whole export to changes.** An export is a full copy, not a list of changes. The connector does what the folder connector did in step 3.1: it builds every document as of today, compares each one's revision with the state in the cursor, and reports what is new or different as upserts and what has gone as deletes. The cursor also names the committee system that wrote the export, so a cursor saved from another council's system, or another test environment, is refused with `ResyncRequired` rather than read as a list of documents that have all gone. A withdrawn paper is left out of the documents, so the comparison reports it as a delete. One id is one document: committee systems do carry a deferred report to a later agenda, and if two papers in one export shared an id, one could lend its access to the other's words. So an export with a repeated id, or a paper with an agenda's id, is refused whole, before anything is delivered. The check counts every id once, so an export of thousands of papers is checked in a moment. Because the documents are built as of today, an exemption that ends overnight shows up as an upsert of the paper and of its agenda, even though nobody changed the export.

**Exemptions that end are a deadline.** The connector notices an ended exemption only when it next runs. `exemptions_ending` lists the papers that become public within the next few days, with the first day each is public. [Module 4](https://github.com/IcodeNet/icode-course-fde-retrieval/blob/main/docs/course-plan.md) uses it to make sure the index runs on that day, and shows the lag. An index that keeps a paper restricted for a day too long is a small failure; one that publishes it a day early is a leak, and the inclusive last day is what prevents it.

## Check questions

```question
id: last-day
prompt: An item's exemption runs until 31 January 2027. On 31 January, who may see its paper?
options:
  - Everyone, because the exemption ends that day
  - Only the committee's members and the service named on the item
answer: Only the committee's members and the service named on the item
explanation: >-
  The date is the last day the exemption applies. The paper is public from 1 February. Publishing a day early would be
  a leak; a day late is only a delay.
```

```question
id: public-title
prompt: Why does the public agenda show "Property matter in the east of the district" instead of the item's title?
options:
  - Because the title is too long for the agenda
  - Because the title would tell a resident what the exempt paper is about
answer: Because the title would tell a resident what the exempt paper is about
explanation: >-
  A title is content, as step 2.5 showed. The agenda still says that an exempt item exists, and under which paragraph
  of Schedule 12A, which is what the public may know.
```

```question
id: no-change-still-a-change
prompt: Nobody edits the export, but a paper's exemption ended yesterday. What does the connector report tonight?
options:
  - Nothing, because the export is the same
  - An upsert of the paper, now public, and of its meeting's agenda, now showing the real title
answer: An upsert of the paper, now public, and of its meeting's agenda, now showing the real title
explanation: >-
  The documents are built as of today, so their access and the agenda's text change with the date, and so do their
  revisions.
```

```question
id: who-decides
prompt: In your own words, why does the connector take the last day of an exemption from the export rather than work out when an exemption should end?
answer: >-
  Whether information is still exempt depends on the public interest test in Schedule 12A, which is a decision for the
  council's officers, not for code. The connector applies the decision the clerk recorded, on the date it was recorded
  for, and lists the endings coming up so that people can check them.
explanation: >-
  A forward deployed engineer puts the customer's decisions into code faithfully. Making the decision for them, here,
  would be making a legal judgement.
```

## Hands-on

`main.py` holds the export's shape (`Exemption`, `Paper`, `Item`, `Meeting`, `Export`), `load_export`, which reads `committee.json`, `long_date`, `is_exempt`, `revision_of`, and `CommitteeConnector`, which offers step 3.1's contract. Write four functions, and read `test_main.py` first:

- `paper_access(item, committee, today)` returns who may see the item's papers on that day.
- `agenda_text(meeting, today)` returns the public agenda, with exempt items by their public title.
- `documents_from_export(export, today)` returns every agenda and every paper that is not withdrawn.
- `exemptions_ending(export, today, within_days)` returns the papers that become public soon, with the day.

Press **Run tests**. Red at the start is normal.

**Then run it.** In a second terminal, in the `course` folder:

```sh
source .venv/bin/activate
cd .workshop/tracks/python/playgrounds/34   # this step's folder: 34 is step 3.3
python main.py
```

It reads the export as of 5 January and 1 February 2027. Compare the leisure centre paper, item 7 of Cabinet, on the two days.

## Recap and next

The committee papers arrive through the same contract as the policies, with each paper's audience worked out for the day, an agenda that never names what is exempt, and a list of the exemptions that end soon. **Next:** step 3.4 turns the PDF and Word files that the connectors deliver into the paragraphs that the index stores and cites.
