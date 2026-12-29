"""Step 7.1: a golden set per audience. Questions the council's residents, officers and policy team ask, each judged
for the paragraphs that answer it, checked before anything is measured with them, and split once into a set for
tuning and a set held back.

Run it with `python main.py`: it checks golden.json against the index and prints the counts and the split.
"""

import hashlib
from collections.abc import Sequence

from database import Connection, fresh_schema, pglite
from golden import Case, load_golden
from search import AUDIENCES, create_index, indexed_text, visible


def golden_problems(conn: Connection, cases: Sequence[Case]) -> list[str]:
    """Everything wrong with a golden set, case by case in the order given:

    - "<id> is used twice" for each case whose id an earlier case has;
    - "<id> asks the same question as <first id>" when an earlier case of the same audience has the same question,
      compared in lower case with runs of spaces made one;
    - "<id> has no relevant paragraph";
    - "<id>: <paragraph> is not in the index" for a relevant paragraph the index does not hold;
    - "<id>: the <audience> audience may not see <paragraph>" for one the audience may not see (search.visible with the
      audience's groups): a resident's expected answer must be public, or the golden set rewards a leak.
    """
    raise NotImplementedError("Not implemented: golden_problems")


def counts(cases: Sequence[Case]) -> dict[str, int]:
    """How many cases each audience has, for every audience in search.AUDIENCES, 0 included, in that order."""
    raise NotImplementedError("Not implemented: counts")


def split(cases: Sequence[Case]) -> tuple[list[Case], list[Case]]:
    """The tuning set and the held-out set, fixed once and never chosen by looking at scores.

    Within each audience, in the order of search.AUDIENCES, the cases are sorted by the SHA-256 of their id (as
    hexadecimal text); the first half, rounded up, goes to tuning and the rest is held out. Each set keeps that order.
    The same cases give the same split, whatever order they come in.
    """
    raise NotImplementedError("Not implemented: split")


if __name__ == "__main__":
    cases = load_golden()
    with pglite() as url, fresh_schema(url) as conn:
        create_index(conn)
        problems = golden_problems(conn, cases)
    print("Problems:", problems or "none")
    print("Cases per audience:", counts(cases))
    tuning, held_out = split(cases)
    print("Tuning:", [c.id for c in tuning])
    print("Held out:", [c.id for c in held_out])
