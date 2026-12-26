"""Crediting a fight's souls and heroes to the events of the second they happen in."""

import math

from model_fixtures import even_state
from scipy.special import logit
from swing_fixtures import fitted_model

from deadlock_winprob.attribution import RESPAWNS, fight_causes, fight_points
from deadlock_winprob.model import LOG_RATIO_LIMIT, model_inputs, swap_features

MODEL = fitted_model()


def state(t_s: int, worth0: float, worth1: float, **changes: int) -> dict:
    f = even_state(t_s)
    f["net_worth_diff"] = worth0 - worth1
    f["net_worth_ratio"] = worth0 / worth1
    for name, delta in changes.items():
        f[name] += delta
    return {"t_s": t_s, "features": f}


def raw_logit(features: dict) -> float:
    return float(logit(MODEL.raw_rows([features])[0]))


def fight(steps: list[tuple[float, float, dict]], start: int = 1500) -> list[dict]:
    """Rows one second apart: each step gives both team worths and the feature changes so far."""
    return [state(start + i, w0, w1, **changes) for i, (w0, w1, changes) in enumerate(steps)]


def adds_up(rows: list[dict], grouped: dict) -> bool:
    return math.isclose(
        sum(grouped.values()), raw_logit(rows[-1]["features"]) - raw_logit(rows[0]["features"]), abs_tol=1e-9
    )


def test_souls_that_land_with_kills_go_to_team_fight():
    rows = fight(
        [
            (60_000, 59_000, {}),
            (61_000, 59_000, {"kill_diff": 1, "heroes_alive_1": -1}),
            (62_000, 59_000, {"kill_diff": 2, "heroes_alive_1": -2}),
        ]
    )

    grouped = fight_causes(MODEL, rows)

    assert adds_up(rows, grouped)
    assert grouped["Team fight"] > 0
    assert math.isclose(grouped["Soul lead"], 0.0, abs_tol=1e-6)  # the model rounds log ratios to 1e-9


def test_a_buildings_bounty_goes_to_the_building_and_farm_stays_soul_lead():
    rows = fight(
        [
            (60_000, 59_000, {}),
            (60_500, 59_000, {}),
            (64_300, 59_000, {"walkers_0": 1}),
        ]
    )

    grouped = fight_causes(MODEL, rows)
    plain_walker = fight_causes(MODEL, [rows[0], state(1502, 60_000, 59_000, walkers_0=1)])

    assert adds_up(rows, grouped)
    assert grouped["Walker"] > plain_walker["Walker"] > 0
    assert grouped["Soul lead"] > 0  # the 500 of farm


def test_a_respawn_is_not_a_team_fight():
    rows = fight([(60_000, 59_000, {"heroes_alive_1": -1}), (60_000, 59_000, {})])

    grouped = fight_causes(MODEL, rows)

    assert adds_up(rows, grouped)
    assert grouped["Team fight"] == 0
    assert grouped[RESPAWNS] < 0  # Team1 got a hero back


def test_points_add_up_to_the_probability_change():
    rows = fight([(60_000, 59_000, {}), (63_000, 59_000, {"kill_diff": 2, "heroes_alive_1": -2, "guardians_0": 1})])
    for r in rows:
        r["p_team0"] = MODEL.predict(r["features"])

    points = fight_points(MODEL, rows)

    assert math.isclose(sum(points.values()), 100 * (rows[-1]["p_team0"] - rows[0]["p_team0"]), abs_tol=1e-9)


def test_swapping_teams_mirrors_the_credited_causes():
    rows = fight(
        [
            (60_000, 59_000, {}),
            (61_000, 59_200, {"kill_diff": 1, "heroes_alive_1": -1}),
            (64_800, 59_400, {"kill_diff": 1, "heroes_alive_1": -1, "walkers_0": 1}),
            (64_900, 59_500, {"kill_diff": 1}),
        ]
    )
    mirrored = [{"t_s": r["t_s"], "features": swap_features(r["features"])} for r in rows]

    grouped, flipped = fight_causes(MODEL, rows), fight_causes(MODEL, mirrored)

    for cause, value in grouped.items():
        assert math.isclose(flipped[cause], -value, abs_tol=1e-9), cause


def test_a_building_a_team_took_never_counts_against_it():
    rows = fight(
        [
            (60_000, 59_000, {}),
            (61_500, 59_000, {"guardians_0": 1}),
            (61_500, 60_000, {"guardians_0": 1, "kill_diff": -1, "heroes_alive_0": -1}),
        ]
    )

    grouped = fight_causes(MODEL, rows)

    assert grouped["Guardian"] > 0


def test_souls_a_team_loses_with_its_own_hero_go_to_team_fight_not_soul_lead():
    rows = fight(
        [
            (60_000, 59_000, {}),
            (61_000, 58_500, {"kill_diff": 1, "heroes_alive_1": -1}),
        ]
    )

    grouped = fight_causes(MODEL, rows)

    assert adds_up(rows, grouped)
    assert grouped["Team fight"] > 0
    assert math.isclose(grouped["Soul lead"], 0.0, abs_tol=1e-6)


def with_totals(row: dict, worth0: float, worth1: float) -> dict:
    return {**row, "totals": {"souls": [worth0, worth1], "kills": [0, 0]}}


def test_a_fight_from_level_souls_still_credits_its_souls_to_its_events():
    first = with_totals(state(1500, 30_000, 30_000), 30_000, 30_000)
    second = with_totals(state(1501, 33_000, 30_000, kill_diff=2, heroes_alive_1=-2), 33_000, 30_000)

    grouped = fight_causes(MODEL, [first, second])

    assert first["features"]["net_worth_ratio"] == 1
    assert adds_up([first, second], grouped)
    assert math.isclose(grouped["Soul lead"], 0.0, abs_tol=1e-6)
    assert grouped["Team fight"] > 0


def test_a_change_the_model_clips_is_not_split_and_its_souls_stay_put():
    rows = fight([(9_000, 1_000, {}), (10_000, 1_000, {"kill_diff": 1, "heroes_alive_1": -1})], start=300)

    grouped = fight_causes(MODEL, rows)

    assert [model_inputs(r["features"])["log_net_worth_ratio"] for r in rows] == [LOG_RATIO_LIMIT, LOG_RATIO_LIMIT]
    assert adds_up(rows, grouped)
    assert math.isclose(grouped["Soul lead"], 0.0, abs_tol=1e-9)


def with_rift(row: dict, secured_s: int, souls: list[int]) -> dict:
    return {**row, "rifts": [{"appeared_s": secured_s - 60, "secured_s": secured_s, "secured_by": 1, "souls": souls}]}


def test_a_rifts_souls_go_to_rift_over_the_seconds_they_land_in_and_farm_stays_soul_lead():
    rows = fight(
        [
            (60_000, 59_000, {}),
            (60_000, 60_878, {}),  # the rift is secured: 1,878 of its 2,814 souls land
            (60_000, 61_937, {}),  # 936 more, then 123 of farm
            (60_000, 62_100, {}),  # farm
        ]
    )
    rows = [rows[0], *(with_rift(r, 1501, [0, 2814]) for r in rows[1:])]

    grouped = fight_causes(MODEL, rows)
    without = fight_causes(MODEL, [{k: v for k, v in r.items() if k != "rifts"} for r in rows])

    assert adds_up(rows, grouped)
    assert grouped["Rift"] < 0  # it helps Team1
    assert math.isclose(grouped["Rift"] + grouped["Soul lead"], without["Soul lead"], abs_tol=1e-9)
    assert math.isclose(grouped["Rift"] / without["Soul lead"], 2814 / 3100, rel_tol=0.02)


def test_rift_souls_never_take_a_kills_souls_after_they_have_landed():
    rows = fight(
        [
            (60_000, 59_000, {}),
            (60_000, 59_500, {}),  # the rift's 500 souls land
            (60_000, 60_500, {"kill_diff": -1, "heroes_alive_0": -1}),
        ]
    )
    rows = [rows[0], *(with_rift(r, 1501, [0, 500]) for r in rows[1:])]

    grouped = fight_causes(MODEL, rows)

    assert adds_up(rows, grouped)
    assert grouped["Team fight"] < 0 and grouped["Rift"] < 0
    assert math.isclose(grouped["Soul lead"], 0.0, abs_tol=1e-6)
