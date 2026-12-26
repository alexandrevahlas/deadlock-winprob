from deadlock_winprob.features import GameState, TeamState
from deadlock_winprob.live_parity import (
    TIMED_FIELDS,
    deaths_by_team,
    differences,
    metadata_players,
    runs,
    with_timed_fields,
)


def metadata(**changes) -> dict:
    player = {
        "team": 1,
        "player_slot": 7,
        "hero_id": 15,
        "death_details": [
            {"game_time_s": 300, "death_duration_s": 20, "killer_player_slot": 2},
            {"game_time_s": 400, "death_duration_s": 20, "killer_player_slot": 0},  # troopers or neutrals
        ],
        "stats": [{"time_stamp_s": 180, "net_worth": 2500, "kills": 1}],
    }
    info = {
        "match_id": 1,
        "duration_s": 1800,
        "winning_team": 0,
        "objectives": [
            {"team_objective_id": 13, "team": 1, "destroyed_time_s": 900},
            {"team_objective_id": 9, "team": 0, "destroyed_time_s": None},
        ],
        "mid_boss": [{"team_killed": 1, "team_claimed": 0, "destroyed_time_s": 1175}],
        "players": [player],
    }
    return {**info, **changes}


def test_metadata_players_have_the_dump_columns_and_names():
    [row] = metadata_players(metadata())

    assert row["team"] == "Team1" and row["winning_team"] == "Team0"
    assert row["objectives.team_objective"] == ["BarrackBossLane2", "Titan"]
    assert row["objectives.team"] == ["Team1", "Team0"]
    assert row["objectives.destroyed_time_s"] == [900, 0]  # standing objectives are 0 in the dump
    assert (row["mid_boss.team_killed"], row["mid_boss.team_claimed"]) == (["Team1"], ["Team0"])
    assert row["death_details.game_time_s"] == [300, 400] and row["death_details.death_duration_s"] == [20, 20]
    assert (row["stats.time_stamp_s"], row["stats.net_worth"], row["stats.kills"]) == ([180], [2500], [1])


EVEN = {
    "net_worth": 10000,
    "kills": 0,
    "heroes_alive": 6,
    "guardians": 0,
    "walkers": 0,
    "barrack_bosses": 0,
    "shrines": 0,
    "patrons": 0,
    "mid_boss_claims": 0,
    "last_mid_boss_claim_s": None,
}


def state(**team0) -> GameState:
    return GameState(t_s=600, team0=TeamState(**{**EVEN, **team0}), team1=TeamState(**EVEN))


def test_differences_name_each_field_that_does_not_match():
    assert differences(state(kills=5, walkers=1), state(kills=4, walkers=1)) == ["team0 kills: 5 vs 4"]
    assert differences(state(net_worth=10050), state()) == []  # within 1%
    assert differences(state(net_worth=10200), state()) == ["team0 net_worth: 10200 vs 10000"]


def test_the_timed_comparison_skips_kills_and_net_worth():
    live, official = state(kills=5, net_worth=20000), state(kills=4)

    assert differences(live, official, TIMED_FIELDS, net_worth=False) == []


def test_runs_join_consecutive_seconds_with_the_same_difference():
    mismatches = {10: ["a"], 11: ["a"], 12: ["b"], 20: ["a"]}

    assert runs(mismatches) == ["- 10-11 s: a", "- 12 s: b", "- 20 s: a"]


def test_deaths_to_an_enemy_hero_are_counted_by_the_team_that_died_up_to_t():
    enemy = {"team": 0, "player_slot": 2, "hero_id": 7, "death_details": [], "stats": []}
    rows = metadata_players(metadata(players=[metadata()["players"][0], enemy]))

    assert deaths_by_team(rows, 299) == {"Team0": 0, "Team1": 0}
    assert deaths_by_team(rows, 300) == {"Team0": 0, "Team1": 1}
    assert deaths_by_team(rows, 400) == {"Team0": 0, "Team1": 1}  # the trooper death is no kill


def test_with_timed_fields_takes_only_buildings_mid_bosses_and_heroes_alive_from_the_dump():
    live, official = state(kills=9, walkers=1, heroes_alive=6), state(kills=4, walkers=2, heroes_alive=5)
    mixed = with_timed_fields(live, official).team0

    assert (mixed.kills, mixed.walkers, mixed.heroes_alive) == (9, 2, 5)
