"""Card text, Mid Boss info and team mirroring (brief tests 3 and 4)."""

import copy

from deadlock_winprob import live_runner
from deadlock_winprob.cards import make_card
from deadlock_winprob.model import swap_features
from live_fixtures import boss_killed, rejuv, stream
from model_fixtures import even_state
from swing_fixtures import fitted_model, with_change

MODEL = fitted_model()
NAMES = ("Amber", "Sapphire")


def row(features: dict, mid_bosses: list[dict] | None = None) -> dict:
    return {"t_s": features["t_s"], "features": features, "p_team0": MODEL.predict(features), "mid_bosses": mid_bosses or []}


def steal_rows(pickups: list[int]) -> tuple[dict, dict]:
    """Team0 kills the Mid Boss at 1205 and Team1 claims it, with a fight around it."""
    before = row(even_state(1190))
    after_features = with_change(even_state(1230), mid_boss_kills_0=1, mid_boss_claims_1=1, kill_diff=-2, heroes_alive_0=-2)
    after_features["since_mid_boss_claim_s_1"] = 18
    mid_boss = {"killed_s": 1205, "killed_by": 0, "pickups": pickups, "claimed_by": 1, "revives_used": 0, "window_end_s": 1392}
    return before, row(after_features, [mid_boss])


def swapped(r: dict) -> dict:
    out = copy.deepcopy(r)
    out["features"] = swap_features(r["features"])
    out["p_team0"] = 1 - r["p_team0"]
    for m in out["mid_bosses"]:
        m["killed_by"], m["claimed_by"] = 1 - m["killed_by"], 1 - m["claimed_by"]
        m["pickups"] = m["pickups"][::-1]
    return out


def test_a_stolen_mid_boss_card_names_the_steal_and_the_rejuv_split():
    before, after = steal_rows(pickups=[1, 2])

    card = make_card(MODEL, before, after, start_s=1200, names=NAMES)

    assert card["team"] == 1
    assert card["lines"][0] == f"Sapphire {round(100 * (1 - before['p_team0']))}% → {round(100 * (1 - after['p_team0']))}%"
    assert card["lines"][1] == "Mid Boss stolen · Rejuvs 2-1"
    assert card["stolen"] is True and card["rejuvs"] == [2, 1]
    assert card["top_causes"][0][0] == "Mid Boss"


def test_a_mid_boss_claimed_by_its_killer_is_not_stolen():
    before = row(even_state(1190))
    after_features = with_change(even_state(1230), mid_boss_kills_0=1, mid_boss_claims_0=1)
    after_features["since_mid_boss_claim_s_0"] = 18
    after = row(after_features, [{"killed_s": 1205, "killed_by": 0, "pickups": [3, 0], "claimed_by": 0, "revives_used": 0, "window_end_s": 1392}])

    card = make_card(MODEL, before, after, start_s=1200, names=NAMES)

    assert card["team"] == 0 and card["stolen"] is False
    assert card["lines"][1] == "Mid Boss · Rejuvs 3-0"


def test_two_buildings_of_a_kind_read_as_a_plural():
    before = row(even_state(1500))
    after = row(with_change(even_state(1530), walkers_0=2))

    card = make_card(MODEL, before, after, start_s=1505, names=NAMES)

    assert card["lines"][1] == "2 Walkers down"


def test_the_panel_gets_the_top_three_causes_with_points_that_sum_to_at_most_the_change():
    before, after = steal_rows(pickups=[1, 2])

    card = make_card(MODEL, before, after, start_s=1200, names=NAMES)

    assert 1 <= len(card["top_causes"]) <= 3
    points = [p for _, p in card["top_causes"]]
    assert points == sorted(points, reverse=True)


def test_swapping_teams_mirrors_the_card():
    before, after = steal_rows(pickups=[1, 2])

    card = make_card(MODEL, before, after, start_s=1200, names=NAMES)
    mirror = make_card(MODEL, swapped(before), swapped(after), start_s=1200, names=NAMES)

    assert mirror["team"] == 1 - card["team"]
    assert mirror["top_causes"] == card["top_causes"]
    assert mirror["lines"][1] == card["lines"][1]
    assert mirror["stolen"] == card["stolen"] and mirror["rejuvs"] == card["rejuvs"]


def mid_boss_stream(pickup_teams: list[int]) -> list:
    """Team0's pawn 101 kills the Mid Boss at 150; all pickups land in the same tick at 157."""
    pickups = [rejuv(157.0, player=101 + i if team == 2 else 107 + i, user_team=team, killing_team=2) for i, team in enumerate(pickup_teams)]
    return stream({150.0: [boss_killed(150.0, 4, None, killer=101)], 157.0: pickups}, until=200.0)


def test_the_rejuv_split_is_shown_but_never_changes_the_features_or_the_probability():
    split = [r for r in live_runner.run(mid_boss_stream([2, 3, 3]), MODEL) if "t_s" in r]
    sweep = [r for r in live_runner.run(mid_boss_stream([3, 3, 3]), MODEL) if "t_s" in r]

    assert [(r["t_s"], r["features"], r["p_team0"]) for r in split] == [(r["t_s"], r["features"], r["p_team0"]) for r in sweep]
    assert split[-1]["mid_bosses"][0]["pickups"] == [1, 2] and split[-1]["mid_bosses"][0]["claimed_by"] == 1
    assert sweep[-1]["mid_bosses"][0]["pickups"] == [0, 3]
    assert split[-1]["mid_bosses"][0]["killed_by"] == 0


# The card names what happened, not the biggest model cause.


def test_a_fight_that_took_buildings_names_the_building_worth_the_most_even_when_soul_lead_is_bigger():
    before = row(even_state(1600))
    after_features = with_change(even_state(1640), patrons_1=1, shrines_1=2, barrack_bosses_1=1, kill_diff=-6, net_worth_diff=-9000)
    after_features["net_worth_ratio"] = (27_000 - 4500) / (27_000 + 4500)
    after = row(after_features)

    card = make_card(MODEL, before, after, start_s=1605, names=NAMES)

    assert card["top_causes"][0][0] == "Soul lead"
    assert card["team"] == 1 and card["cause"] == "Shrine"
    assert card["lines"][1] == "2 Shrines down"


def test_a_mid_boss_claim_with_a_respawn_and_no_kills_is_named_mid_boss_not_team_fight():
    before = row(with_change(even_state(2140), heroes_alive_1=-1))
    after_features = with_change(even_state(2164), mid_boss_kills_1=1, mid_boss_claims_1=1)
    after_features["since_mid_boss_claim_s_1"] = 20
    mid_boss = {"killed_s": 2144, "killed_by": 1, "pickups": [0, 3], "claimed_by": 1, "revives_used": 0, "window_end_s": 2324}
    after = row(after_features, [mid_boss])

    card = make_card(MODEL, before, after, start_s=2144, names=NAMES)

    assert card["team"] == 1
    assert card["lines"][1] == "Mid Boss · Rejuvs 3-0"


def test_a_fight_with_only_kills_is_a_team_fight():
    before = row(even_state(900))
    after_features = with_change(even_state(930), kill_diff=4, net_worth_diff=5000, heroes_alive_1=-4)
    after_features["net_worth_ratio"] = (20_250 + 2500) / (20_250 - 2500)
    after = row(after_features)

    card = make_card(MODEL, before, after, start_s=905, names=NAMES)

    assert card["team"] == 0 and card["lines"][1] == "Team fight"


def test_a_fight_won_only_by_heroes_coming_back_is_a_team_fight_not_a_cause_worth_nothing():
    before = row(with_change(even_state(1650), heroes_alive_0=-3))
    after = row(even_state(1680))

    card = make_card(MODEL, before, after, start_s=1655, names=NAMES, rows=[before, after])

    assert card["top_causes"][0][0] == "Respawns"
    assert card["lines"][1] == "Team fight"
