"""Exact split of a swing's logit change into causes (brief tests 2 and 3)."""

import math

import pytest
from scipy.special import logit

from deadlock_winprob.attribution import CAUSES, cause_points, causes, split_logit
from deadlock_winprob.model import swap_features
from model_fixtures import even_state
from swing_fixtures import fitted_model, with_change

MODEL = fitted_model()
OBJECTIVES = ("guardians", "walkers", "barrack_bosses", "shrines", "patrons", "mid_boss_claims", "mid_boss_kills")


def raw_logit(features: dict) -> float:
    return float(logit(MODEL.raw_rows([features])[0]))


def a_fight(t0: int = 1180, t1: int = 1210) -> tuple[dict, dict]:
    before = even_state(t0)
    after = with_change(even_state(t1), kill_diff=3, net_worth_diff=4000, heroes_alive_1=-3, walkers_0=1, mid_boss_claims_0=1, mid_boss_kills_0=1)
    after["since_mid_boss_claim_s_0"] = 5
    after["net_worth_ratio"] = (after["net_worth_diff"] / 2 + 27_000) / (27_000 - after["net_worth_diff"] / 2)
    return before, after


def test_the_terms_and_the_time_term_add_up_to_the_logit_change():
    before, after = a_fight()

    terms = split_logit(MODEL, before, after)

    assert "time" in terms
    assert math.isclose(sum(terms.values()), raw_logit(after) - raw_logit(before), abs_tol=1e-9)


def test_the_causes_add_up_to_the_same_change():
    before, after = a_fight()

    grouped = causes(MODEL, before, after)

    assert set(grouped) <= set(CAUSES)
    assert math.isclose(sum(grouped.values()), raw_logit(after) - raw_logit(before), abs_tol=1e-9)


def test_with_no_change_but_time_everything_is_the_time_term():
    before, after = even_state(1200), with_change(even_state(1200), kill_diff=2)
    later = dict(after, t_s=1500)

    terms = split_logit(MODEL, after, later)

    assert all(value == 0 for name, value in terms.items() if name != "time")
    assert math.isclose(terms["time"], raw_logit(later) - raw_logit(after), abs_tol=1e-9)


@pytest.mark.parametrize("objective", OBJECTIVES)
def test_an_objective_gained_never_counts_against_the_team_that_gained_it(objective):
    state = even_state(1500)

    for_team0 = causes(MODEL, state, with_change(state, **{f"{objective}_0": 1}))
    for_team1 = causes(MODEL, state, with_change(state, **{f"{objective}_1": 1}))

    assert all(value >= 0 for value in for_team0.values())
    assert all(value <= 0 for value in for_team1.values())


def test_points_add_up_to_the_probability_change_and_keep_the_signs():
    before, after = a_fight()
    p0, p1 = MODEL.predict(before), MODEL.predict(after)

    points = cause_points(MODEL, before, after)
    grouped = causes(MODEL, before, after)

    assert math.isclose(sum(points.values()), 100 * (p1 - p0), abs_tol=1e-9)
    assert all(math.copysign(1, points[c]) == math.copysign(1, grouped[c]) for c in grouped if grouped[c] != 0)


def test_swapping_teams_mirrors_every_cause():
    before, after = a_fight()

    grouped = causes(MODEL, before, after)
    mirrored = causes(MODEL, swap_features(before), swap_features(after))

    assert set(grouped) == set(mirrored)
    for cause, value in grouped.items():
        assert math.isclose(mirrored[cause], -value, abs_tol=1e-12)
