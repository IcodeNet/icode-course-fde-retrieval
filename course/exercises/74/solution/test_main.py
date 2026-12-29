"""Tests for step 7.3. The council's index in PGlite (search_store.py, conftest.py) and golden.json; no network, no
key."""

import pytest
from golden import load_golden
from search import create_index

from main import DEFAULT, RULE, SETTINGS, Measured, Setting, choose, confirm, measure, split, tune


@pytest.fixture
def db(conn):
    create_index(conn)
    return conn


FIELDS = {"recall": "recall_at_k", "mrr": "mrr"}


def m(pool=20, rrf_k=60, depth=10, recall=0.9, mrr=0.9, leaks=0):
    return Measured(setting=Setting(pool=pool, rrf_k=rrf_k, depth=depth), recall_at_k=recall, mrr=mrr, leaks=leaks)


# choose: the first half of the rule.


def test_the_highest_recall_is_chosen():
    assert choose([m(depth=10, recall=0.8), m(depth=3, recall=0.9)]) == Setting(pool=20, rrf_k=60, depth=3)


def test_equal_recall_is_decided_by_mrr():
    assert choose([m(depth=0, mrr=0.8), m(depth=10, mrr=0.95)]).depth == 10


def test_then_the_smallest_depth():
    assert choose([m(depth=10), m(depth=3), m(depth=0, pool=20)]).depth == 0


def test_then_the_smallest_pool():
    assert choose([m(pool=20, depth=3), m(pool=3, depth=3)]).pool == 3


def test_a_smaller_depth_wins_over_a_smaller_pool():
    # Each reranked paragraph costs a pass of the model: the depth is the bigger cost, so it decides first.
    assert choose([m(pool=3, depth=10), m(pool=20, depth=3)]) == Setting(pool=20, rrf_k=60, depth=3)


def test_then_the_fusion_constant_nearest_60():
    assert choose([m(rrf_k=1), m(rrf_k=60), m(rrf_k=100)]).rrf_k == 60
    assert choose([m(rrf_k=1), m(rrf_k=100)]).rrf_k == 100


def test_a_setting_that_leaks_is_never_chosen_however_well_it_scores():
    assert choose([m(depth=0, recall=1.0, mrr=1.0, leaks=1), m(depth=10, recall=0.5)]).depth == 10


def test_when_every_setting_leaks_nothing_is_chosen():
    with pytest.raises(ValueError, match="every setting leaks"):
        choose([m(leaks=2), m(depth=3, leaks=1)])


# confirm: the second half, on the held-out split.


def test_a_choice_no_worse_than_the_default_is_confirmed():
    assert confirm(m(depth=0, recall=0.9, mrr=0.9), m(recall=0.9, mrr=0.9)) is True


def test_a_choice_worse_in_recall_is_not():
    assert confirm(m(depth=0, recall=0.868, mrr=0.99), m(recall=1.0, mrr=0.974)) is False


def test_a_choice_worse_in_mrr_is_not():
    assert confirm(m(depth=0, recall=1.0, mrr=0.939), m(recall=1.0, mrr=0.974)) is False


def test_a_choice_that_leaks_on_the_held_out_split_is_not():
    assert confirm(m(depth=0, recall=1.0, mrr=1.0, leaks=1), m(recall=0.5, mrr=0.5)) is False


# tune: the rule, applied once.


def test_the_settings_and_the_rule_were_written_first():
    assert len(SETTINGS) == 18 and DEFAULT in SETTINGS
    assert "held-out split" in RULE


def test_on_the_councils_set_the_cheapest_tie_is_chosen_and_the_held_out_split_rejects_it(db):
    # On the tuning split every setting scores the same; the rule takes the cheapest. The held-out split shows it
    # finds less, so the default stays.
    decision = tune(db, load_golden())
    assert decision.chosen == Setting(pool=1, rrf_k=60, depth=0)
    assert (decision.tuning.recall_at_k, decision.tuning.mrr) == (approx(0.833), approx(0.857))
    assert (decision.held_out.recall_at_k, decision.held_out.mrr) == (approx(0.868), approx(0.895))
    assert (decision.default_held_out.recall_at_k, decision.default_held_out.mrr) == (1.0, approx(0.974))
    assert decision.confirmed is False
    assert decision.kept == DEFAULT


def test_a_confirmed_choice_is_kept(db):
    choices = [Setting(pool=3, rrf_k=60, depth=10), DEFAULT]
    decision = tune(db, load_golden(), choices)
    assert decision.chosen == Setting(pool=3, rrf_k=60, depth=10)
    assert decision.confirmed is True and decision.kept == decision.chosen


def test_the_held_out_split_is_measured_only_after_the_choice(db, monkeypatch):
    import main

    tuning, held_out = split(load_golden())
    seen = []
    real = main.measure

    def spy(conn, cases, setting):
        seen.append(("held out" if list(cases) == held_out else "tuning", setting))
        return real(conn, cases, setting)

    monkeypatch.setattr(main, "measure", spy)
    tune(db, load_golden())
    places = [where for where, _ in seen]
    assert places == ["tuning"] * 18 + ["held out", "held out"]
    assert {s for where, s in seen if where == "held out"} == {Setting(pool=1, rrf_k=60, depth=0), DEFAULT}


def test_measure_scores_like_step_7_2(db):
    measured = measure(db, [c for c in load_golden() if c.audience == "resident"], DEFAULT)
    assert (measured.recall_at_k, measured.mrr, measured.leaks) == (approx(0.944), approx(0.944), 0)


def approx(value):
    # The means are unrounded; the lesson quotes them to 3 decimal places.
    return pytest.approx(value, abs=5e-4)


def test_a_setting_that_misses_one_case_in_2001_is_not_confirmed():
    # The default finds everything on the held-out half; the chosen setting misses one case of 2,001. Rounded to
    # 3 places both would be 1.0, and the worse setting would be kept.
    assert confirm(m(depth=0, recall=2000 / 2001, mrr=1.0), m(recall=1.0, mrr=1.0)) is False


def test_choose_tells_apart_settings_that_differ_beyond_3_decimal_places():
    better, worse = m(pool=3, recall=1.0), m(pool=1, recall=2000 / 2001)
    assert choose([worse, better]) == better.setting


def test_measure_keeps_the_means_unrounded(db, monkeypatch):
    import main

    case = load_golden()[0]
    cases = [case.model_copy(update={"id": f"X{n:04d}"}) for n in range(2001)]
    calls = []

    def one_miss(conn, groups, question, k, pool, rrf_k, depth):
        calls.append(question)
        return [] if len(calls) == 1 else list(case.relevant)

    monkeypatch.setattr(main, "search", one_miss)
    measured = measure(db, cases, DEFAULT)
    assert measured.recall_at_k == 2000 / 2001
    assert measured.mrr == 2000 / 2001


def test_a_setting_whose_mrr_is_lower_by_one_case_in_2001_is_not_confirmed():
    assert confirm(m(depth=0, recall=1.0, mrr=2000 / 2001), m(recall=1.0, mrr=1.0)) is False


@pytest.mark.parametrize("measure_", ["recall", "mrr"])
def test_a_default_that_would_round_down_still_counts_unrounded(measure_):
    # The default's 0.9994 would round to 0.999, under the chosen setting's 0.9991; unrounded, the chosen is worse.
    chosen, default = m(depth=0, recall=1.0, mrr=1.0), m(recall=1.0, mrr=1.0)
    chosen, default = (
        chosen.model_copy(update={FIELDS[measure_]: 0.9991}),
        default.model_copy(update={FIELDS[measure_]: 0.9994}),
    )
    assert confirm(chosen, default) is False


def test_choose_tells_apart_mrr_beyond_3_decimal_places():
    # The cheaper pool would win a tie; its MRR is lower by one case in 2,001, so it is not a tie.
    cheaper, better = m(pool=1, recall=1.0, mrr=2000 / 2001), m(pool=3, recall=1.0, mrr=1.0)
    assert choose([cheaper, better]) == better.setting
