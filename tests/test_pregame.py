"""Pre-game odds: DLNS reader, player ratings, fade and the live runner (module 09)."""

import json
import math
from pathlib import Path

import pytest

from deadlock_winprob import live_runner
from deadlock_winprob.cards import PREGAME_CAUSE, card_causes, percent
from deadlock_winprob.delivery import pipeline
from deadlock_winprob.pregame import (
    FADE_S,
    DlnsGame,
    Ratings,
    aired_ratings_file,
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


def test_the_fading_edge_moves_the_odds_but_never_makes_or_names_a_card():
    events = with_accounts(fight_stream(), ACCOUNTS)
    plain = list(pipeline(events, MODEL, LOOSE))
    with_prior = list(pipeline(events, MODEL, LOOSE, ratings=rated()))

    def detected(messages: list[dict]) -> list[tuple]:
        return [
            (m["id"], m["start_s"], m["t_s"], m["trigger"], m["held"], m["card"]["team"], m["card"]["header"])
            for m in messages
            if m["type"] == "swing"
        ]

    assert detected(plain)
    assert detected(plain) == detected(with_prior)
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

    replayed = ratings_for_recording(tmp_path / "152343093-1766000000.jsonl.gz", path)[0]
    g = games[1]

    assert replayed.edge(g.team0, g.team1, g.start_time) == pytest.approx(walk_forward(games)[1])
    assert load_ratings(saved).edge(g.team0, g.team1, g.start_time) != pytest.approx(walk_forward(games)[1])


# Cards print what the overlay shows (strategist review)


def pipeline_rows(events: list, ratings: Ratings) -> list[dict]:
    """Runner rows as the swing detector sees them: the game-state probability, plus the shown one."""
    return [
        {**r, "p_team0": r["p_model"], "p_shown": r["p_team0"]}
        for r in live_runner.run(events, MODEL, ratings)
        if "t_s" in r
    ]


def test_a_card_prints_the_shown_probability_and_its_causes_add_up_to_the_shown_change():
    events = with_accounts(fight_stream(), ACCOUNTS)
    messages = list(pipeline(events, MODEL, LOOSE, ratings=rated()))
    shown = {m["t_s"]: m["p_team0"] for m in messages if m["type"] == "tick"}
    swings = [m for m in messages if m["type"] == "swing"]

    assert swings
    for swing in swings:
        assert swing["after"] == shown[swing["t_s"]]
        team = swing["card"]["team"]
        p_after = swing["after"] if team == 0 else 1 - swing["after"]
        assert f"{percent(p_after)}%" in swing["card"]["lines"][0]

    rows = pipeline_rows(events, rated())
    before, after = rows[0], rows[200]
    split = card_causes(MODEL, before, after, rows[:201])
    assert sum(split.values()) == pytest.approx(100 * (after["p_shown"] - before["p_shown"]), abs=1e-9)
    assert split[PREGAME_CAUSE] == pytest.approx(
        100 * (after["p_shown"] - before["p_shown"]) - 100 * (after["p_model"] - before["p_model"]), abs=1e-3
    )  # p_model is rounded to 6 decimals in the rows
    assert split[PREGAME_CAUSE] != 0.0


def test_without_ratings_cards_have_no_pre_game_cause():
    rows = [r for r in live_runner.run(fight_stream(), MODEL) if "t_s" in r]

    assert PREGAME_CAUSE not in card_causes(MODEL, rows[0], rows[200], rows[:201])


def test_ticks_say_whether_pre_game_odds_are_on():
    events = with_accounts(stream(until=5.0), ACCOUNTS)

    assert all(m.get("pregame") is True for m in pipeline(events, MODEL, LOOSE, ratings=rated()) if m["type"] == "tick")
    assert all("pregame" not in m for m in pipeline(events, MODEL, LOOSE) if m["type"] == "tick")


# Only for Night Shift games (strategist review): ratings are used only when asked for


def test_a_replay_without_pregame_equals_the_model_even_with_a_ratings_file(tmp_path: Path):
    from deadlock_winprob.live_events import write_recording
    from deadlock_winprob.model import save

    recording = tmp_path / "157000000.jsonl.gz"
    save_ratings(rated(), aired_ratings_file(recording))
    write_recording(with_accounts(stream(until=20.0), ACCOUNTS), recording)
    model_file = tmp_path / "model.json"
    save(MODEL, model_file)

    plain, pregame = tmp_path / "plain.jsonl", tmp_path / "pregame.jsonl"
    live_runner.replay(recording, model_file, plain, fast=True)
    live_runner.replay(recording, model_file, pregame, fast=True, pregame=True)

    rows = [json.loads(line) for line in plain.read_text().splitlines()]
    assert all("prior_logit" not in r for r in rows)
    assert [r["p_team0"] for r in rows if "t_s" in r] == [
        round(MODEL.predict(r["features"]), 6) for r in rows if "t_s" in r
    ]
    assert any(r.get("prior_logit") for r in map(json.loads, pregame.read_text().splitlines()))


def test_the_command_lines_add_the_prior_only_with_pregame(monkeypatch):
    from deadlock_winprob import cli

    monkeypatch.setattr("sys.argv", ["live_runner", "replay", "x.jsonl.gz"])
    assert live_runner.parse_args().pregame is False
    monkeypatch.setattr("sys.argv", ["live_runner", "replay", "x.jsonl.gz", "--pregame"])
    assert live_runner.parse_args().pregame is True
    assert cli.parse_args(["watch", "1"]).pregame is False
    assert cli.parse_args(["watch", "1", "--pregame"]).pregame is True


def test_ratings_are_read_at_the_streams_first_receive_time():
    ratings = Ratings(k=0.3, half_life_days=30.0)
    for g in history():
        ratings.update(g)
    events = with_accounts(stream(until=2.0), ACCOUNTS)
    stamp = 40 * DAY
    stamped = [type(e)(e.name, e.data, stamp + i) for i, e in enumerate(events)]
    row = next(r for r in live_runner.run(stamped, MODEL, ratings) if "t_s" in r)

    assert row["prior_logit"] == pytest.approx(ratings.edge(TEAM_A, TEAM_C, stamp) * (1 - row["t_s"] / FADE_S), abs=1e-6)


# A card the fading edge outweighs stays on the panel (strategist review)


def test_a_card_whose_shown_gain_the_fade_outweighs_is_held_on_the_panel():
    from dataclasses import replace

    from deadlock_winprob.delivery import Gate
    from live_fixtures import building, buildings, controller, hero_killed, pawn

    kind, index, lane = buildings(3)[0]
    events = with_accounts(
        stream(
            {
                150.0: [
                    pawn(150.0, 108, 3, health=0),
                    hero_killed(150.0, victim=108, attacker=102, victim_team=3),
                    controller(150.0, 2, 2, kills=1, net_worth=1300),
                ],
                200.0: [building(kind, 200.0, index, 3, lane, 0)],  # Amber takes a Guardian
            },
            until=240.0,
        ),
        ACCOUNTS,
    )
    config = replace(LOOSE, threshold_pts=6.0)
    favourite = Ratings()
    favourite.players = {a: (3.0, 0) for a in TEAM_A}  # Amber far ahead before the game: its edge fades fast

    plain = [m for m in pipeline(events, MODEL, config) if m["type"] == "swing"]
    with_prior = [m for m in pipeline(events, MODEL, config, ratings=favourite) if m["type"] == "swing"]
    guardian = next(m for m in with_prior if m["t_s"] > 200)  # the card around the Guardian
    shown_gain = 100 * (guardian["after"] - guardian["before"])
    edge_cause = dict(guardian["card"]["top_causes"])[PREGAME_CAUSE]

    assert [m["t_s"] for m in plain] == [m["t_s"] for m in with_prior]
    assert [m["held"] for m in plain] == ["no objective", None]  # without the prior the Guardian's card goes on air
    assert guardian["card"]["team"] == 0
    assert shown_gain < config.threshold_pts / 2
    assert guardian["on_air"] is False and guardian["held"] == "pre-game edge"
    assert edge_cause < 0  # the fade took Amber down while the Guardian moved it up
    assert Gate("auto").offer(guardian) == []  # never reaches the overlay


# A recap of a stretch where the game barely moved stays on the panel, which shows it without the change


def rejuv_recap(killed_s: int, ratings: Ratings | None) -> dict:
    """The recap of a Rejuvenator buff in a game where nothing else happens; it ends 187 s after the kill."""
    from dataclasses import replace

    from live_fixtures import boss_killed, rejuv

    t = float(killed_s)
    buff = {t: [boss_killed(t, 4, None, killer=101)], t + 7: [rejuv(t + 7, player=101, user_team=2, killing_team=2)]}
    events = with_accounts(stream(buff, until=t + 200), ACCOUNTS)
    messages = pipeline(events, MODEL, replace(LOOSE, threshold_pts=10.0), ratings=ratings)
    return next(m for m in messages if m.get("trigger") == "Rejuv push")


@pytest.mark.parametrize("killed_s", [60, 550])  # the buff ends at 4:07, with the edge still fading, and at 12:17
def test_a_flat_rejuv_recap_stays_on_the_panel_without_its_change(killed_s):
    recap = rejuv_recap(killed_s, rated())

    assert recap["t_s"] == killed_s + 187
    assert recap["on_air"] is False and recap["held"] == "small change" and recap["flat"] is True


def test_a_recap_whose_shown_percent_moved_only_with_the_fading_edge_shows_no_change():
    favourite = Ratings()
    favourite.players = {a: (3.0, 0) for a in TEAM_A}
    recap = rejuv_recap(150, favourite)

    assert (percent(recap["before"]), percent(recap["after"])) == (90, 79)
    assert recap["held"] == "small change" and recap["flat"] is True


def test_a_card_is_held_only_when_the_game_moved_and_the_shown_percent_did_not():
    from deadlock_winprob.swings import is_flat, pregame_outweighs

    def rows(game: tuple[float, float], shown: tuple[float, float]) -> tuple[dict, dict]:
        return {"p_team0": game[0], "p_shown": shown[0]}, {"p_team0": game[1], "p_shown": shown[1]}

    moved, cancelled, flat = rows((0.5, 0.56), (0.6, 0.65)), rows((0.5, 0.56), (0.6, 0.64)), rows((0.5, 0.54), (0.7, 0.6))

    assert (is_flat(*moved, 10), pregame_outweighs(0, *moved, 10)) == (False, False)
    assert (is_flat(*cancelled, 10), pregame_outweighs(0, *cancelled, 10)) == (False, True)
    assert (is_flat(*flat, 10), pregame_outweighs(0, *flat, 10)) == (True, False)
    assert is_flat(*rows((0.52, 0.57), (0.52, 0.57)), 10) is False  # exactly 5 points, whatever the float noise
