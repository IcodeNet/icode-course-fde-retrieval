"""The shape of every step: shared tests and given files, starters that say "Not implemented", module blocks and
recaps, sizes, invented data, and no secrets."""

import ast
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXERCISES = ROOT / "course" / "exercises"
HANDS_ON = sorted(path.name for path in EXERCISES.iterdir() if (path / "problem" / "test_main.py").exists())
# Each file in a step stays under this size, so the workshop's editor and the engine's checks handle it.
MAX_FILE_BYTES = 100_000
# Text that looks like a real key or a connection string with a password: Anthropic keys start "sk-ant-", OpenAI keys
# "sk-" and then a long run of letters and digits; a PostgreSQL URL carries a password after "user:".
# The two placeholders a lesson or test may write instead, "<password>" and "not-a-real-password", are allowed.
KEY_PATTERN = re.compile(
    r"sk-(?:ant-|proj-)?[A-Za-z0-9_-]{24,}|postgres(?:ql)?://[^\s:/@]+:(?!<password>@|not-a-real-password@)[^\s@]+@"
)


def course():
    return json.loads((ROOT / "course" / "course.json").read_text(encoding="utf-8"))


def listed_steps():
    return [step for module in course()["modules"] for exercise in module["exercises"] for step in exercise["steps"]]


def lab(step):
    return json.loads((EXERCISES / step / "lab.json").read_text(encoding="utf-8"))


def test_every_listed_step_that_is_not_a_recap_has_tests():
    recaps = [step for step in listed_steps() if lab(step).get("isRecap")]
    assert sorted(set(listed_steps()) - set(recaps)) == HANDS_ON


def test_each_module_owns_its_block_of_ids_and_ends_with_its_recap():
    # Only written modules are listed, as in course 2. Each has steps M0 to M9 in order, with its recap at M9.
    for number, module in enumerate(course()["modules"]):
        assert module["title"].startswith(f"Module {number} · "), module["title"]
        steps = [step for exercise in module["exercises"] for step in exercise["steps"]]
        assert steps, module["title"]
        assert all(step[0] == str(number) for step in steps), module["title"]
        assert steps == sorted(steps) and steps[-1] == f"{number}9", module["title"]
        assert lab(steps[-1]).get("isRecap") is True


@pytest.mark.parametrize("step", HANDS_ON)
def test_problem_and_solution_share_their_tests_and_given_files(step):
    problem, solution = EXERCISES / step / "problem", EXERCISES / step / "solution"
    assert sorted(path.name for path in problem.iterdir() if path.is_file()) == sorted(
        path.name for path in solution.iterdir() if path.is_file()
    )
    for path in problem.iterdir():
        if path.is_file() and path.name != "main.py":
            assert path.read_bytes() == (solution / path.name).read_bytes(), f"{step}: {path.name}"


@pytest.mark.parametrize("step", HANDS_ON)
def test_every_starter_function_says_not_implemented(step):
    source = (EXERCISES / step / "problem" / "main.py").read_text(encoding="utf-8")
    names = re.findall(r'raise NotImplementedError\("Not implemented: (\w+)"\)', source)
    assert names
    for name in names:
        assert re.search(rf"def {name}[\[(]", source), name  # a generic function has [T] before its arguments


# The functions the learner writes in each step. Every other function in a starter is given, the same as the solution's.
LEARNER_FUNCTIONS = {
    "01": ["may_see", "visible", "explain"],
    "02": ["audit_run", "audit", "summary"],
    "10": ["safe_dsn", "server_report", "readiness", "skip_reason"],
    "12": ["passages_migration", "apply_migrations"],
    "14": ["load_version", "load_batch"],
    "16": ["store_embeddings", "nearest", "missing_embeddings"],
    "18": ["create_hnsw_index", "apply_setting", "search", "recall"],
    "20": ["may_see_function", "groups_of", "visible_documents", "unknown_groups"],
    "22": ["search", "count_results", "leaks"],
    "24": ["rls_migration", "as_person", "rls_problems"],
    "26": ["groups_from_token", "reset_connection", "search_request"],
    "28": ["cache_key", "suggest_titles", "results_for", "log_record"],
    "30": ["snapshot", "changes_since", "contract_problems"],
    "32": ["get_json", "access_from_permissions", "sync"],
    "34": ["paper_access", "agenda_text", "documents_from_export", "exemptions_ending"],
    "36": ["pdf_blocks", "docx_blocks", "anchor_passages"],
    "38": ["sniff_type", "file_problem", "personal_data", "mark_instructions", "verdict"],
    "40": ["body_hash", "plan_version", "store_version"],
    "42": ["coalesce", "narrows", "steps_for", "apply_changes"],
    "44": ["enqueue", "claim", "finish", "fail", "release_stale"],
    "46": ["active_model", "coverage_counts", "backfill", "switch_model", "retire_model"],
    "48": ["lag_per_source", "change_lag", "waiting_urgent", "alerts"],
    "50": ["text_search_migration", "query_terms", "text_search"],
    "52": ["fuse", "hybrid_search", "explain"],
    "54": ["rerank", "recorded_scorer", "search_and_rerank"],
    "60": ["parse_reply", "quote_problems", "answer_question"],
    "62": ["superseded_citations", "source_line", "respond"],
    "64": ["public_link", "staff_link", "link_for"],
    "70": ["golden_problems", "counts", "split"],
    "72": ["recall_at_k", "reciprocal_rank", "scores_for", "gate_failures"],
    "74": ["choose", "confirm", "tune"],
    "80": ["criteria_problems", "verdicts", "sign_off"],
    "82": ["bearer_token", "search_as", "create_app"],
    "84": ["apply_page", "sync", "freshness_alerts"],
    "86": ["retrieve", "answer_problems", "respond"],
    "88": ["record", "measure", "handover_note"],
}


def test_every_hands_on_step_names_its_learner_functions():
    assert sorted(LEARNER_FUNCTIONS) == HANDS_ON


@pytest.mark.parametrize("step", HANDS_ON)
def test_each_learner_function_in_the_starter_only_raises_not_implemented(step):
    tree = ast.parse((EXERCISES / step / "problem" / "main.py").read_text(encoding="utf-8"))
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    for name in LEARNER_FUNCTIONS[step]:
        body = functions[name].body
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
            body = body[1:]  # the docstring
        assert len(body) == 1 and ast.unparse(body[0]) == f"raise NotImplementedError('Not implemented: {name}')", (
            f"{step}: {name}"
        )


@pytest.mark.parametrize("step", HANDS_ON)
def test_the_starter_and_solution_differ_only_in_the_learner_functions(step):
    def given(variant):
        tree = ast.parse((EXERCISES / step / variant / "main.py").read_text(encoding="utf-8"))
        return [ast.dump(node) for node in tree.body if getattr(node, "name", None) not in LEARNER_FUNCTIONS[step]]

    assert given("problem") == given("solution")


def test_every_file_in_a_step_is_under_the_size_limit():
    for path in EXERCISES.rglob("*"):
        if path.is_file() and not any(part.startswith((".", "__")) for part in path.relative_to(EXERCISES).parts):
            assert path.stat().st_size < MAX_FILE_BYTES, path.relative_to(ROOT)


def test_no_file_holds_something_that_looks_like_a_real_key():
    for folder in ("course/exercises", "docs", "tests"):
        for path in (ROOT / folder).rglob("*"):
            if path.is_file() and path.suffix in {".py", ".json", ".md", ".ini", ".toml"}:
                assert not KEY_PATTERN.search(path.read_text(encoding="utf-8")), path.relative_to(ROOT)


def test_the_key_pattern_finds_a_password_in_a_connection_string():
    # Built in two parts, so that this file does not hold one itself.
    assert KEY_PATTERN.search("postgresql://search:" + "fake-" + "secret@db.acme.example/council")
    assert not KEY_PATTERN.search("postgresql://postgres@127.0.0.1:5432/postgres")
    assert not KEY_PATTERN.search("postgresql://search:<password>@db.acme.example/council")


@pytest.mark.parametrize(
    "path",
    sorted(p for p in EXERCISES.glob("*/problem/*.json") if p.name != "lab.json"),
    ids=lambda p: p.parent.parent.name,
)
def test_every_data_file_says_it_is_invented(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    assert "Invented" in data.get("_about", ""), path.relative_to(ROOT)


def test_every_customer_in_the_data_is_an_acme():
    # The council is invented, with an acme- name; no real council is named in any step's data.
    for path in EXERCISES.glob("*/problem/*.json"):
        text = path.read_text(encoding="utf-8")
        for name in re.findall(r"\b([A-Z][a-z]+(?: [A-Z][a-z]+)*) (?:District|Borough|County|City) Council\b", text):
            assert name.startswith("Acme"), f"{path.relative_to(ROOT)}: {name}"


def test_every_database_step_has_the_same_given_database_files():
    # One fact, one place: database.py and conftest.py are the same in every step that uses the database, and
    # connector.py, the contract of Module 3, store.py, the index of Module 4, search_store.py, the index of
    # Module 5, and library.py and brief.py, the council's library and criteria in Module 8, are the same in every step
    # that has them.
    for name in (
        "database.py",
        "conftest.py",
        "council.py",
        "connector.py",
        "store.py",
        "search_store.py",
        "answers.py",
        "replies.json",
        "search.py",
        "golden.py",
        "golden.json",
        "library.py",
        "library.json",
        "brief.py",
        "criteria.json",
    ):
        copies = {path.read_bytes() for path in EXERCISES.glob(f"*/*/{name}")}
        assert len(copies) <= 1, name


def test_step_4_5_reads_step_4_3s_own_queue():
    # Step 4.5's urgent-job alerts read the jobs table, so it is step 4.3's table exactly, not a copy of some columns.
    def queue(step):
        text = (EXERCISES / step / "solution" / "main.py").read_text(encoding="utf-8")
        found = re.search(r"CREATE TABLE jobs \(.*?CREATE UNIQUE INDEX one_waiting_job [^;]*;", text, re.S)
        assert found is not None, step
        return found.group(0)

    assert queue("48") == queue("44")


def test_the_capstones_criteria_and_library_name_the_same_audiences():
    # brief.py lists who the numbers are for; library.py lists the groups each signs in with. They must agree.
    brief = (EXERCISES / "88" / "solution" / "brief.py").read_text(encoding="utf-8")
    library = (EXERCISES / "88" / "solution" / "library.py").read_text(encoding="utf-8")
    audiences = ast.literal_eval(re.search(r"^AUDIENCES = (\(.*?\))$", brief, re.M).group(1))
    groups = re.search(r"^AUDIENCES: dict\[str, list\[str\]\] = (\{.*?^\})$", library, re.M | re.S).group(1)
    assert list(ast.literal_eval(groups)) == list(audiences)
