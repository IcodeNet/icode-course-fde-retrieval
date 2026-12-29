"""Step 7.3: tuning by the numbers. The search's settings chosen by a rule written before any number is seen, on the
tuning split, and kept only if the held-out split confirms them.

Run it with `python main.py`: it measures every setting on the tuning split, applies the rule, and checks the choice
on the held-out split.
"""

import hashlib
from collections.abc import Sequence

from database import Connection, fresh_schema, pglite
from golden import Case, load_golden
from pydantic import BaseModel, ConfigDict
from search import AUDIENCES, DEPTH, POOL, RRF_K, create_index, search, visible

K = 5
# The rule, written and agreed before anything was measured. choose() and confirm() are this text in code.
RULE = (
    "Among the settings that leak nothing, take the highest recall@5 on the tuning split, then the highest MRR, then "
    "the cheapest (the smallest rerank depth, then the smallest pool), then the fusion constant nearest 60. Keep it "
    "only if, on the held-out split, it leaks nothing and is no worse than the default in recall@5 and in MRR; "
    "otherwise keep the default."
)


class Setting(BaseModel):
    """The settings of search.search that step 7.3 tunes."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    pool: int
    rrf_k: int
    depth: int


DEFAULT = Setting(pool=POOL, rrf_k=RRF_K, depth=DEPTH)
# Every setting tried: 3 pools x 2 fusion constants x 3 depths. Written before measuring, like the rule.
SETTINGS = [Setting(pool=p, rrf_k=r, depth=d) for p in (1, 3, 20) for r in (1, 60) for d in (0, 3, 10)]


class Measured(BaseModel):
    """How one setting did on a set of cases: mean recall@5 and MRR, and how many cases returned a paragraph their
    audience may not see. The means are unrounded: choose and confirm compare them as they are, so 0.9995 is never
    taken for 1.0. They are rounded only when printed."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    setting: Setting
    recall_at_k: float
    mrr: float
    leaks: int


class Decision(BaseModel):
    """What tuning chose, what it keeps, and the numbers behind both."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    chosen: Setting
    kept: Setting
    confirmed: bool
    tuning: Measured
    held_out: Measured
    default_held_out: Measured


def split(cases: Sequence[Case]) -> tuple[list[Case], list[Case]]:
    """Step 7.1's split, given: the tuning set and the held-out set, fixed once and never chosen by looking at scores.

    Within each audience, in the order of search.AUDIENCES, the cases are sorted by the SHA-256 of their id (as
    hexadecimal text); the first half, rounded up, goes to tuning and the rest is held out. Each set keeps that order.
    The same cases give the same split, whatever order they come in.
    """
    tuning: list[Case] = []
    held_out: list[Case] = []
    for audience in AUDIENCES:
        mine = sorted(
            (c for c in cases if c.audience == audience), key=lambda c: hashlib.sha256(c.id.encode()).hexdigest()
        )
        half = (len(mine) + 1) // 2
        tuning += mine[:half]
        held_out += mine[half:]
    return tuning, held_out


def measure(conn: Connection, cases: Sequence[Case], setting: Setting) -> Measured:
    """Search every case once with `setting` and its audience's groups, and score it as step 7.2 does. Given."""
    recall = rank = 0.0
    leaks = 0
    allowed = {audience: visible(conn, groups) for audience, groups in AUDIENCES.items()}
    for case in cases:
        found = search(conn, AUDIENCES[case.audience], case.question, K, setting.pool, setting.rrf_k, setting.depth)
        recall += sum(1 for p in case.relevant if p in found[:K]) / len(case.relevant)
        rank += next((1 / place for place, p in enumerate(found, start=1) if p in case.relevant), 0.0)
        leaks += any(p not in allowed[case.audience] for p in found)
    n = len(cases) or 1
    return Measured(setting=setting, recall_at_k=recall / n, mrr=rank / n, leaks=leaks)


def choose(measured: Sequence[Measured]) -> Setting:
    """The setting the first half of RULE picks: among those with no leaks, the highest recall_at_k, then the highest
    mrr, then the smallest depth, then the smallest pool, then the rrf_k nearest 60. ValueError("every setting leaks")
    when none is left."""
    clean = [m for m in measured if m.leaks == 0]
    if not clean:
        raise ValueError("every setting leaks")
    best = min(
        clean,
        key=lambda m: (-m.recall_at_k, -m.mrr, m.setting.depth, m.setting.pool, abs(m.setting.rrf_k - 60)),
    )
    return best.setting


def confirm(chosen: Measured, default: Measured) -> bool:
    """The second half of RULE, on the held-out split: True when `chosen` leaks nothing and is no worse than `default`
    in recall_at_k and in mrr."""
    return chosen.leaks == 0 and chosen.recall_at_k >= default.recall_at_k and chosen.mrr >= default.mrr


def tune(conn: Connection, cases: Sequence[Case], settings: Sequence[Setting] = SETTINGS) -> Decision:
    """Apply RULE: split the cases (split), measure every setting on the tuning set, choose one, then measure it and
    DEFAULT on the held-out set and confirm it. The held-out set is measured only for those two settings, after the
    choice, so that nothing on it can steer the choice. `kept` is the chosen setting when confirmed, else DEFAULT."""
    tuning, held_out = split(cases)
    on_tuning = [measure(conn, tuning, s) for s in settings]
    chosen = choose(on_tuning)
    chosen_held = measure(conn, held_out, chosen)
    default_held = measure(conn, held_out, DEFAULT)
    confirmed = confirm(chosen_held, default_held)
    return Decision(
        chosen=chosen,
        kept=chosen if confirmed else DEFAULT,
        confirmed=confirmed,
        tuning=next(m for m in on_tuning if m.setting == chosen),
        held_out=chosen_held,
        default_held_out=default_held,
    )


if __name__ == "__main__":
    print("Rule:", RULE)
    with pglite() as url, fresh_schema(url) as conn:
        create_index(conn)
        decision = tune(conn, load_golden())

    def scores(m: Measured) -> str:
        return f"recall@5 {m.recall_at_k:.3f}, MRR {m.mrr:.3f}, leaks {m.leaks}"

    print("Chosen on the tuning split:", decision.chosen.model_dump(), scores(decision.tuning))
    print("On the held-out split:", scores(decision.held_out))
    print("The default on the held-out split:", scores(decision.default_held_out))
    print(
        "Kept:",
        decision.kept.model_dump(),
        "(confirmed)" if decision.confirmed else "(not confirmed: the default stays)",
    )
