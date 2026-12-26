from match_fixtures import make_match

from deadlock_winprob.features import features
from deadlock_winprob.training_data import game_state_at, match_rows


def test_a_snapshot_counts_from_the_second_it_describes():
    # The snapshot stamped 540 holds the game at 542: at 541 the state still has the one from 360.
    players = make_match()

    at_541 = features(game_state_at(players, 541))
    at_542 = features(game_state_at(players, 542))

    assert at_541["net_worth_diff"] == 1200 and at_541["kill_diff"] == 1 * 6 - 1
    assert at_542["net_worth_diff"] == 1800 and at_542["kill_diff"] == 2 * 6 - 2


def test_rows_read_buildings_at_the_row_time():
    # A building that falls at 541 is in the row built from the snapshot stamped 540.
    players = make_match()
    for p in players:
        p["objectives.team_objective"] = p["objectives.team_objective"] + ["Tier2Lane4"]
        p["objectives.team"] = p["objectives.team"] + ["Team1"]
        p["objectives.destroyed_time_s"] = p["objectives.destroyed_time_s"] + [541]

    row = {r["t_s"]: r for r in match_rows(players)}[542]

    assert row["features"]["walkers_0"] == 1
