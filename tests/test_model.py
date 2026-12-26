import copy
import dataclasses
import math
from pathlib import Path

import duckdb
import pytest
from model_fixtures import synthetic_rows

from deadlock_winprob.features import GameState, TeamState, features
from deadlock_winprob.model import Model, fit_and_select, load, read_rows, save, swap_features, train
from deadlock_winprob.train_model import train_and_evaluate

TRAIN = synthetic_rows(400, seed=1)
TEST = synthetic_rows(100, seed=2, first_match_id=10_000)
PAIR_TOLERANCE = 1e-9


@pytest.fixture(scope="module")
def models() -> dict[str, Model]:
    """Each kind fitted on the fixture, plus the picked and calibrated model."""
    fitted = {kind: train(TRAIN, kind) for kind in ("net_worth_logistic", "logistic", "lightgbm")}
    fitted["picked"], _ = fit_and_select(TRAIN)
    return fitted


def team(**changes) -> TeamState:
    base = TeamState(
        net_worth=20_000,
        kills=8,
        heroes_alive=5,
        guardians=1,
        walkers=1,
        barrack_bosses=0,
        shrines=0,
        patrons=0,
        mid_boss_claims=0,
        last_mid_boss_claim_s=None,
    )
    return dataclasses.replace(base, **changes)


GRID = [
    (t_s, a, b)
    for t_s in (540, 1200, 1800, 2400)
    for a in (
        team(),
        team(net_worth=26_000, guardians=2, walkers=2),
        team(heroes_alive=2, mid_boss_claims=1, last_mid_boss_claim_s=t_s - 200),
    )
    for b in (team(), team(net_worth=15_000, guardians=0, walkers=0, heroes_alive=3))
]


def p_of(model: Model, t_s: int, a: TeamState, b: TeamState) -> float:
    return model.predict(features(GameState(t_s, a, b)))


def own_advantages(s: TeamState, t_s: int) -> list[TeamState]:
    """The same team with one thing better."""
    better = [
        dataclasses.replace(s, net_worth=s.net_worth + 2_000),
        dataclasses.replace(s, guardians=s.guardians + 1),
        dataclasses.replace(s, walkers=s.walkers + 1),
        dataclasses.replace(s, barrack_bosses=s.barrack_bosses + 1),
        dataclasses.replace(s, shrines=s.shrines + 1),
        dataclasses.replace(s, patrons=s.patrons + 1),
        dataclasses.replace(s, mid_boss_claims=s.mid_boss_claims + 1, last_mid_boss_claim_s=t_s),
    ]
    if s.heroes_alive < 6:
        better.append(dataclasses.replace(s, heroes_alive=s.heroes_alive + 1))
    return better


# Output in [0, 1], and p(x) + p(swap(x)) = 1.


@pytest.mark.parametrize("kind", ["net_worth_logistic", "logistic", "lightgbm", "picked"])
def test_predictions_are_probabilities_that_sum_to_one_across_teams(models, kind):
    model = models[kind]
    for t_s, a, b in GRID:
        p = p_of(model, t_s, a, b)
        swapped = p_of(model, t_s, b, a)
        assert 0.0 <= p <= 1.0
        assert abs(p + swapped - 1.0) <= PAIR_TOLERANCE


def test_swap_features_matches_the_feature_function_with_teams_exchanged():
    for t_s, a, b in GRID:
        assert swap_features(features(GameState(t_s, a, b))) == pytest.approx(features(GameState(t_s, b, a)))


def test_constant_model_predicts_one_half():
    model = train(TRAIN, "constant")

    assert all(model.predict(r) == 0.5 for r in TEST[:20])


# Monotonicity: own advantages never lower p, enemy advantages never raise it.


@pytest.mark.parametrize("kind", ["logistic", "lightgbm", "picked"])
def test_own_advantages_never_lower_team0_probability(models, kind):
    model = models[kind]
    for t_s, a, b in GRID:
        p = p_of(model, t_s, a, b)
        for better in own_advantages(a, t_s):
            assert p_of(model, t_s, better, b) >= p - PAIR_TOLERANCE, (t_s, a, better)
        for enemy_better in own_advantages(b, t_s):
            assert p_of(model, t_s, a, enemy_better) <= p + PAIR_TOLERANCE, (t_s, b, enemy_better)


# Test data never reaches fitting.


def test_changing_test_labels_leaves_the_model_unchanged():
    flipped = [{**r, "team0_won": 1 - r["team0_won"]} for r in TEST]

    model, report = train_and_evaluate(TRAIN, TEST)
    model_flipped, report_flipped = train_and_evaluate(TRAIN, flipped)

    for t_s, a, b in GRID:
        assert p_of(model, t_s, a, b) == p_of(model_flipped, t_s, a, b)
    assert report != report_flipped  # test labels are used, but only for scoring


def test_fit_and_select_never_sees_more_than_train(models):
    picked_again, _ = fit_and_select(copy.deepcopy(TRAIN))

    for t_s, a, b in GRID:
        assert p_of(models["picked"], t_s, a, b) == p_of(picked_again, t_s, a, b)


# Save then load gives identical predictions.


@pytest.mark.parametrize("kind", ["net_worth_logistic", "logistic", "lightgbm", "picked"])
def test_save_then_load_gives_identical_predictions(models, kind, tmp_path: Path):
    path = tmp_path / f"{kind}.model"

    save(models[kind], path)
    loaded = load(path)

    assert [loaded.predict(r) for r in TEST] == [models[kind].predict(r) for r in TEST]


# None values give the same prediction through the training path and through predict.


def rows_with_missing_values() -> list[dict]:
    rows = copy.deepcopy(TEST[:30])
    for i, r in enumerate(rows):
        if i % 3 == 0:
            r["net_worth_ratio"] = None
        r["since_mid_boss_claim_s_0"] = None if i % 2 else 120
        r["since_mid_boss_claim_s_1"] = None
    return rows


def column_type(column: str) -> str:
    if column == "start_time":
        return "TIMESTAMP"
    if column in ("match_id", "t_s", "team0_won"):
        return "BIGINT"
    return "DOUBLE"


def test_none_values_predict_the_same_through_parquet_and_predict(models, tmp_path: Path):
    rows = rows_with_missing_values()
    path = tmp_path / "rows.parquet"
    con = duckdb.connect()
    columns = list(rows[0])
    con.execute(f"CREATE TABLE t ({', '.join(f'{c} {column_type(c)}' for c in columns)})")
    con.executemany(f"INSERT INTO t VALUES ({', '.join(['?'] * len(columns))})", [list(r.values()) for r in rows])
    con.execute(f"COPY t TO '{path}' (FORMAT parquet)")

    read_back = read_rows(path)

    assert read_back[0]["net_worth_ratio"] is None
    assert read_back[1]["since_mid_boss_claim_s_0"] is None
    for kind in ("logistic", "lightgbm", "picked"):
        model = models[kind]
        through_table = model.predict_rows(read_back)
        through_predict = [model.predict(r) for r in rows]
        assert through_table == pytest.approx(through_predict, abs=1e-12)
        assert all(math.isfinite(p) for p in through_table)
