"""Given: the council's success criteria, the same in every step of Module 8 that has them. Nothing to write here.

criteria.json holds what acme-council and the team agreed before the build: for each number, who it is for, whether
it must be at least or at most its target, and why, in the council's own words. The council and its criteria are
invented for the course.

The numbers, and the step that teaches each:

- `recall_at_5`: the share of the judged paragraphs found among the first 5 results (step 7.2);
- `mrr`: the mean reciprocal rank, 1 divided by the place of the first right paragraph, averaged (step 7.2);
- `leak_rate` and `stale_rate`: the share of questions whose results hold a paragraph the person may not see, or
  words the store has since changed (step 7.2): gates of zero;
- `p95_ms`: the time that 95 in every 100 searches stay within, in milliseconds, on the full server (step 7.2);
- `freshness_minutes`: how long ago the store synced least recently was last synced (step 4.5).
"""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

HERE = Path(__file__).resolve().parent
Metric = Literal["recall_at_5", "mrr", "leak_rate", "stale_rate", "p95_ms", "freshness_minutes"]
# The people the numbers are reported for. "all" is the whole service, for the numbers that are not per person.
AUDIENCES = ("resident", "officer", "councillor")
PER_AUDIENCE = ("recall_at_5", "mrr", "leak_rate", "stale_rate")
SCORES = ("recall_at_5", "mrr")
GATES = ("leak_rate", "stale_rate")
SERVICE_WIDE = ("p95_ms", "freshness_minutes")


class Criterion(BaseModel):
    """One agreed number: `metric` for `audience` must be at least, or at most, `target`, for the reason in `why`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    metric: Metric
    audience: Literal["resident", "officer", "councillor", "all"]
    comparison: Literal["at_least", "at_most"]
    target: float
    why: str = Field(min_length=1)

    @property
    def key(self) -> str:
        """How the criterion is named in a report: "<metric>/<audience>", such as "leak_rate/resident"."""
        return f"{self.metric}/{self.audience}"


class Verdict(BaseModel):
    """What was measured for one criterion, and whether it is met. `measured` is None when nothing was measured."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    criterion: Criterion
    measured: float | None
    status: Literal["met", "missed", "not measured"]


def load_criteria(path: Path = HERE / "criteria.json") -> list[Criterion]:
    """The criteria of a criteria file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return [Criterion.model_validate(criterion) for criterion in data["criteria"]]
