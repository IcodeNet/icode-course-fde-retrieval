"""Each lesson's tests catch the mistakes a learner is likely to make.

Every case copies a step's solution, plants one bug in its main.py, runs the step's own tests on the copy and expects
them to fail. A planted bug that the tests do not catch is a gap in the specification.
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

EXERCISES = Path(__file__).resolve().parents[1] / "course" / "exercises"
# A line of pytest's report for a test that failed on its own check (an assert, pytest.fail or pytest.raises), not
# on an exception from the code: "E   assert ...", "E   AssertionError: ..." or "E   Failed: ...".
CAUGHT = re.compile(r"^E\s+(assert\b|AssertionError\b|Failed:)", re.MULTILINE)
# Bugs that the tests catch only by the exception the bug lets out. It stays empty: a step's test checks the outcome.
ONLY_CRASH: set[tuple[str, str]] = set()

# (step, what the bug is, text in the solution's main.py, the text that replaces it)
PLANTED = [
    (
        "01",
        "a public audience is read case-blind",
        'if document.audience == "public":\n        return True',
        'if document.audience.lower() == "public":\n        return True',
    ),
    (
        "01",
        "an unknown audience lets everyone in",
        "        return bool(person.groups & document.allowed)\n    return False",
        "        return bool(person.groups & document.allowed)\n    return True",
    ),
    (
        "01",
        "being an officer opens a restricted document",
        "return bool(person.groups & document.allowed)",
        "return bool(person.groups & (document.allowed | {OFFICERS}))",
    ),
    (
        "01",
        "an empty allowed list lets everyone in",
        "return bool(person.groups & document.allowed)",
        "return not document.allowed or bool(person.groups & document.allowed)",
    ),
    (
        "01",
        "groups are compared case-blind",
        "return OFFICERS in person.groups",
        "return OFFICERS in {group.lower() for group in person.groups}",
    ),
    (
        "01",
        "visible changes the order",
        "return [document for document in documents if may_see(person, document)]",
        "return sorted((d for d in documents if may_see(person, d)), key=lambda d: d.id)",
    ),
    (
        "01",
        "explain quotes the title",
        'return f"{who} may see {what}: it is public."',
        'return f"{who} may see {what} ({document.title}): it is public."',
    ),
    (
        "01",
        "explain lists the groups unsorted",
        "{', '.join(sorted(document.allowed))}",
        "{', '.join(document.allowed)}",
    ),
    (
        "02",
        "only the results are checked, not the citations",
        "hits: list[Result | Citation] = [*run.results, *run.citations]",
        "hits: list[Result | Citation] = [*run.results]",
    ),
    (
        "02",
        "leaks are checked in the top k only",
        "hits: list[Result | Citation] = [*run.results, *run.citations]",
        "hits: list[Result | Citation] = [*run.results[:k], *run.citations]",
    ),
    (
        "02",
        "a document outside the catalogue is skipped",
        'add("leak", hit.document, f"{hit.document} is not in the catalogue, so nobody may see it")\n',
        "pass\n",
    ),
    (
        "02",
        "a superseded version is not stale",
        "elif hit.version != entry.current:",
        "elif hit.version > entry.current:",
    ),
    ("02", "a withdrawn document is not stale", 'add("stale", entry.id, f"{entry.id} is withdrawn at source")', "pass"),
    (
        "02",
        "an expected document the asker may not see is missed",
        "if entry is not None and may_see(asker, entry) and expected not in top:",
        "if entry is not None and expected not in top:",
    ),
    (
        "02",
        "missed ignores k",
        "top = {result.document for result in run.results[:k]}",
        "top = {result.document for result in run.results}",
    ),
    (
        "02",
        "the quote is compared without normalising",
        "if not quote or quote not in normalise(paragraph.text):",
        "if not quote or citation.quote not in paragraph.text:",
    ),
    (
        "02",
        "the quote is compared case-blind",
        "if not quote or quote not in normalise(paragraph.text):",
        "if not quote or quote.lower() not in normalise(paragraph.text).lower():",
    ),
    (
        "02",
        "an empty quote is supported",
        "if not quote or quote not in normalise(paragraph.text):",
        "if quote not in normalise(paragraph.text):",
    ),
    (
        "02",
        "a missing anchor is not reported",
        'add("unsupported", entry.id, f"{where} has no paragraph {citation.anchor}")\n            continue',
        "continue",
    ),
    (
        "02",
        "the detail of a leak shows the title",
        'add("leak", entry.id, f"{asker.id} may not see {entry.id}")',
        'add("leak", entry.id, f"{asker.id} may not see {entry.id} ({entry.title})")',
    ),
    (
        "02",
        "findings are not sorted by kind",
        "key=lambda f: (KINDS.index(f.kind), f.document, f.detail)",
        "key=lambda f: (f.document, f.detail)",
    ),
    (
        "02",
        "an unknown asker is treated as a resident",
        'raise ValueError(f"{run.asker} is not one of the pilot\'s people")',
        "people[run.asker] = Person(id=run.asker)",
    ),
    ("02", "the summary leaves out zeros", "for kind, n in counts.items()]", "for kind, n in counts.items() if n]"),
    ("02", "the summary says 1 findings", "finding{'' if n == 1 else 's'}", "findings"),
]


@pytest.mark.parametrize(("step", "bug", "old", "new"), PLANTED, ids=[f"{step}: {bug}" for step, bug, _, _ in PLANTED])
def test_the_steps_tests_catch_the_planted_bug(step, bug, old, new, tmp_path):
    copy = tmp_path / step
    shutil.copytree(EXERCISES / step / "solution", copy, ignore=shutil.ignore_patterns("__pycache__", ".*"))
    source = (copy / "main.py").read_text(encoding="utf-8")
    assert source.count(old) == 1, f"the text to replace is not in the solution once: {old!r}"
    (copy / "main.py").write_text(source.replace(old, new), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short"],
        cwd=copy,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert result.returncode == 1, f"{step}: the tests pass with the bug '{bug}':\n{result.stdout[-2000:]}"
    # Caught means a test's own check failed: an assertion, or pytest.fail and pytest.raises. A test that only
    # crashes on the bug proves nothing about the specification.
    if (step, bug) not in ONLY_CRASH:
        assert CAUGHT.search(result.stdout), f"{step}: the bug '{bug}' only crashes the tests:\n{result.stdout[-2000:]}"


def test_the_list_of_bugs_caught_only_by_a_crash_is_empty():
    assert ONLY_CRASH == set()
