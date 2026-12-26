"""Each team's heroes and respawn wait, from training, live and through the model."""

import dataclasses

import numpy as np
import pytest
from live_fixtures import entity, hero_killed, pawn, stream
from match_fixtures import make_match
from model_fixtures import even_state, synthetic_rows
from scipy.special import logit

from deadlock_winprob.attribution import RESPAWNS, fight_causes, split_logit
from deadlock_winprob.features import (
    NO_HERO,
    RESPAWN_S_BY_MINUTE,
    GameState,
    PlayerState,
    TeamState,
    expected_respawn_s,
    features,
)
from deadlock_winprob.live_state import timeline
from deadlock_winprob.model import Model, fit_and_select, hero_signs, model_inputs, swap_features, train
from deadlock_winprob.respawn_table import fit_deaths, respawn_table
from deadlock_winprob.train_model import train_and_evaluate
from deadlock_winprob.training_data import game_state_at

T = 540


# Feature values from a fixture match, by hand.


def test_heroes_are_listed_per_team_in_increasing_order():
    f = features(game_state_at(make_match(), T))

    # make_match gives slot s the hero s + 10.
    assert [f[f"hero{k}_0"] for k in range(1, 7)] == [11, 12, 13, 14, 15, 16]
    assert [f[f"hero{k}_1"] for k in range(1, 7)] == [17, 18, 19, 20, 21, 22]


def test_respawn_wait_adds_up_the_table_wait_of_each_dead_hero():
    f = features(game_state_at(make_match(), T))

    # Slot 2 died at 530 (minute 8: 15 s), back at 545. Slot 3 respawned at 540. Slot 8 died at 540
    # (minute 9: 17 s), back at 557.
    assert f["respawn_wait_s_0"] == 545 - T
    assert f["respawn_wait_s_1"] == 557 - T


def test_the_respawn_table_is_read_by_minute_of_death_and_stops_at_its_last_value():
    assert expected_respawn_s(0) == 8
    assert expected_respawn_s(600) == 600 + 19
    assert expected_respawn_s(659) == 659 + 19
    assert expected_respawn_s(5000) == 5000 + RESPAWN_S_BY_MINUTE[-1]
    assert list(RESPAWN_S_BY_MINUTE) == sorted(RESPAWN_S_BY_MINUTE)


def test_a_team_without_player_details_has_unknown_heroes_and_no_wait():
    side = TeamState(18150, 12, 5, 1, 0, 0, 0, 0, 1, 500)
    f = features(GameState(T, side, side))

    assert all(f[f"hero{k}_{team}"] == NO_HERO for k in range(1, 7) for team in (0, 1))
    assert f["respawn_wait_s_0"] == f["respawn_wait_s_1"] == 0
    assert hero_signs(f) == {}
    assert model_inputs(f)["respawn_wait_diff_100s"] == 0


# Team swap.


def team_with(heroes: list[int], died: list[int | None]) -> TeamState:
    players = tuple(PlayerState(hero_id=h, died_s=d) for h, d in zip(heroes, died))
    return TeamState(20_000, 8, sum(d is None for d in died), 1, 1, 0, 0, 0, 0, None, players=players)


A = team_with([1, 2, 3, 4, 5, 6], [None, None, 1180, None, None, None])
B = team_with([7, 8, 9, 10, 11, 12], [None, 1150, None, 1190, None, None])


def test_swapping_teams_swaps_heroes_and_respawn_wait():
    assert swap_features(features(GameState(1200, A, B))) == features(GameState(1200, B, A))


def rows_with_heroes(n_matches: int, seed: int, first_match_id: int = 1) -> list[dict]:
    """synthetic_rows with a random line-up and respawn wait per row."""
    rng = np.random.default_rng(seed)
    rows = synthetic_rows(n_matches, seed, first_match_id)
    lineups = {}
    for r in rows:
        if r["match_id"] not in lineups:
            heroes = rng.permutation(np.arange(1, 21))[:12].tolist()
            lineups[r["match_id"]] = (sorted(heroes[:6]), sorted(heroes[6:]))
        team0, team1 = lineups[r["match_id"]]
        for k in range(6):
            r[f"hero{k + 1}_0"], r[f"hero{k + 1}_1"] = team0[k], team1[k]
        r["respawn_wait_s_0"] = int(rng.integers(0, 60))
        r["respawn_wait_s_1"] = int(rng.integers(0, 60))
    return rows


@pytest.fixture(scope="module")
def hero_model():
    return train(rows_with_heroes(300, seed=1), "logistic")


def test_probabilities_stay_symmetric_with_heroes(hero_model):
    for t_s in (300, 1200, 2400):
        f = features(GameState(t_s, A, B))
        assert abs(hero_model.predict(f) + hero_model.predict(swap_features(f)) - 1) <= 1e-9


def test_a_hero_not_seen_in_training_changes_nothing(hero_model):
    f = features(GameState(1200, A, B))
    unseen = {**f, "hero1_0": 999}

    assert 999 not in hero_model.fitted["heroes"]
    assert hero_model.predict(unseen) == pytest.approx(hero_model.predict({**f, "hero1_0": NO_HERO}), abs=1e-12)


def test_more_own_respawn_wait_never_raises_the_probability(hero_model):
    for t_s in (300, 1200, 2400):
        f = features(GameState(t_s, A, B))
        longer = {**f, "respawn_wait_s_0": f["respawn_wait_s_0"] + 60}
        assert hero_model.predict(longer) <= hero_model.predict(f)


# The cause split stays exact with hero weights, whose part only moves with time.


def test_the_cause_split_adds_up_to_the_logit_change_with_heroes(hero_model):
    before = features(GameState(1200, A, B))
    after = features(GameState(1500, dataclasses.replace(A, guardians=2), B))
    terms = split_logit(hero_model, before, after)
    change = logit(hero_model.raw_rows([after])[0]) - logit(hero_model.raw_rows([before])[0])

    assert sum(terms.values()) == pytest.approx(change, abs=1e-9)
    assert all(terms[name] == 0 for name in terms if name.startswith("hero_"))


# Live gives the same heroes and respawn wait as training for the same deaths.


def controller_of(game_time: float, index: int, team: int, pawn_field: int) -> object:
    """A controller whose pawn field is not its pawn's index, as in recorded match 157312094."""
    return entity(
        "player_controller",
        "update",
        game_time,
        index,
        team=team,
        hero_id=index,
        kills=0,
        net_worth=1000,
        pawn=pawn_field,
    )


def test_live_fills_heroes_and_the_death_time_of_dead_heroes():
    # Controller i plays hero i and pawn 100 + i plays hero i; the pawn fields point elsewhere.
    changes = {
        0.25: [controller_of(0.25, i, 2 if i <= 6 else 3, pawn_field=3600 + i) for i in range(1, 13)],
        30.5: [pawn(30.5, 101, 2, health=0), hero_killed(30.5, victim=101, attacker=107, victim_team=2)],
        36.0: [pawn(36.0, 101, 2, health=800)],
    }
    states = {s.t_s: s for s in timeline(stream(changes)) if isinstance(s, GameState)}

    at_32 = features(states[32])
    assert [at_32[f"hero{k}_0"] for k in range(1, 7)] == [1, 2, 3, 4, 5, 6]
    assert [at_32[f"hero{k}_1"] for k in range(1, 7)] == [7, 8, 9, 10, 11, 12]
    # Died in second 30, before 5 min: expected back at 38, as training would say for a death at 30.
    assert at_32["respawn_wait_s_0"] == expected_respawn_s(30) - 32 == 6
    assert features(states[36])["respawn_wait_s_0"] == 0  # back early: no wait once alive


def test_live_charges_a_death_to_one_player_when_a_hero_is_played_twice():
    # Private lobbies can field the same hero twice. Controllers 1 and 2 both play hero 5; only
    # pawn 101 (controller 1) dies, so only one wait counts.
    def owned_pawn(game_time: float, index: int, health: int) -> object:
        return entity(
            "player_pawn",
            "update",
            game_time,
            index,
            team=2,
            hero_id=5,
            health=health,
            max_health=800,
            controller=index - 100,
        )

    changes = {
        0.25: [
            entity("player_controller", "update", 0.25, i, team=2, hero_id=5, kills=0, net_worth=1000) for i in (1, 2)
        ]
        + [owned_pawn(0.25, 101, 800), owned_pawn(0.25, 102, 800)],
        30.5: [owned_pawn(30.5, 101, 0), hero_killed(30.5, victim=101, attacker=107, victim_team=2)],
    }
    states = {s.t_s: s for s in timeline(stream(changes)) if isinstance(s, GameState)}

    assert features(states[32])["respawn_wait_s_0"] == expected_respawn_s(30) - 32


def test_each_group_is_kept_on_its_own_validation_gain():
    # Hero 1 plays for the winner in 80% of matches; respawn wait is noise. Together they beat the game
    # state logistic, but respawn wait alone does not, so it is left out of the kept logistic.
    rng = np.random.default_rng(3)
    rows = rows_with_heroes(600, seed=1)
    hero_1_team = {}
    for r in rows:
        if r["match_id"] not in hero_1_team:
            winner = 0 if r["team0_won"] else 1
            hero_1_team[r["match_id"]] = winner if rng.random() < 0.8 else 1 - winner
        lineups = ([1, 21, 22, 23, 24, 25], [41, 42, 43, 44, 45, 46])
        team0, team1 = lineups if hero_1_team[r["match_id"]] == 0 else lineups[::-1]
        for k in range(6):
            r[f"hero{k + 1}_0"], r[f"hero{k + 1}_1"] = team0[k], team1[k]

    _, info = fit_and_select(rows)

    assert "respawn_wait_diff_100s" not in info["models"]["logistic"].fitted["inputs"]
    assert info["kept_groups"] == ["heroes"]
    assert 1 in info["models"]["logistic"].fitted["heroes"]


# Test and validation data never reach fitting.


def test_changing_test_labels_and_heroes_leaves_the_hero_model_unchanged():
    train_rows = rows_with_heroes(300, seed=1)
    test_rows = rows_with_heroes(100, seed=2, first_match_id=10_000)
    changed = [{**r, "team0_won": 1 - r["team0_won"], "hero1_0": 99} for r in test_rows]

    _, report = train_and_evaluate(train_rows, test_rows, n=10)
    _, report_changed = train_and_evaluate(train_rows, changed, n=10)

    for kind in ("game_state_logistic", "logistic"):
        assert report["models"][kind].fitted == report_changed["models"][kind].fitted
    assert 99 not in report["models"]["logistic"].fitted["heroes"]
    probe = features(GameState(1200, A, B))
    assert report["models"]["picked"].predict(probe) == report_changed["models"]["picked"].predict(probe)


def test_the_respawn_table_is_the_median_by_minute_of_death():
    deaths = [(0, 8), (30, 10), (59, 9), (60, 12), (61, 14), (125, 20), (190, 40), (4000, 44)]

    # Minute 0: median of 8, 10, 9. Minute 1: 12 and 14. Minute 2: 20. Minutes 3 and later count as 3.
    assert respawn_table(deaths, last_minute=3) == (9, 13, 20, 42)
    with pytest.raises(ValueError):
        respawn_table([(0, 8), (125, 20)], last_minute=2)


def test_the_respawn_table_uses_only_fit_match_deaths():
    train_rows = synthetic_rows(50, seed=1)
    ids = sorted({r["match_id"] for r in train_rows})  # synthetic match ids grow with start time
    fit_ids, valid_ids = ids[:40], ids[40:]  # validation is the newest 20% of train matches

    def players(valid_duration: int) -> list[dict]:
        return [
            {
                "match_id": m,
                "death_details.game_time_s": [60 * minute for minute in range(4)],
                "death_details.death_duration_s": [
                    10 + minute if m in fit_ids else valid_duration for minute in range(4)
                ],
            }
            for m in [*fit_ids, *valid_ids, *range(90_000, 90_050)]  # 90_000 on are not in train, like test
        ]

    table = respawn_table(fit_deaths(train_rows, players(500)), last_minute=3)

    assert table == respawn_table(fit_deaths(train_rows, players(1)), last_minute=3) == (10, 11, 12, 13)


def test_a_fight_credits_a_rising_respawn_wait_to_team_fight_and_a_falling_one_to_respawns(hero_model):
    # A model whose respawn wait weight is 1 at every knot.
    inputs = hero_model.fitted["inputs"]
    weights = np.array(hero_model.fitted["weights"]).reshape(len(inputs) + len(hero_model.fitted["heroes"]), -1)
    weights[inputs.index("respawn_wait_diff_100s")] = 1.0
    model = Model("logistic", {**hero_model.fitted, "weights": weights.ravel().tolist()})

    def row(t_s: int, wait0: int) -> dict:
        return {"t_s": t_s, "features": {**even_state(t_s), "respawn_wait_s_0": wait0, "respawn_wait_s_1": 0}}

    dies = fight_causes(model, [row(1500, 0), row(1501, 30)])
    waits = fight_causes(model, [row(1501, 30), row(1502, 29), row(1503, 28)])

    def raw(r: dict) -> float:
        return float(logit(model.raw_rows([r["features"]])[0]))

    assert dies["Team fight"] < 0 and dies[RESPAWNS] == 0
    assert waits[RESPAWNS] > 0 and waits["Team fight"] == pytest.approx(0, abs=1e-12)
    assert sum(waits.values()) == pytest.approx(raw(row(1503, 28)) - raw(row(1501, 30)), abs=1e-9)
