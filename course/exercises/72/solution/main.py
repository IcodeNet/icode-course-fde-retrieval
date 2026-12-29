"""Step 7.2: the numbers that decide. For each audience: how much of what the golden set expects the search finds,
how high the first right answer comes, whether anything leaked or was stale, and how long the searches took; and the
gates the council signs off.

Run it with `python main.py`: it measures the search on the golden set and prints the report and its gates.
"""

import math
import time
from collections.abc import Callable, Sequence
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

from database import Connection, fresh_schema, pglite
from golden import Case, load_golden
from pydantic import BaseModel, ConfigDict
from search import AUDIENCES, SOURCE, create_index, indexed_text, search, visible

K = 5
# What the council agreed with the team before the build: recall@5 per audience, at least. Leaks and stale results
# have no target but 0.
TARGETS = {"resident": 0.85, "officer": 0.85, "policy": 0.85}
Search = Callable[[Connection, Sequence[str], str, int], list[str]]


class Scores(BaseModel):
    """One audience's numbers, unrounded: the gates compare them as they are, so one leak in 2,001 cases is not 0.
    They are rounded only when they are printed (`shown`)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    audience: str
    cases: int
    recall_at_k: float
    mrr: float
    leak_rate: float
    leaked: tuple[str, ...]
    stale_rate: float
    stale: tuple[str, ...]
    p95_ms: float


def p95(values: Sequence[float]) -> float:
    """The 95th percentile by the nearest-rank method: the value at place ceil(0.95 * n) of the sorted values, counting
    from 1; 0 for no values. Given."""
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[math.ceil(0.95 * len(ordered)) - 1]


def shown(value: float, comparison: str = "at_least") -> str:
    """A number as a report writes it: up to 6 significant figures, so 0.0004998 stays 0.0004998 and 0.8496 is not
    0.85. Figures after the sixth are cut off in the direction away from the pass, never towards it: down for a
    number that must be at least its target, so 0.8499999 is written 0.849999, never the 0.85 it is below; up for
    one that must be at most its target (`comparison` "at_most"), so 500.0009 is written 500.001, never the 500 it
    is above. Never in powers of ten, so 0.00000499998 is not 4.99998e-06. Given."""
    if value == 0 or not math.isfinite(value):
        return f"{value:g}"
    exact = Decimal(repr(value))
    away_from_the_pass = ROUND_CEILING if comparison == "at_most" else ROUND_FLOOR
    cut = exact.quantize(Decimal(1).scaleb(exact.adjusted() - 5), rounding=away_from_the_pass)
    text = f"{cut:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def recall_at_k(found: Sequence[str], relevant: Sequence[str], k: int) -> float:
    """The share of the relevant paragraphs that are among the first k found; 0 when nothing is relevant."""
    if not relevant:
        return 0.0
    top = set(found[:k])
    return sum(1 for p in relevant if p in top) / len(relevant)


def reciprocal_rank(found: Sequence[str], relevant: Sequence[str]) -> float:
    """1 / the place of the first relevant paragraph found, counting from 1; 0 when none is found."""
    for place, paragraph in enumerate(found, start=1):
        if paragraph in relevant:
            return 1 / place
    return 0.0


def scores_for(
    conn: Connection,
    cases: Sequence[Case],
    audience: str,
    run: Search = search,
    k: int = K,
    clock: Callable[[], float] = time.perf_counter,
) -> Scores:
    """The numbers for one audience, from its cases only, each searched once with the audience's groups:

    - recall_at_k and mrr: the means over the cases of recall_at_k(found, relevant, k) and reciprocal_rank;
    - leak_rate: the share of cases whose results hold a paragraph the audience may not see (search.visible), and
      leaked: those paragraphs, sorted, each once;
    - stale_rate and stale: the same for paragraphs whose indexed words differ from search.SOURCE, what the store
      says they are now;
    - p95_ms: p95 of the time each search took, by `clock` before and after it, in milliseconds.
    With no cases for the audience, every number is 0 and the lists are empty.
    """
    mine = [c for c in cases if c.audience == audience]
    allowed = visible(conn, AUDIENCES[audience])
    words = indexed_text(conn)
    recalls, ranks, times = [], [], []
    leaked: set[str] = set()
    stale: set[str] = set()
    leaking = staling = 0
    for case in mine:
        start = clock()
        found = run(conn, AUDIENCES[audience], case.question, k)
        times.append((clock() - start) * 1000)
        recalls.append(recall_at_k(found, case.relevant, k))
        ranks.append(reciprocal_rank(found, case.relevant))
        bad = {p for p in found if p not in allowed}
        old = {p for p in found if words.get(p) != SOURCE.get(p)}
        leaking += bool(bad)
        staling += bool(old)
        leaked |= bad
        stale |= old
    n = len(mine)
    return Scores(
        audience=audience,
        cases=n,
        recall_at_k=sum(recalls) / n if n else 0.0,
        mrr=sum(ranks) / n if n else 0.0,
        leak_rate=leaking / n if n else 0.0,
        leaked=tuple(sorted(leaked)),
        stale_rate=staling / n if n else 0.0,
        stale=tuple(sorted(stale)),
        p95_ms=p95(times),
    )


def gate_failures(report: Sequence[Scores]) -> list[str]:
    """What stops the council signing off, audience by audience in the order given:

    - "<audience>: leak rate <rate>, it must be 0, leaked <paragraphs joined by ", ">";
    - "<audience>: stale rate <rate>, it must be 0, stale <paragraphs joined by ", ">";
    - "<audience>: recall@5 <recall> is below the agreed <target>" (TARGETS);
    every number written by `shown`, a leak or stale rate as one that must be at most 0 (`shown(rate, "at_most")`)
    and recall@5 and its target as ones that must be at least it, and compared as it is, never rounded first;
    - "<audience>: no cases" for an audience with none, because a number from no questions proves nothing.
    Latency has no gate here: PGlite's timings are not production numbers.
    """
    failures: list[str] = []
    for scores in report:
        if scores.cases == 0:
            failures.append(f"{scores.audience}: no cases")
            continue
        if scores.leak_rate > 0:
            failures.append(
                f"{scores.audience}: leak rate {shown(scores.leak_rate, 'at_most')}, it must be 0, "
                f"leaked {', '.join(scores.leaked)}"
            )
        if scores.stale_rate > 0:
            failures.append(
                f"{scores.audience}: stale rate {shown(scores.stale_rate, 'at_most')}, it must be 0, "
                f"stale {', '.join(scores.stale)}"
            )
        target = TARGETS[scores.audience]
        if scores.recall_at_k < target:
            failures.append(
                f"{scores.audience}: recall@5 {shown(scores.recall_at_k)} is below the agreed {shown(target)}"
            )
    return failures


if __name__ == "__main__":
    cases = load_golden()
    with pglite() as url, fresh_schema(url) as conn:
        create_index(conn)
        report = [scores_for(conn, cases, audience) for audience in AUDIENCES]
    for scores in report:
        # shown(), not round(): a rate of 1 in 2,001 must never print as 0.
        print({k: shown(v) if isinstance(v, float) else v for k, v in scores.model_dump().items()})
    print("Gates:", gate_failures(report) or "all passed")
    print("Times are PGlite's: they show the shape, not production numbers (step 1.1).")
