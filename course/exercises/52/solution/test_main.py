"""Tests for step 5.2. The council's index in PGlite (search_store.py, conftest.py), with the stand-in model; no
network, no key."""

import pytest

from main import RRF_K, Fused, create_index, explain, fuse, hybrid_search, text_ids, vector_ids

RESIDENT: list[str] = []
POLICY = ["officers", "team:policy"]
QUESTIONS = [
    "bin not emptied",
    "POL-WST-002",
    "how much is a residents permit",
    "garden waste collected",
    "crews could not reach a street",
    "charge for a second bin",
    # Several paragraphs match by their words, at different ranks: the order of the text branch counts.
    "garden or waste",
]


@pytest.fixture
def db(conn):
    create_index(conn)
    return conn


def ids(hits):
    return [f"{h.document}#{h.anchor}" for h in hits]


# fuse: reciprocal rank fusion, the reference.


def test_fuse_sums_one_over_k_plus_rank():
    assert fuse([["a", "b"], ["b", "c"]]) == [
        ("b", round(1 / 62 + 1 / 61, 9)),
        ("a", round(1 / 61, 9)),
        ("c", round(1 / 62, 9)),
    ]


def test_fuse_breaks_ties_by_id_and_takes_its_constant():
    assert [i for i, _ in fuse([["b"], ["a"]])] == ["a", "b"]
    assert fuse([["a"]], rrf_k=0) == [("a", 1.0)]


# hybrid_search: one query, the same answer as fusing the two branches.


@pytest.mark.parametrize("query", QUESTIONS)
@pytest.mark.parametrize("groups", [RESIDENT, POLICY])
def test_the_sql_fusion_matches_the_python_fusion(db, query, groups):
    expected = fuse([vector_ids(db, groups, query), text_ids(db, groups, query)])[:5]
    hits = hybrid_search(db, groups, query)
    assert [(f"{h.document}#{h.anchor}", h.score) for h in hits] == expected


def test_a_reference_number_comes_from_the_text_branch(db):
    assert hybrid_search(db, RESIDENT, "POL-WST-002") == [
        Fused(document="POL-WST-002", anchor="p1", score=round(1 / 61, 9), vector_rank=None, text_rank=1)
    ]


def test_a_question_in_other_words_comes_from_the_vector_branch(db):
    hits = hybrid_search(db, RESIDENT, "bin not emptied")
    assert ids(hits)[0] == "POL-WST-003#p1"
    assert hits[0].text_rank is None and hits[0].vector_rank == 1


def test_a_paragraph_both_branches_find_comes_first(db):
    hits = hybrid_search(db, RESIDENT, "garden waste collected")
    assert ids(hits)[0] == "POL-WST-002#p1"
    assert hits[0].vector_rank is not None and hits[0].text_rank is not None
    assert hits[0].score > max(h.score for h in hits[1:])


def test_neither_branch_brings_what_a_resident_may_not_see(db):
    for query in QUESTIONS + ["lone working diary", "emptying a second bin"]:
        found = ids(hybrid_search(db, RESIDENT, query, k=20))
        assert not any(i.startswith(("DRAFT-", "HR-")) for i in found), query


def test_the_policy_team_finds_its_draft_by_either_branch(db):
    hits = hybrid_search(db, POLICY, "charge for emptying a second bin")
    draft = [h for h in hits if h.document == "DRAFT-WST-005"]
    assert draft and draft[0].vector_rank is not None and draft[0].text_rank is not None


def test_the_pool_limits_each_branch(db):
    hits = hybrid_search(db, RESIDENT, "garden waste collected", k=20, pool=1)
    assert len(hits) <= 2
    assert all((h.vector_rank or 1) == 1 and (h.text_rank or 1) == 1 for h in hits)


def test_the_constant_changes_the_scores_not_the_ranks(db):
    a = hybrid_search(db, RESIDENT, "garden waste collected", rrf_k=RRF_K)
    b = hybrid_search(db, RESIDENT, "garden waste collected", rrf_k=10)
    assert [(h.vector_rank, h.text_rank) for h in a][:1] == [(h.vector_rank, h.text_rank) for h in b][:1]
    assert a[0].score < b[0].score


def test_k_limits_the_results(db):
    assert len(hybrid_search(db, RESIDENT, "garden waste collected", k=2)) == 2


@pytest.mark.parametrize("query", ["", "the and of"])
def test_nothing_to_search_finds_nothing(db, query):
    assert hybrid_search(db, RESIDENT, query) == []


# explain: why a paragraph is where it is.


def test_explain_names_both_ranks_and_the_score():
    hit = Fused(document="POL-WST-002", anchor="p1", score=0.032266, vector_rank=3, text_rank=1)
    assert explain(hit) == "POL-WST-002#p1: vector rank 3, text rank 1, score 0.032266"


def test_explain_says_none_for_a_branch_that_missed():
    hit = Fused(document="POL-WST-003", anchor="p1", score=1 / 61, vector_rank=1, text_rank=None)
    assert explain(hit) == "POL-WST-003#p1: vector rank 1, text rank none, score 0.016393"
    number = Fused(document="POL-WST-002", anchor="p1", score=1 / 61, vector_rank=None, text_rank=1)
    assert explain(number) == "POL-WST-002#p1: vector rank none, text rank 1, score 0.016393"


class CountingCursor:
    """A cursor of the connection, passed through, adding each statement it sends to its connection's count."""

    def __init__(self, cursor, counter):
        self.cursor = cursor
        self.counter = counter

    def execute(self, *args, **kwargs):
        self.counter.statements += 1
        self.cursor.execute(*args, **kwargs)
        return self

    def executemany(self, *args, **kwargs):
        self.counter.statements += 1
        self.cursor.executemany(*args, **kwargs)

    def stream(self, *args, **kwargs):
        self.counter.statements += 1
        return self.cursor.stream(*args, **kwargs)

    def copy(self, *args, **kwargs):
        self.counter.statements += 1
        return self.cursor.copy(*args, **kwargs)

    def __enter__(self):
        self.cursor.__enter__()
        return self

    # Special methods are looked up on the class, not through __getattr__, so iteration is passed on by hand.
    def __iter__(self):
        return iter(self.cursor)

    def __next__(self):
        return next(self.cursor)

    def __exit__(self, *exc):
        return self.cursor.__exit__(*exc)

    def __getattr__(self, name):
        return getattr(self.cursor, name)


class CountingConnection:
    """The connection, passed through, counting the SQL statements sent with its execute, or with a cursor's execute,
    executemany, stream or copy. The connection's own execute goes straight to psycopg, so no statement is counted
    twice.

    Its limits, named rather than closed: a cursor made directly (`psycopg.Cursor(conn)`) is not seen; two statements
    in one string count as one; and one statement that returns both branches' rows (a UNION ALL) and fuses them in
    Python counts as one query too: the tests check its results, not where the fusion runs. The lesson's one query
    fuses in SQL."""

    def __init__(self, conn):
        self.conn = conn
        self.statements = 0

    def execute(self, *args, **kwargs):
        self.statements += 1
        return self.conn.execute(*args, **kwargs)

    def cursor(self, *args, **kwargs):
        return CountingCursor(self.conn.cursor(*args, **kwargs), self)

    def __getattr__(self, name):
        return getattr(self.conn, name)


def test_the_counter_counts_a_cursor_once_per_statement(db):
    counting = CountingConnection(db)
    with counting.cursor() as cursor:
        assert cursor.execute("SELECT 1").fetchall() == [(1,)]
        assert list(cursor.stream("SELECT 3")) == [(3,)]
        assert list(cursor.execute("SELECT 4 UNION ALL SELECT 5")) == [(4,), (5,)]
    counting.execute("SELECT 2").fetchall()
    assert counting.statements == 4


@pytest.mark.parametrize("query", QUESTIONS)
def test_hybrid_search_is_one_sql_query(db, query):
    # One round trip and one snapshot: both searches and their fusion in a single statement, not two searches fused
    # in Python.
    counting = CountingConnection(db)
    hybrid_search(counting, POLICY, query, 5)
    assert counting.statements == 1


def test_fusion_orders_by_the_score_before_it_is_rounded():
    # With a very large constant, 1 / (k + 1) and 1 / (k + 2) round alike: the first-ranked id still comes first.
    assert [item for item, _ in fuse([["b", "a"]], rrf_k=10**9)] == ["b", "a"]
