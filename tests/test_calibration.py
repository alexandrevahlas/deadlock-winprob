import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from deadlock_winprob.features import GameState, TeamState, features
from deadlock_winprob.model import (
    CLAIM_CAP_S,
    Model,
    calibrate,
    calibrated,
    cross_fitted_calibration,
    halves_by_match,
    load,
    model_inputs,
    save,
    swap_features,
    train,
)
from model_fixtures import even_state, synthetic_rows

TRAIN = synthetic_rows(300, seed=1)
VALIDATION = synthetic_rows(100, seed=2, first_match_id=5_000)
GRID = np.linspace(0, 1, 101)


@pytest.mark.parametrize(
    "calibrator",
    [
        {"method": "platt", "slope": 1.7},
        {"method": "isotonic", "x": [0.0, 0.3, 0.5, 0.9, 1.0], "y": [0.0, 0.1, 0.6, 0.95, 1.0]},
    ],
)
def test_calibrators_are_symmetric_and_never_decrease(calibrator):
    g = calibrated(calibrator, GRID)
    g_flipped = calibrated(calibrator, 1 - GRID)

    assert np.all(np.abs(g + g_flipped - 1) <= 1e-12)
    assert np.all(np.diff(g) >= -1e-12)
    assert np.all((g >= 0) & (g <= 1))


@pytest.mark.parametrize("method", ["platt", "isotonic"])
def test_calibrated_models_stay_symmetric_and_survive_save_and_load(method, tmp_path: Path):
    model = calibrate(train(TRAIN, "logistic"), VALIDATION, method)
    path = tmp_path / "model.json"

    save(model, path)
    loaded = load(path)

    for row in VALIDATION[:40]:
        swapped = {**row}
        for key in list(row):
            if key.endswith("_0"):
                swapped[key], swapped[key[:-2] + "_1"] = row[key[:-2] + "_1"], row[key]
        swapped["net_worth_diff"] = -row["net_worth_diff"]
        swapped["kill_diff"] = -row["kill_diff"]
        swapped["net_worth_ratio"] = 1 / row["net_worth_ratio"]
        assert abs(model.predict(row) + model.predict(swapped) - 1) <= 1e-9
        assert loaded.predict(row) == model.predict(row)


def test_never_claimed_counts_as_a_claim_at_the_cap():
    never = even_state(1800)
    long_ago = {**never, "since_mid_boss_claim_s_0": CLAIM_CAP_S + 500}
    at_cap = {**never, "since_mid_boss_claim_s_0": CLAIM_CAP_S}

    assert model_inputs(never)["claim_freshness_0"] == 0
    assert model_inputs(long_ago)["claim_freshness_0"] == 0
    assert model_inputs(at_cap)["claim_freshness_0"] == 0
    assert model_inputs({**never, "since_mid_boss_claim_s_0": 0})["claim_freshness_0"] == CLAIM_CAP_S


def test_nan_and_none_are_the_same_missing_value():
    state = even_state(1200)

    assert model_inputs({**state, "since_mid_boss_claim_s_1": float("nan")}) == model_inputs(state)
    assert model_inputs({**state, "net_worth_ratio": float("nan")}) == model_inputs({**state, "net_worth_ratio": None})


def _start_of_game(own_net_worth: int, enemy_net_worth: int) -> dict:
    team = TeamState(
        net_worth=0,
        kills=0,
        heroes_alive=6,
        guardians=0,
        walkers=0,
        barrack_bosses=0,
        shrines=0,
        patrons=0,
        mid_boss_claims=0,
        last_mid_boss_claim_s=None,
    )
    own = replace(team, net_worth=own_net_worth)
    enemy = replace(team, net_worth=enemy_net_worth)
    return features(GameState(60, own, enemy))


@pytest.mark.parametrize("kind", ["logistic", "lightgbm", "calibrated"])
def test_the_first_soul_of_a_team_never_moves_p_the_wrong_way(kind):
    model = calibrate(train(TRAIN, "logistic"), VALIDATION, "platt") if kind == "calibrated" else train(TRAIN, kind)

    assert model.predict(_start_of_game(1, 3000)) >= model.predict(_start_of_game(0, 3000))
    assert model.predict(_start_of_game(3000, 1)) <= model.predict(_start_of_game(3000, 0))
    assert model.predict(_start_of_game(1, 0)) >= model.predict(_start_of_game(0, 0))


def test_a_team_without_net_worth_swaps_exactly():
    for own, enemy in [(0, 3000), (3000, 0), (0, 0)]:
        state = _start_of_game(own, enemy)
        assert swap_features(state) == _start_of_game(enemy, own)
        assert model_inputs(swap_features(state))["log_net_worth_ratio"] == -model_inputs(state)["log_net_worth_ratio"]


def test_a_claim_reported_after_t_counts_as_a_claim_right_now():
    state = even_state(1500)

    for early in (-60, -600):
        assert model_inputs({**state, "since_mid_boss_claim_s_0": early}) == model_inputs(
            {**state, "since_mid_boss_claim_s_0": 0}
        )


def test_a_model_saved_with_other_time_knots_does_not_load(tmp_path: Path):
    path = tmp_path / "model.json"
    save(train(TRAIN, "logistic"), path)
    data = json.loads(path.read_text())
    data["knots_s"] = [k + 60 for k in data["knots_s"]]
    path.write_text(json.dumps(data))

    with pytest.raises(ValueError):
        load(path)


def test_validation_halves_keep_every_match_whole():
    first, second = halves_by_match(VALIDATION)
    first_ids = {r["match_id"] for r in first}
    second_ids = {r["match_id"] for r in second}

    assert first_ids.isdisjoint(second_ids)
    assert first_ids | second_ids == {r["match_id"] for r in VALIDATION}
    assert len(first) + len(second) == len(VALIDATION)
    assert abs(len(first_ids) - len(second_ids)) <= 1


def test_cross_fitted_calibration_is_used_only_when_it_helps_on_held_out_halves():
    method, held_out = cross_fitted_calibration(train(TRAIN, "constant"), VALIDATION)
    assert method is None
    assert set(held_out) == {"none", "platt", "isotonic"}

    honest = train(TRAIN, "logistic")
    overconfident = Model("logistic", {**honest.fitted, "weights": [4 * w for w in honest.fitted["weights"]]})
    method, held_out = cross_fitted_calibration(overconfident, VALIDATION)
    assert method in ("platt", "isotonic")
    assert held_out[method] < held_out["none"]
