from match_fixtures import make_match

from deadlock_winprob.features import features
from deadlock_winprob.training_data import game_state_at, respawn_s

PATRON_FELL_S = 1250  # the fixture's Team1 Patron loses its first phase at 1250


def test_remaining_respawn_time_is_cut_when_the_patron_falls():
    # Remaining 45 s: cut by 20 s. Remaining 25 s: down to 10 s. Remaining 8 s: unchanged.
    assert respawn_s(1220, 75, PATRON_FELL_S) == 1275
    assert respawn_s(1220, 55, PATRON_FELL_S) == 1260
    assert respawn_s(1220, 38, PATRON_FELL_S) == 1258
    assert respawn_s(1220, 60, PATRON_FELL_S) == 1260  # remaining exactly 30 s


def test_deaths_that_end_before_or_start_after_the_patron_falls_are_unchanged():
    assert respawn_s(1200, 40, PATRON_FELL_S) == 1240
    assert respawn_s(1260, 70, PATRON_FELL_S) == 1330
    assert respawn_s(1220, 75, None) == 1295


def with_team1_death(died_s: int, duration_s: int) -> list[dict]:
    players = make_match()
    for p in players:
        if p["player_slot"] == 9:
            p["death_details.game_time_s"] = [died_s]
            p["death_details.death_duration_s"] = [duration_s]
    return players


def test_a_defender_respawns_early_after_its_patron_falls():
    # Team1's hero died at 1220 for 75 s: the dump says back at 1295, Last Stand at 1275.
    players = with_team1_death(1220, 75)

    assert features(game_state_at(players, 1274))["heroes_alive_1"] == 5
    assert features(game_state_at(players, 1275))["heroes_alive_1"] == 6


def test_only_the_team_that_lost_its_patron_respawns_early():
    players = make_match()
    for p in players:
        if p["player_slot"] == 4:  # Team0, whose Patron stands
            p["death_details.game_time_s"] = [1220]
            p["death_details.death_duration_s"] = [75]

    assert features(game_state_at(players, 1290))["heroes_alive_0"] == 5
