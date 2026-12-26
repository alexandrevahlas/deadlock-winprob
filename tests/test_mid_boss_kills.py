from match_fixtures import make_match, swap_teams

from deadlock_winprob.features import features
from deadlock_winprob.training_data import game_state_at

T = 540  # the fixture's second mid boss dies exactly at 540


def with_mid_bosses(players: list[dict], bosses: list[tuple[str, str, int]]) -> list[dict]:
    """The fixture match with its mid boss kills replaced by (team_killed, team_claimed, destroyed_time_s)."""
    for p in players:
        p["mid_boss.team_killed"] = [b[0] for b in bosses]
        p["mid_boss.team_claimed"] = [b[1] for b in bosses]
        p["mid_boss.destroyed_time_s"] = [b[2] for b in bosses]
    return players


def test_mid_boss_kills_include_a_kill_exactly_at_t():
    f = features(game_state_at(make_match(), T))

    assert f["mid_boss_kills_0"] == 1
    assert f["mid_boss_kills_1"] == 1


def test_mid_boss_kills_are_zero_before_any_kill():
    f = features(game_state_at(make_match(), 360))

    assert f["mid_boss_kills_0"] == 0 and f["mid_boss_kills_1"] == 0


def test_a_steal_gives_the_kill_to_one_team_and_the_claim_to_the_other():
    players = with_mid_bosses(make_match(), [("Team0", "Team1", 500)])

    f = features(game_state_at(players, T))

    assert f["mid_boss_kills_0"] == 1 and f["mid_boss_claims_0"] == 0
    assert f["mid_boss_kills_1"] == 0 and f["mid_boss_claims_1"] == 1
    assert f["since_mid_boss_claim_s_0"] is None
    assert f["since_mid_boss_claim_s_1"] == 40


def test_swapping_teams_swaps_mid_boss_kills():
    players = with_mid_bosses(make_match(), [("Team0", "Team1", 500), ("Team0", "Team0", 520)])

    f = features(game_state_at(players, T))
    g = features(game_state_at(swap_teams(players), T))

    assert (f["mid_boss_kills_0"], f["mid_boss_kills_1"]) == (2, 0)
    assert (g["mid_boss_kills_0"], g["mid_boss_kills_1"]) == (0, 2)
