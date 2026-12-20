"""Pre-game odds: DLNS reader, player ratings, fade and the live runner (module 09)."""

import json
import math
from pathlib import Path

import pytest

from deadlock_winprob import live_runner
from deadlock_winprob.delivery import pipeline
from deadlock_winprob.pregame import (
    FADE_S,
    DlnsGame,
    Ratings,
    build_ratings,
    combine,
    load_ratings,
    logit,
    parse_page,
    ratings_for_recording,
    read_history,
    save_ratings,
    sigmoid,
    walk_forward,
)
from live_fixtures import controllers, entity, stream
from swing_fixtures import fitted_model
from test_delivery import LOOSE, fight_stream

FIXTURE = Path(__file__).parent / "fixtures" / "dlns_stats_page.json"
MODEL = fitted_model()
TEAM_A = tuple(range(1, 7))
TEAM_B = tuple(range(11, 17))
TEAM_C = tuple(range(21, 27))
DAY = 86400


def game(match_id: int, team0: tuple[int, ...], team1: tuple[int, ...], team0_won: bool, day: int) -> DlnsGame:
    return DlnsGame(match_id=match_id, start_time=day * DAY, team0=team0, team1=team1, team0_won=team0_won)


def history() -> list[DlnsGame]:
    """A beats B twice, B beats C, then A plays C, then C plays B."""
    return [
        game(1, TEAM_A, TEAM_B, True, 1),
        game(2, TEAM_B, TEAM_A, False, 2),
        game(3, TEAM_B, TEAM_C, True, 3),
        game(4, TEAM_A, TEAM_C, True, 4),
        game(5, TEAM_C, TEAM_B, False, 5),
    ]


# Reader


def test_the_reader_parses_a_saved_dlns_stats_page_and_skips_games_without_six_players_a_side():
    games = parse_page(json.loads(FIXTURE.read_text()))

    assert [g.match_id for g in games] == [152343093]
    g = games[0]
    assert g.team0 == (101, 102, 103, 104, 105, 106)
    assert g.team1 == (201, 202, 203, 204, 205, 206)
    assert g.team0_won is False
    assert g.names == ("Auskr", "Team Focus")  # Auskr played in-game side 0 (Amber)
    assert g.heroes0 == (1, 2, 3, 4, 6, 7)
    assert g.series == "Night Shift APAC|6|Auskr/Team Focus"


def test_reading_a_history_keeps_one_game_per_match_oldest_first(tmp_path: Path):
    page = json.loads(FIXTURE.read_text())
    later = json.loads(json.dumps(page))
    later["matches"][0]["match_id"] = 152400000
    later["matches"][0]["start_time"] = "2026-12-12T11:45:38+00:00"
    path = tmp_path / "games.json"
    path.write_text(json.dumps([later, page, page]))

    assert [g.match_id for g in read_history(path)] == [152343093, 152400000]


# Ratings


def test_a_first_game_moves_each_player_by_k_times_the_surprise():
    ratings = Ratings(k=0.3, half_life_days=math.inf)
    ratings.update(game(1, TEAM_A, TEAM_B, True, 1))

    assert ratings.rating(1, DAY) == pytest.approx(0.3 * 0.5)
    assert ratings.rating(11, DAY) == pytest.approx(-0.3 * 0.5)
    assert ratings.edge(TEAM_A, TEAM_B, DAY) == pytest.approx(0.3)
    assert ratings.rating(99, DAY) == 0.0  # never seen


def test_ratings_halve_toward_zero_over_the_half_life():
    ratings = Ratings(k=0.3, half_life_days=30.0)
    ratings.update(game(1, TEAM_A, TEAM_B, True, 1))

    assert ratings.rating(1, 31 * DAY) == pytest.approx(0.15 / 2)


def test_a_games_edge_depends_only_on_games_before_it():
    games = history()
    edges = walk_forward(games)
    for i in range(len(games)):
        flipped = [*games[:i], *[DlnsGame(**{**g.__dict__, "team0_won": not g.team0_won}) for g in games[i:]]]
        assert walk_forward(flipped)[i] == edges[i]
    assert edges[0] == 0.0
    assert edges[3] > 0  # A has only won; C lost to B


def test_swapping_sides_negates_the_edge_and_mirrors_the_probability():
    ratings = Ratings()
    for g in history():
        ratings.update(g)
    edge = ratings.edge(TEAM_A, TEAM_C, 6 * DAY)

    assert ratings.edge(TEAM_C, TEAM_A, 6 * DAY) == pytest.approx(-edge)
    for t_s in (0, 300, FADE_S, 2000):
        assert combine(0.3, -edge, t_s) == pytest.approx(1 - combine(0.7, edge, t_s), abs=1e-12)


def test_team_names_do_not_change_any_rating():
    page = json.loads(FIXTURE.read_text())
    renamed = json.loads(json.dumps(page))
    for m in renamed["matches"]:
        m["event_team_a"], m["event_team_b"] = None, "Someone Else"

    a, b = Ratings(), Ratings()
    for g in parse_page(page):
        a.update(g)
    for g in parse_page(renamed):
        b.update(g)
    assert a.players == b.players


# Fade and combine


def test_unknown_players_add_nothing_and_leave_the_model_exactly():
    ratings = Ratings()
    edge = ratings.edge((1, 2, 3, 4, 5, 6), (7, 8, 9, 10, 11, 12), 0)

    assert edge == 0.0
    assert combine(0.4321, edge, 0) == 0.4321


def test_the_edge_is_whole_at_the_start_and_gone_from_the_fade_time():
    p = 0.55
    assert combine(p, 0.8, 0) == pytest.approx(sigmoid(logit(p) + 0.8))
    assert combine(p, 0.8, FADE_S / 2) == pytest.approx(sigmoid(logit(p) + 0.4))
    assert combine(p, 0.8, FADE_S) == pytest.approx(p)
    assert combine(p, 0.8, 3 * FADE_S) == pytest.approx(p)


# Live


def with_accounts(events: list, accounts: dict[int, int]) -> list:
    """The stream with each controller's steam_id set in the opening snapshot's tick."""
    first_tick = next(i for i, e in enumerate(events) if e.name == "tick_end")
    updates = [
        entity("player_controller", "update", 0.0, index, steam_id=account)
        for index, account in accounts.items()
    ]
    return [*events[:first_tick], *updates, *events[first_tick:]]


ACCOUNTS = {**dict(zip(controllers(2), TEAM_A)), **dict(zip(controllers(3), TEAM_C))}


def rated() -> Ratings:
    ratings = Ratings()
    for g in history():
        ratings.update(g)
    return ratings


def test_live_rows_carry_the_faded_edge_of_the_rosters_through_combine():
    ratings = rated()
    edge = ratings.edge(TEAM_A, TEAM_C, 6 * DAY)
    rows = [r for r in live_runner.run(with_accounts(stream(until=20.0), ACCOUNTS), MODEL, ratings) if "t_s" in r]

    assert rows
    for r in rows:
        assert r["prior_logit"] == pytest.approx(edge * (1 - r["t_s"] / FADE_S), abs=1e-6)
        assert r["p_team0"] == pytest.approx(combine(r["p_model"], edge, r["t_s"]), abs=1e-6)
        assert r["p_model"] == pytest.approx(MODEL.predict(r["features"]), abs=1e-6)


def test_without_ratings_the_rows_are_unchanged():
    events = with_accounts(stream(until=20.0), ACCOUNTS)
    plain = list(live_runner.run(events, MODEL))

    assert all("p_model" not in r and "prior_logit" not in r for r in plain)
    assert [r["p_team0"] for r in plain if "t_s" in r] == [r["p_model"] for r in live_runner.run(events, MODEL, Ratings()) if "t_s" in r]


def test_the_fading_edge_moves_the_odds_but_never_a_card():
    events = with_accounts(fight_stream(), ACCOUNTS)
    plain = list(pipeline(events, MODEL, LOOSE))
    with_prior = list(pipeline(events, MODEL, LOOSE, ratings=rated()))

    swings = [m for m in plain if m["type"] == "swing"]
    assert swings
    assert swings == [m for m in with_prior if m["type"] == "swing"]
    ticks = [(a["p_team0"], b["p_team0"]) for a, b in zip(plain, with_prior) if a["type"] == "tick"]
    assert ticks[0][0] != ticks[0][1]


def test_controllers_without_a_steam_id_count_as_unknown_players():
    ratings = rated()
    team_a_only = {index: account for index, account in ACCOUNTS.items() if index in controllers(2)}
    rows = [r for r in live_runner.run(with_accounts(stream(until=5.0), team_a_only), MODEL, ratings) if "t_s" in r]
    plain = [r for r in live_runner.run(stream(until=5.0), MODEL, ratings) if "t_s" in r]

    assert rows[0]["prior_logit"] == pytest.approx(sum(ratings.rating(a, 0) for a in TEAM_A) / 6, abs=1e-6)
    assert all(r["prior_logit"] == 0.0 for r in plain)


def test_a_missing_ratings_file_gives_no_ratings(tmp_path: Path):
    assert load_ratings(tmp_path / "none.json") is None


def test_a_replayed_dlns_game_is_rated_only_from_the_games_before_it(tmp_path: Path):
    page = json.loads(FIXTURE.read_text())
    earlier = json.loads(json.dumps(page))
    earlier["matches"][0]["match_id"] = 152000000
    earlier["matches"][0]["start_time"] = "2026-12-01T11:45:38+00:00"
    path = tmp_path / "games.json"
    path.write_text(json.dumps([page, earlier]))
    games = read_history(path)
    saved = tmp_path / "ratings.json"
    save_ratings(build_ratings(games), saved)  # knows both results

    replayed = ratings_for_recording(tmp_path / "152343093-1766000000.jsonl.gz", path, saved)
    g = games[1]

    assert replayed.edge(g.team0, g.team1, g.start_time) == pytest.approx(walk_forward(games)[1])
    assert load_ratings(saved).edge(g.team0, g.team1, g.start_time) != pytest.approx(walk_forward(games)[1])
