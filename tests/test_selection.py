from datetime import datetime, timedelta

import duckdb

from deadlock_winprob.training_data import select_matches, split_matches

PATCH_START = datetime(2026, 9, 29, 20, 25)
MIN_BADGE = 101  # Ascendant I

COLUMNS = """
    match_id UBIGINT, account_id UINTEGER, start_time TIMESTAMP, match_mode VARCHAR, game_mode VARCHAR,
    match_outcome VARCHAR, winning_team VARCHAR, not_scored BOOLEAN, team VARCHAR, player_slot UINTEGER,
    abandon_match_time_s UINTEGER, player_rank_initial_display_rank UINTEGER
"""


def match(match_id: int, **changes) -> list[tuple]:
    """A clean Ranked match with 12 players; keyword arguments change it in one way."""
    m = {
        "start_time": datetime(2026, 12, 12, 20, 0),
        "match_mode": "Ranked",
        "game_mode": "Normal",
        "match_outcome": "TeamWin",
        "winning_team": "Team0",
        "not_scored": None,
        "players": 12,
        "abandon_slot": None,
        "badges": (106, 106),
    }
    m.update(changes)
    rows = []
    for slot in range(1, m["players"] + 1):
        team = "Team0" if slot <= 6 else "Team1"
        team_badges = m["badges"][0] if team == "Team0" else m["badges"][1]
        badge = team_badges[(slot - 1) % 6] if isinstance(team_badges, list) else team_badges
        rows.append(
            (
                match_id,
                match_id * 100 + slot,
                m["start_time"],
                m["match_mode"],
                m["game_mode"],
                m["match_outcome"],
                m["winning_team"],
                m["not_scored"],
                team,
                slot,
                600 if slot == m["abandon_slot"] else 0,
                badge,
            )
        )
    return rows


def load(rows: list[tuple]) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute(f"CREATE TABLE players ({COLUMNS})")
    con.executemany("INSERT INTO players VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    return con


# 6. Filters drop exactly the bad fixture matches.


def test_filters_drop_exactly_the_bad_matches():
    rows = (
        match(1)
        + match(2, match_mode="PrivateLobby", badges=(None, None))
        + match(3, game_mode="StreetBrawl")
        + match(4, match_outcome="Error")
        + match(5, not_scored=True)
        + match(6, match_mode="Unranked", badges=(None, None))
        + match(7, players=11)
        + match(8, abandon_slot=4)
        + match(9, start_time=PATCH_START - timedelta(days=1))
        + match(10, badges=(106, 96))
    )

    selection = select_matches(load(rows), "players", min_badge=MIN_BADGE, patch_start=PATCH_START)

    assert selection.main == {1}
    assert selection.private_lobby == {2}
    assert selection.drops == {
        "game_mode": 1,
        "match_outcome": 1,
        "not_scored": 1,
        "match_mode": 1,
        "players": 1,
        "abandons": 1,
        "patch": 1,
        "badge": 1,
    }


def test_badge_filter_needs_both_teams_at_or_above_the_threshold():
    # Badge = tier * 10 + subrank (1-6): 96 is Phantom VI, 101 Ascendant I, 116 Eternus VI.
    rows = match(1, badges=(101, 101)) + match(2, badges=(96, 116)) + match(3, badges=(116, 96))

    selection = select_matches(load(rows), "players", min_badge=MIN_BADGE, patch_start=PATCH_START)

    assert selection.main == {1}
    assert selection.drops["badge"] == 2


def test_team_badge_is_averaged_on_the_contiguous_rank_scale():
    # Three Phantom VI (96) and three Ascendant IV (104) average to between Ascendant I and II.
    # A plain average of the badge numbers gives 100, below Ascendant I, which would be wrong.
    mixed = [96, 96, 96, 104, 104, 104]
    rows = match(1, badges=(mixed, 106))

    selection = select_matches(load(rows), "players", min_badge=MIN_BADGE, patch_start=PATCH_START)

    assert selection.main == {1}


def test_unranked_players_are_left_out_of_the_team_badge():
    # Rank 0 or missing means no rank yet; it must not pull the team average down.
    rows = match(1, badges=([0, None, 106, 106, 106, 106], 106)) + match(2, badges=([0] * 6, 106))

    selection = select_matches(load(rows), "players", min_badge=MIN_BADGE, patch_start=PATCH_START)

    assert selection.main == {1}
    assert selection.drops["badge"] == 1


def test_players_step_needs_twelve_distinct_slots_and_six_per_team():
    duplicate_slot = [row[:9] + (5 if row[9] == 6 else row[9],) + row[10:] for row in match(2)]
    seven_five = [row[:8] + ("Team0" if row[9] == 7 else row[8],) + row[9:] for row in match(3)]
    rows = match(1) + duplicate_slot + seven_five

    selection = select_matches(load(rows), "players", min_badge=MIN_BADGE, patch_start=PATCH_START)

    assert selection.main == {1}
    assert selection.drops["players"] == 2


# 5. No match in two splits.


def test_split_is_by_match_and_test_holds_the_newest_matches():
    start = datetime(2026, 12, 12)
    start_times = {match_id: start + timedelta(hours=match_id) for match_id in range(1, 11)}

    train, test = split_matches(start_times, test_fraction=0.2)

    assert train.isdisjoint(test)
    assert train | test == set(start_times)
    assert test == {9, 10}
