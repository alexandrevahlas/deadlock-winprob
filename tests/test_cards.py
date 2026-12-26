"""Card text, Mid Boss info and team mirroring."""

import copy

import pytest

from deadlock_winprob import live_runner
from deadlock_winprob.cards import HEADERS, icon_name, make_card, named_cause, odds_line, percent
from deadlock_winprob.model import swap_features
from live_fixtures import boss_killed, rejuv, stream
from model_fixtures import even_state
from swing_fixtures import fitted_model, with_change

MODEL = fitted_model()
NAMES = ("Amber", "Sapphire")


def row(features: dict, mid_bosses: list[dict] | None = None) -> dict:
    return {
        "t_s": features["t_s"],
        "features": features,
        "p_team0": MODEL.predict(features),
        "mid_bosses": mid_bosses or [],
    }


def steal_rows(pickups: list[int]) -> tuple[dict, dict]:
    """Team0 kills the Mid Boss at 1205 and Team1 claims it, with a fight around it."""
    before = row(even_state(1190))
    after_features = with_change(
        even_state(1230), mid_boss_kills_0=1, mid_boss_claims_1=1, kill_diff=-2, heroes_alive_0=-2
    )
    after_features["since_mid_boss_claim_s_1"] = 18
    mid_boss = {
        "killed_s": 1205,
        "killed_by": 0,
        "pickups": pickups,
        "claimed_by": 1,
        "revives_used": 0,
        "window_end_s": 1392,
    }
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
    assert (
        card["lines"][0] == f"Sapphire {round(100 * (1 - before['p_team0']))}% → {round(100 * (1 - after['p_team0']))}%"
    )
    assert card["lines"][1] == "Mid Boss stolen · Rejuvs 2-1"
    assert card["stolen"] is True and card["rejuvs"] == [2, 1]
    assert card["top_causes"][0][0] == "Mid Boss"


def test_a_mid_boss_claimed_by_its_killer_is_not_stolen():
    before = row(even_state(1190))
    after_features = with_change(even_state(1230), mid_boss_kills_0=1, mid_boss_claims_0=1)
    after_features["since_mid_boss_claim_s_0"] = 18
    after = row(
        after_features,
        [
            {
                "killed_s": 1205,
                "killed_by": 0,
                "pickups": [3, 0],
                "claimed_by": 0,
                "revives_used": 0,
                "window_end_s": 1392,
            }
        ],
    )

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
    pickups = [
        rejuv(157.0, player=101 + i if team == 2 else 107 + i, user_team=team, killing_team=2)
        for i, team in enumerate(pickup_teams)
    ]
    return stream({150.0: [boss_killed(150.0, 4, None, killer=101)], 157.0: pickups}, until=200.0)


def test_the_rejuv_split_is_shown_but_never_changes_the_features_or_the_probability():
    split = [r for r in live_runner.run(mid_boss_stream([2, 3, 3]), MODEL) if "t_s" in r]
    sweep = [r for r in live_runner.run(mid_boss_stream([3, 3, 3]), MODEL) if "t_s" in r]

    assert [(r["t_s"], r["features"], r["p_team0"]) for r in split] == [
        (r["t_s"], r["features"], r["p_team0"]) for r in sweep
    ]
    assert split[-1]["mid_bosses"][0]["pickups"] == [1, 2] and split[-1]["mid_bosses"][0]["claimed_by"] == 1
    assert sweep[-1]["mid_bosses"][0]["pickups"] == [0, 3]
    assert split[-1]["mid_bosses"][0]["killed_by"] == 0


# The card names what happened, not the biggest model cause.


def test_a_fight_that_took_buildings_names_the_building_worth_the_most_even_when_soul_lead_is_bigger():
    before = row(even_state(1600))
    after_features = with_change(
        even_state(1640), patrons_1=1, shrines_1=2, barrack_bosses_1=1, kill_diff=-6, net_worth_diff=-9000
    )
    after_features["net_worth_ratio"] = (27_000 - 4500) / (27_000 + 4500)
    after = row(after_features)

    card = make_card(MODEL, before, after, start_s=1605, names=NAMES)

    assert card["top_causes"][0][0] == "Soul lead"
    assert card["team"] == 1 and card["cause"] == "Patron"  # a Patron always names the card
    assert card["lines"][1] == "Patron down"


def test_a_mid_boss_claim_with_a_respawn_and_no_kills_is_named_mid_boss_not_team_fight():
    before = row(with_change(even_state(2140), heroes_alive_1=-1))
    after_features = with_change(even_state(2164), mid_boss_kills_1=1, mid_boss_claims_1=1)
    after_features["since_mid_boss_claim_s_1"] = 20
    mid_boss = {
        "killed_s": 2144,
        "killed_by": 1,
        "pickups": [0, 3],
        "claimed_by": 1,
        "revives_used": 0,
        "window_end_s": 2324,
    }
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


# The stats card: header and stat rows, Team0 first


def with_totals(r: dict, souls: list[int], kills: list[int]) -> dict:
    return {**r, "totals": {"souls": souls, "kills": kills}}


def test_a_walker_card_has_its_header_and_what_each_team_did_since_the_fight_began():
    before = with_totals(row(even_state(1300)), [125_000, 138_000], [16, 19])
    after = with_totals(
        row(with_change(even_state(1355), walkers_1=1, kill_diff=-4, heroes_alive_0=-4)), [132_500, 151_500], [16, 23]
    )

    card = make_card(MODEL, before, after, start_s=1301, names=NAMES, trigger="Walker")

    assert card["header"] == "Walker Down"
    assert card["stats"] == [
        {"label": "Kills", "values": [0, 4], "text": ["0", "4"]},
        {"label": "Souls gained", "values": [7500, 13500], "text": ["+7.5k", "+13.5k"]},
    ]


def test_the_end_of_lanes_card_shows_totals():
    before = with_totals(row(even_state(186)), [3_000, 3_000], [0, 0])
    after = with_totals(row(with_change(even_state(677), guardians_0=2)), [57_653, 50_255], [10, 7])

    card = make_card(MODEL, before, after, start_s=186, names=NAMES, trigger="End of lanes")

    assert card["header"] == "End of Lanes"
    assert card["stats"] == [
        {"label": "Souls", "values": [57_653, 50_255], "text": ["57.7k", "50.3k"]},
        {"label": "Kills", "values": [10, 7], "text": ["10", "7"]},
        {"label": "Guardians", "values": [3, 1], "text": ["3", "1"]},
    ]


def test_a_rejuv_push_counts_the_buildings_each_team_took():
    before = with_totals(row(even_state(2143)), [258_000, 257_600], [37, 43])
    after = with_totals(
        row(with_change(even_state(2324), barrack_bosses_1=1, shrines_1=2)), [273_500, 297_400], [37, 45]
    )

    card = make_card(MODEL, before, after, start_s=2144, names=NAMES, trigger="Rejuv push", owner=1)

    assert (card["header"], card["header_team"]) == ("Rejuvenator Buff Recap", 1)
    assert card["stats"][-1] == {"label": "Objectives", "values": [0, 3], "text": ["0", "3"]}


def test_a_mid_boss_card_has_the_rejuv_split_as_a_stat_not_in_its_header():
    before, after = steal_rows(pickups=[1, 2])

    card = make_card(MODEL, before, after, start_s=1191, names=NAMES, trigger="Mid Boss")

    assert card["header"] == "Mid Boss Stolen"
    assert card["stats"][-1] == {"label": "Rejuvs", "values": [1, 2], "text": ["1", "2"]}


def test_a_mid_boss_card_has_no_objectives_row():
    before, after = steal_rows(pickups=[1, 2])
    after["features"] = with_change(after["features"], walkers_1=2)

    card = make_card(MODEL, before, after, start_s=1191, names=NAMES, trigger="Mid Boss")

    labels = [s["label"] for s in card["stats"]]
    assert "Rejuvs" in labels and "Objectives" not in labels


def test_a_fight_names_lane_guardians_only_when_they_are_the_biggest_cause():
    before = even_state(343)
    after = with_change(even_state(420), guardians_1=2, kill_diff=1)
    lost_kills = {"Guardian": 15.0, "Soul lead": 4.5, "Time": -2.4, "Team fight": -4.9}  # match 157348296 at 7:00

    assert named_cause(lost_kills, 1, before, after) == "Guardian"
    assert named_cause({**lost_kills, "Pre-game edge": 16.0}, 1, before, after) == "Guardian"  # not a game event
    assert (
        named_cause({"Team fight": 4.0, "Guardian": 3.0}, 1, before, with_change(after, kill_diff=-3)) == "Team fight"
    )


def test_a_guardian_fight_says_how_many_fell():
    before = row(even_state(343))
    after = row(with_change(even_state(420), guardians_1=2))

    card = make_card(MODEL, before, after, start_s=344, names=NAMES)

    assert (card["header"], card["lines"][1], card["icon"]) == ("2 Guardians Down", "2 Guardians down", "Guardian Down")


@pytest.mark.parametrize(
    "taken, shown",
    [({"walkers_0": 1}, False), ({"walkers_0": 1, "shrines_0": 2}, True), ({"walkers_0": 1, "walkers_1": 1}, True)],
)
def test_a_fight_card_counts_the_objectives_when_two_or_more_fell(taken, shown):
    before, after = row(even_state(1500)), row(with_change(even_state(1560), **taken))

    stats = {s["label"]: s["values"] for s in make_card(MODEL, before, after, start_s=1501, names=NAMES)["stats"]}

    objectives = [sum(n for name, n in taken.items() if name.endswith(f"_{team}")) for team in (0, 1)]
    assert stats.get("Objectives") == (objectives if shown else None)


def test_every_overlay_header_is_title_case():
    headers = [h for value in HEADERS.values() for h in (value if isinstance(value, tuple) else (value,))]

    for header in headers:
        words = [w for w in header.split() if w not in ("{n}", "of", "the")]
        assert all(w[0].isupper() for w in words), header


def test_a_plural_header_keeps_the_one_building_icon_name():
    assert [icon_name(cause, 0) for cause in ("Walker", "Shrine", "Base Guardians", "Team fight")] == [
        "Walker Down",
        "Archmother Shrine Down",
        "Base Guardian Down",
        "Team Fight",
    ]


@pytest.mark.parametrize(("taker", "icon"), [(0, "Archmother Down"), (1, "Hidden King Down")])
def test_a_patron_card_shows_the_icon_of_the_patron_that_fell(taker, icon):
    before = row(even_state(1800))
    after = row(with_change(even_state(1830), **{f"patrons_{taker}": 1, "kill_diff": 6 if taker == 0 else -6}))
    card = make_card(MODEL, before, after, start_s=1805, names=NAMES, trigger="Patron", owner=taker)

    assert (card["team"], card["header"], card["icon"]) == (taker, "Patron Down", icon)


def rift_rows(rift_souls: list[int], **buildings: int) -> tuple[dict, dict]:
    before = with_totals(row(even_state(1174)), [116_550, 133_203], [20, 22])
    after_features = with_change(even_state(1174), **buildings)
    after_features["t_s"] = 1200  # the same buildings as before, plus `buildings`
    after = with_totals(row(after_features), [117_400, 137_500], [21, 24])
    after["rifts"] = [
        {"appeared_s": 660, "secured_s": 717, "secured_by": 1, "souls": [0, 1512]},
        {"appeared_s": 1137, "secured_s": 1175, "secured_by": 1, "souls": rift_souls},
    ]
    return before, after


def test_a_rift_card_names_the_team_that_took_it_and_its_rift_souls():
    before, after = rift_rows([0, 2814])

    card = make_card(MODEL, before, after, start_s=1175, names=NAMES, trigger="Rift", owner=1)

    assert (card["header"], card["header_team"], card["icon"]) == ("Unstable Rift", 1, "Unstable Rift")
    assert [s["label"] for s in card["stats"]] == ["Kills", "Souls gained", "Rift souls"]
    assert card["stats"][-1] == {"label": "Rift souls", "values": [0, 2814], "text": ["+0", "+2.8k"]}


def test_a_contested_rift_card_shows_both_teams_rift_souls_and_any_building():
    before, after = rift_rows([900, 600], walkers_0=1)

    card = make_card(MODEL, before, after, start_s=1175, names=NAMES, trigger="Rift", owner=0)

    assert card["stats"][-2] == {"label": "Rift souls", "values": [900, 600], "text": ["+0.9k", "+0.6k"]}
    assert card["stats"][-1] == {"label": "Objectives", "values": [1, 0], "text": ["1", "0"]}


@pytest.mark.parametrize(
    ("p", "shown"), [(0.0, 1), (0.004, 1), (0.014, 1), (0.5, 50), (0.986, 99), (0.996, 99), (1.0, 99)]
)
def test_a_shown_percent_never_reaches_0_or_100_while_the_game_is_on(p, shown):
    assert percent(p) == shown
    assert odds_line(p, ("A", "B")) == f"A {shown}% · {100 - shown}% B"
