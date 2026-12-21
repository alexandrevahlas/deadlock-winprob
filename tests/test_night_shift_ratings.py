"""The player ratings reach Night Shift games only."""

import json

import pytest

from deadlock_winprob.pregame import MIN_RATED, NightShiftRatings, night_shift_ratings

RATED = list(range(1, 13))


@pytest.fixture
def ratings_file(tmp_path):
    path = tmp_path / "ratings.json"
    players = {str(a): [1.0 if a <= 6 else -1.0, 1_797_000_000] for a in RATED}
    path.write_text(json.dumps({"k": 0.3, "half_life_days": None, "players": players}))
    return path


@pytest.mark.parametrize("mode", ["Ranked", "Unranked"])
def test_public_matches_never_get_ratings(tmp_path, ratings_file, mode):
    ratings, note = night_shift_ratings(1, mode, tmp_path / "none.json", ratings_file)
    assert ratings is None
    assert note == f"This match is in the public list ({mode}), so Night Shift odds stay off."


@pytest.mark.parametrize("mode", [None, "PrivateLobby"])
def test_an_unlisted_match_or_private_lobby_with_night_shift_rosters_gets_ratings(tmp_path, ratings_file, mode):
    ratings, note = night_shift_ratings(1, mode, tmp_path / "none.json", ratings_file)
    assert note == ""
    assert ratings.edge(RATED[:6], RATED[6:], 1_797_000_000) == pytest.approx(2.0)
    assert ratings.applied


def test_an_unlisted_match_with_too_few_rated_players_gets_no_edge(tmp_path, ratings_file):
    ratings, _ = night_shift_ratings(1, None, tmp_path / "none.json", ratings_file)
    team0 = RATED[: MIN_RATED - 1] + [901]
    assert ratings.edge(team0, list(range(902, 908)), 1_797_000_000) == 0.0
    assert not ratings.applied


def test_a_missing_ratings_file_says_so(tmp_path):
    ratings, note = night_shift_ratings(1, None, tmp_path / "a.json", tmp_path / "b.json")
    assert ratings is None
    assert "no ratings file" in note


def test_edge_counts_players_once_known():
    ratings = NightShiftRatings()
    assert ratings.edge([], [], 0) == 0.0
