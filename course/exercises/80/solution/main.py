"""Step 8.1: the council's brief and its success criteria, written as numbers before the build.

A criterion the team cannot measure, or one that trades a leak against a score, is not a criterion. This step checks
the agreed criteria, compares what was measured with them, and writes the one line that says whether the council can
sign. Run it with `python main.py`: it checks criteria.json and shows the sign-off for one set of measurements.
"""

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

from brief import (
    AUDIENCES,
    GATES,
    PER_AUDIENCE,
    SCORES,
    SERVICE_WIDE,
    Criterion,
    Verdict,
    load_criteria,
)

READY = "Ready to sign: all {n} criteria are met."
NOT_READY = "Not ready to sign:"
NO_CRITERIA = "Not ready to sign: no criteria were agreed."
WORDS = {"at_least": "at least", "at_most": "at most"}


def number(value: float, comparison: str = "at_least") -> str:
    """A number as a report writes it, as step 7.2's `shown` does: 0.85, 500, 0. Up to 6 significant figures.
    Figures after the sixth are cut off in the direction away from the pass, never towards it: down for a number that
    must be at least its target, so 0.8499999 is written 0.849999, never the 0.85 it is below; up for one that must
    be at most its target (`comparison` "at_most"), so 500.0009 is written 500.001, never the 500 it is above. Never
    in powers of ten, so 0.00000499998 is not 4.99998e-06. Given."""
    if value == 0 or not math.isfinite(value):
        return f"{value:g}"
    exact = Decimal(repr(value))
    away_from_the_pass = ROUND_CEILING if comparison == "at_most" else ROUND_FLOOR
    cut = exact.quantize(Decimal(1).scaleb(exact.adjusted() - 5), rounding=away_from_the_pass)
    text = f"{cut:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def criteria_problems(criteria: Sequence[Criterion]) -> list[str]:
    """What makes the agreed criteria unfit to sign against, as sentences, in this order:

    1. For each criterion, in the order given, at most one problem, the first that applies:
       - a per-audience metric (PER_AUDIENCE) for "all", or a service-wide one (SERVICE_WIDE) for one audience:
         "<key>: <metric> is agreed per audience" or "<key>: <metric> is agreed for the whole service";
       - a gate (GATES) that is not at most 0: "<key>: a gate is at most 0";
       - a score (SCORES) that is not at least a target above 0 and at most 1:
         "<key>: a score is at least a target above 0 and at most 1";
       - a service-wide time that is not at most a target above 0: "<key>: a time is at most a target above 0".
    2. Each key agreed more than once, once, in the order of its second appearance: "<key>: agreed more than once".
    3. Each criterion missing, per audience in AUDIENCES then metric in PER_AUDIENCE order, then each service-wide
       metric for "all": "<metric>/<audience>: no criterion".
    """
    problems: list[str] = []
    for c in criteria:
        if c.metric in PER_AUDIENCE and c.audience == "all":
            problems.append(f"{c.key}: {c.metric} is agreed per audience")
        elif c.metric in SERVICE_WIDE and c.audience != "all":
            problems.append(f"{c.key}: {c.metric} is agreed for the whole service")
        elif c.metric in GATES and (c.comparison != "at_most" or c.target != 0):
            problems.append(f"{c.key}: a gate is at most 0")
        elif c.metric in SCORES and (c.comparison != "at_least" or not 0 < c.target <= 1):
            problems.append(f"{c.key}: a score is at least a target above 0 and at most 1")
        elif c.metric in SERVICE_WIDE and (c.comparison != "at_most" or c.target <= 0):
            problems.append(f"{c.key}: a time is at most a target above 0")
    seen: Counter[str] = Counter()
    for c in criteria:
        seen[c.key] += 1
        if seen[c.key] == 2:
            problems.append(f"{c.key}: agreed more than once")
    keys = set(seen)
    expected = [f"{m}/{a}" for a in AUDIENCES for m in PER_AUDIENCE] + [f"{m}/all" for m in SERVICE_WIDE]
    problems += [f"{key}: no criterion" for key in expected if key not in keys]
    return problems


def verdicts(criteria: Sequence[Criterion], measured: Mapping[str, float | None]) -> list[Verdict]:
    """One verdict per criterion, in the order given. `measured` maps a criterion's key to its number.

    A key that is missing, or None, is "not measured": never met, because an unmeasured number proves nothing. Otherwise
    "met" when the number is at least (or at most) the target, the target itself included, and "missed" when not.
    """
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
    """The sign-off line, and what stops it.

    - No verdicts at all: NO_CRITERIA.
    - Every verdict met, and no `criteria_problems` in the verdicts' criteria: READY with the number of criteria.
    - Otherwise NOT_READY, then "- " and each of the criteria's problems, in criteria_problems' order (a sign-off
      against criteria that cannot be signed against is never ready, however well the numbers do), then one line per
      verdict that is not met, in the order given:
      "- <key>: measured <number>, agreed <at least|at most> <target>" for a missed one, and
      "- <key>: not measured, agreed <at least|at most> <target>" for one not measured; numbers written by `number`,
      a measured one in the direction of its criterion (`number(measured, comparison)`), so a miss never reads as met.
    """
    if not report:
        return NO_CRITERIA
    lines = [f"- {problem}" for problem in criteria_problems([v.criterion for v in report])]
    for v in report:
        agreed = f"agreed {WORDS[v.criterion.comparison]} {number(v.criterion.target)}"
        if v.status == "missed" and v.measured is not None:
            lines.append(f"- {v.criterion.key}: measured {number(v.measured, v.criterion.comparison)}, {agreed}")
        elif v.status == "not measured":
            lines.append(f"- {v.criterion.key}: not measured, {agreed}")
    if not lines:
        return READY.format(n=len(report))
    return "\n".join([NOT_READY, *lines])


if __name__ == "__main__":
    criteria = load_criteria()
    print("Problems with the criteria:", criteria_problems(criteria) or "none")
    # One set of measurements, as step 8.5 makes them on PGlite: latency is not measured there.
    measured: dict[str, float | None] = {
        f"{m}/{a}": 1.0 if m in SCORES else 0.0 for m in PER_AUDIENCE for a in AUDIENCES
    }
    measured["freshness_minutes/all"] = 12
    print(sign_off(verdicts(criteria, measured)))
