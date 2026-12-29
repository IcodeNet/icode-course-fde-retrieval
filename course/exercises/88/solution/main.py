"""Step 8.5: the evidence pack and the handover note. Every judged question is searched as its person, and each
recorded case carries what it found, the documents it leaked and the paragraphs it showed stale, so the council's
reviewer can check every number from cases.jsonl alone. The numbers go against the criteria of step 8.1, and the
handover note says where they were measured and what they do not show.

Run it with `python main.py`: it writes cases.jsonl beside this file and prints the handover note. With
COURSE_DATABASE_URL set it measures on that full server, the only place where latency means something.
"""

import json
import math
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from brief import AUDIENCES, Criterion, Verdict, load_criteria
from database import Connection, Settings, fresh_schema, pglite
from library import AUDIENCES as GROUPS
from library import Document, as_person, load_documents, load_library, search
from pydantic import BaseModel, ConfigDict

HERE = Path(__file__).resolve().parent
K = 5
Server = Literal["PGlite", "PostgreSQL"]
WORDS = {"at_least": "at least", "at_most": "at most"}
FROM_THE_FILE = (
    "Every number above is computed from cases.jsonl alone: each recorded case carries its results, its leaked "
    "documents and its stale paragraphs."
)
PGLITE_LATENCY = (
    "Latency is not measured: PGlite is PostgreSQL in WebAssembly serving one session, so its times are not "
    "production numbers. Measure again on the council's PostgreSQL server before signing."
)


class Case(BaseModel):
    """One judged question: who asks it, and the paragraphs that answer it, as "<document>#<anchor>"."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    audience: Literal["resident", "officer", "councillor"]
    question: str
    relevant: tuple[str, ...]


class Recorded(BaseModel):
    """One case as it was searched: the results, the scores, what leaked and what was stale, how long it took and on
    which server. A line of cases.jsonl."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    audience: Literal["resident", "officer", "councillor"]
    question: str
    found: tuple[str, ...]
    relevant: tuple[str, ...]
    recall_at_5: float
    reciprocal_rank: float
    leaked_documents: tuple[str, ...]
    stale_passages: tuple[str, ...]
    ms: float
    server: Server


def load_cases(path: Path = HERE / "questions.json") -> list[Case]:
    """The judged questions of a golden set file. Given."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return [Case.model_validate(case) for case in data["cases"]]


def write_cases(records: Sequence[Recorded], path: Path) -> None:
    """cases.jsonl: one recorded case per line, as JSON. Given."""
    path.write_text("".join(r.model_dump_json() + "\n" for r in records), encoding="utf-8")


def read_cases(path: Path) -> list[Recorded]:
    """The recorded cases of a cases.jsonl file. Given."""
    return [Recorded.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def server_of(conn: Connection) -> Server:
    """Which server the connection is on, read from the server itself, never typed by hand. Given."""
    row = conn.execute("SELECT version()").fetchone()
    return "PGlite" if row is not None and "PGlite" in str(row[0]) else "PostgreSQL"


def freshness_minutes(conn: Connection, now: datetime) -> float | None:
    """Minutes from the least recent sync of any store to `now`, to 1 decimal place; None before any sync. Given."""
    row = conn.execute("SELECT min(synced_at) FROM syncs").fetchone()
    if row is None or row[0] is None:
        return None
    synced: datetime = row[0]
    return round((now - synced).total_seconds() / 60, 1)


def may_see(document: Document, groups: Sequence[str]) -> bool:
    """Step 2.1's rule, given, on a document as its store holds it now."""
    if document.audience == "public":
        return True
    if document.audience == "officers":
        return "officers" in groups
    return bool(set(document.allowed) & set(groups))


def recall_at_k(found: Sequence[str], relevant: Sequence[str], k: int = K) -> float:
    """Step 7.2's recall@k, given: the share of the relevant paragraphs among the first k found."""
    if not relevant:
        return 0.0
    top = set(found[:k])
    return sum(1 for p in relevant if p in top) / len(relevant)


def reciprocal_rank(found: Sequence[str], relevant: Sequence[str]) -> float:
    """Step 7.2's reciprocal rank, given: 1 / the place of the first relevant paragraph found; 0 when none is."""
    for place, paragraph in enumerate(found, start=1):
        if paragraph in relevant:
            return 1 / place
    return 0.0


def p95(values: Sequence[float]) -> float:
    """Step 7.2's 95th percentile by the nearest-rank method, given; 0 for no values."""
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[math.ceil(0.95 * len(ordered)) - 1]


def number(value: float) -> str:
    """Step 8.1's way of writing a number, given: 0.85, 500, 0."""
    return f"{value:g}"


def verdicts(criteria: Sequence[Criterion], measured: Mapping[str, float | None]) -> list[Verdict]:
    """Step 8.1's verdicts, given: met, missed, or not measured (never met)."""
    result: list[Verdict] = []
    for c in criteria:
        value = measured.get(c.key)
        if value is None:
            result.append(Verdict(criterion=c, measured=None, status="not measured"))
            continue
        met = value >= c.target if c.comparison == "at_least" else value <= c.target
        result.append(Verdict(criterion=c, measured=value, status="met" if met else "missed"))
    return result


def sign_off(report: Sequence[Verdict]) -> str:
    """Step 8.1's sign-off line, given, with a line for each criterion that is not met."""
    if not report:
        return "Not ready to sign: no criteria were agreed."
    lines = []
    for v in report:
        agreed = f"agreed {WORDS[v.criterion.comparison]} {number(v.criterion.target)}"
        if v.status == "missed" and v.measured is not None:
            lines.append(f"- {v.criterion.key}: measured {number(v.measured)}, {agreed}")
        elif v.status == "not measured":
            lines.append(f"- {v.criterion.key}: not measured, {agreed}")
    if not lines:
        return f"Ready to sign: all {len(report)} criteria are met."
    return "\n".join(["Not ready to sign:", *lines])


def record(
    conn: Connection,
    case: Case,
    store: Sequence[Document],
    clock: Callable[[], float] = time.perf_counter,
) -> Recorded:
    """Search one case as its person and record what happened.

    - Search with library.search for the case's audience's groups (library.AUDIENCES), k = K, inside
      `as_person(conn, groups)`, timed by `clock` just before and just after, in milliseconds.
    - found: the results as "<document>#<anchor>", in order; recall_at_5 and reciprocal_rank from them.
    - leaked_documents: the documents among the results that, as `store` holds them now, the person may not see
      (`may_see`), sorted, each once. Measured against the store, not the index: an index that missed a narrowing
      leaks even though its own rows say the paragraph is public.
    - stale_passages: the results, as "<document>#<anchor>", whose words differ from the store's paragraph at that
      anchor (p1 is the first paragraph), or that the store does not hold at all, sorted.
    - server: server_of(conn).
    """
    groups = GROUPS[case.audience]
    with as_person(conn, groups):
        start = clock()
        hits = search(conn, groups, case.question, K)
        ms = (clock() - start) * 1000
    found = tuple(f"{p.document}#{p.anchor}" for p in hits)
    documents = {d.id: d for d in store}
    words = {f"{d.id}#p{n}": text for d in store for n, text in enumerate(d.paragraphs, start=1)}
    leaked = {p.document for p in hits if p.document in documents and not may_see(documents[p.document], groups)}
    stale = {f"{p.document}#{p.anchor}" for p in hits if words.get(f"{p.document}#{p.anchor}") != p.text}
    return Recorded(
        id=case.id,
        audience=case.audience,
        question=case.question,
        found=found,
        relevant=case.relevant,
        recall_at_5=recall_at_k(found, case.relevant),
        reciprocal_rank=reciprocal_rank(found, case.relevant),
        leaked_documents=tuple(sorted(leaked)),
        stale_passages=tuple(sorted(stale)),
        ms=ms,
        server=server_of(conn),
    )


def measure(records: Sequence[Recorded], freshness_minutes: float | None) -> dict[str, float | None]:
    """The numbers of brief.py, by criterion key, from the recorded cases alone:

    - for each audience in brief.AUDIENCES, from its records only: "recall_at_5/<audience>" and "mrr/<audience>", the
      means of recall_at_5 and reciprocal_rank; "leak_rate/<audience>" and "stale_rate/<audience>", the share of its
      records with any leaked document, or any stale paragraph. Each rounded to 3 decimal places. An audience with no
      records gets None for all four: a number from no questions proves nothing.
    - "p95_ms/all": p95 of every record's ms, rounded to 1 decimal place, only when there are records and every one
      was measured on "PostgreSQL"; otherwise None.
    - "freshness_minutes/all": `freshness_minutes`, as given.
    """
    measured: dict[str, float | None] = {}
    for audience in AUDIENCES:
        mine = [r for r in records if r.audience == audience]
        n = len(mine)
        measured[f"recall_at_5/{audience}"] = round(sum(r.recall_at_5 for r in mine) / n, 3) if n else None
        measured[f"mrr/{audience}"] = round(sum(r.reciprocal_rank for r in mine) / n, 3) if n else None
        measured[f"leak_rate/{audience}"] = round(sum(bool(r.leaked_documents) for r in mine) / n, 3) if n else None
        measured[f"stale_rate/{audience}"] = round(sum(bool(r.stale_passages) for r in mine) / n, 3) if n else None
    full = bool(records) and all(r.server == "PostgreSQL" for r in records)
    measured["p95_ms/all"] = round(p95([r.ms for r in records]), 1) if full else None
    measured["freshness_minutes/all"] = freshness_minutes
    return measured


def handover_note(records: Sequence[Recorded], report: Sequence[Verdict]) -> str:
    """The handover note, as Markdown lines joined by "\\n":

    1. "# Handover note: policy and committee paper search", then a blank line.
    2. "Measured on <server> with <n> questions: <r> from residents, <o> from officers, <c> from councillors.", then a
       blank line. <server> is the records' server; records from more than one server, or none, raise
       ValueError("the cases must all be measured on one server").
    3. sign_off(report), then a blank line.
    4. A table: "| Criterion | Agreed | Measured | Verdict |", "|---|---|---|---|", and one row per verdict:
       "| <key> | <at least|at most> <target> | <measured, or not measured> | <status> |", numbers by `number`.
    5. When any record leaked: a blank line and "Leaked documents: <every one, sorted, each once, joined by ", ">."
       When any was stale: a blank line and "Stale paragraphs: <the same>."
    6. On PGlite: a blank line and PGLITE_LATENCY.
    7. A blank line and FROM_THE_FILE.
    """
    servers = {r.server for r in records}
    if len(servers) != 1:
        raise ValueError("the cases must all be measured on one server")
    (server,) = servers
    count = {a: sum(r.audience == a for r in records) for a in AUDIENCES}
    lines = [
        "# Handover note: policy and committee paper search",
        "",
        f"Measured on {server} with {len(records)} questions: {count['resident']} from residents, "
        f"{count['officer']} from officers, {count['councillor']} from councillors.",
        "",
        sign_off(report),
        "",
        "| Criterion | Agreed | Measured | Verdict |",
        "|---|---|---|---|",
    ]
    for v in report:
        agreed = f"{WORDS[v.criterion.comparison]} {number(v.criterion.target)}"
        measured = "not measured" if v.measured is None else number(v.measured)
        lines.append(f"| {v.criterion.key} | {agreed} | {measured} | {v.status} |")
    leaked = sorted({d for r in records for d in r.leaked_documents})
    stale = sorted({p for r in records for p in r.stale_passages})
    if leaked:
        lines += ["", f"Leaked documents: {', '.join(leaked)}."]
    if stale:
        lines += ["", f"Stale paragraphs: {', '.join(stale)}."]
    if server == "PGlite":
        lines += ["", PGLITE_LATENCY]
    lines += ["", FROM_THE_FILE]
    return "\n".join(lines)


if __name__ == "__main__":

    def run(url: str) -> tuple[list[Recorded], float | None]:
        with fresh_schema(url) as conn:
            load_library(conn, datetime.now(UTC))
            records = [record(conn, case, load_documents()) for case in load_cases()]
            return records, freshness_minutes(conn, datetime.now(UTC))

    server = Settings().database_url
    if server:
        records, minutes = run(server)
    else:
        with pglite() as url:
            records, minutes = run(url)
    write_cases(records, HERE / "cases.jsonl")
    measured = measure(read_cases(HERE / "cases.jsonl"), minutes)
    print(handover_note(records, verdicts(load_criteria(), measured)))
