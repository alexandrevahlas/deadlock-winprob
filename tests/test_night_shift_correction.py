"""The correction of the % on Night Shift games: when it is on, what it does, and that
nothing else changes."""

import io
import json
import urllib.error
import urllib.request
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from live_fixtures import controllers, end, entity, event, hero_killed, snapshot, stream, ticks
from swing_fixtures import rows as rows_of
from swing_fixtures import step
from test_delivery import LOOSE, fight_stream

from deadlock_winprob import live_runner, session_report, stream_server
from deadlock_winprob.attribution import causes
from deadlock_winprob.cards import PREGAME_CAUSE, card_causes
from deadlock_winprob.delivery import pipeline
from deadlock_winprob.live_events import write_recording
from deadlock_winprob.model import load, swap_features
from deadlock_winprob.pregame import (
    MIN_RATED,
    NightShiftRatings,
    aired_ratings_file,
    fade,
    logit,
    night_shift_model,
    night_shift_ratings,
    save_ratings,
    sigmoid,
)
from deadlock_winprob.swings import SwingConfig, SwingDetector, detect_swings

SHIPPED = Path(__file__).resolve().parents[1] / "models" / "model.json"
MODEL = load(SHIPPED)
STRONG, WEAK = tuple(range(1, 7)), tuple(range(11, 17))
EDGE = 1.0  # STRONG on Team0 against WEAK, in logits


def slope(t_s: float) -> float:
    """The values tested in docs/night-shift-calibration.md, linear in between."""
    return float(np.interp(t_s, (180, 600, 1200, 1800, 2400), (1.20, 1.42, 1.29, 1.32, 1.0)))


def ratings(known: int = 12) -> NightShiftRatings:
    """Night Shift ratings of the first `known` players of the match."""
    out = NightShiftRatings()
    out.players = {a: (0.5 if a in STRONG else -0.5, 0) for a in (*STRONG, *WEAK)[:known]}
    return out


def rosters(game_time: float, team0: tuple[int, ...] = STRONG, team1: tuple[int, ...] = WEAK) -> list:
    accounts = [*zip(controllers(2), team0), *zip(controllers(3), team1)]
    return [entity("player_controller", "update", game_time, index, steam_id=account) for index, account in accounts]


def with_rosters(events: list, *teams: tuple[int, ...]) -> list:
    first_tick = next(i for i, e in enumerate(events) if e.name == "tick_end")
    return [*events[:first_tick], *rosters(0.0, *teams), *events[first_tick:]]


def joined_at(t_s: float, until: float) -> list:
    """A match followed from t_s on, with its rosters."""
    return [*snapshot(t_s), *rosters(t_s), *ticks(t_s + 0.25, until), end()]


def seconds(events: list, used: NightShiftRatings | None) -> list[dict]:
    return [r for r in live_runner.run(events, MODEL, used) if "t_s" in r]


# What it does


@pytest.mark.parametrize(
    "t_s, tested",
    [
        (0, 1.20),
        (180, 1.20),
        (390, 1.31),
        (600, 1.42),
        (900, 1.355),
        (1200, 1.29),
        (1800, 1.32),
        (2100, 1.16),
        (2400, 1.0),
        (4000, 1.0),
    ],
)
def test_the_logit_is_multiplied_by_the_tested_slope(t_s: int, tested: float):
    features = {**seconds(with_rosters(fight_stream()), None)[-1]["features"], "t_s": t_s}
    assert MODEL.predict(features) != 0.5

    assert logit(night_shift_model(MODEL).predict(features)) == pytest.approx(
        tested * logit(MODEL.predict(features)), rel=1e-9
    )


@pytest.mark.parametrize("start", [0, 300, 1100, 2000, 2500])
def test_live_rows_multiply_the_model_and_the_rating_edge_together(start: int):
    rows = seconds(joined_at(start, start + 5), ratings())

    assert rows
    for r in rows:
        model_logit, edge = logit(MODEL.predict(r["features"])), EDGE * fade(r["t_s"])
        assert r["p_model"] == pytest.approx(sigmoid(slope(r["t_s"]) * model_logit), abs=2e-6)
        assert r["p_team0"] == pytest.approx(sigmoid(slope(r["t_s"]) * (model_logit + edge)), abs=2e-6)


def test_swapping_the_sides_mirrors_the_probability():
    for t_s in (200, 700, 1500, 2100, 2600):
        features = {**seconds(with_rosters(fight_stream()), None)[-1]["features"], "t_s": t_s}
        corrected = night_shift_model(MODEL)
        assert corrected.predict(swap_features(features)) == pytest.approx(1 - corrected.predict(features), abs=1e-12)

    p = seconds(with_rosters(stream(until=3.0), STRONG, WEAK), ratings())[-1]
    swapped = seconds(with_rosters(stream(until=3.0), WEAK, STRONG), ratings())[-1]
    assert logit(p["p_team0"]) - logit(p["p_model"]) == pytest.approx(
        logit(swapped["p_model"]) - logit(swapped["p_team0"]), abs=1e-4
    )


def test_the_causes_of_a_card_add_up_to_its_shown_change():
    rows = [
        {**r, "p_team0": r["p_model"], "p_shown": r["p_team0"]}
        for r in seconds(with_rosters(fight_stream()), ratings())
    ]
    before, after = rows[0], rows[200]

    split = card_causes(night_shift_model(MODEL), before, after, rows[:201])

    assert sum(split.values()) == pytest.approx(100 * (after["p_shown"] - before["p_shown"]), abs=1e-3)
    assert split[PREGAME_CAUSE] != 0.0


def test_the_causes_split_the_corrected_logit_and_a_moving_slope_is_time():
    """Not only their sum in points: scaled from the uncorrected change, a cause could change sign."""
    corrected = night_shift_model(MODEL)
    rows = seconds(with_rosters(fight_stream()), None)
    before, after = {**rows[0]["features"], "t_s": 600}, {**rows[-1]["features"], "t_s": 660}

    split = causes(corrected, before, after)
    still = causes(corrected, after, {**after, "t_s": 1200})

    change = logit(corrected.predict(after)) - logit(corrected.predict(before))
    assert MODEL.calibrator["slope"] * sum(split.values()) == pytest.approx(change, abs=1e-9)
    assert {cause for cause, x in still.items() if abs(x) > 1e-12} == {"Time"}


def test_cards_and_ticks_print_the_corrected_probability():
    messages = list(pipeline(with_rosters(fight_stream()), MODEL, LOOSE, ratings=ratings()))
    shown = {m["t_s"]: m["p_team0"] for m in messages if m["type"] == "tick"}
    corrected = {r["t_s"]: r["p_team0"] for r in seconds(with_rosters(fight_stream()), ratings())}
    swings = [m for m in messages if m["type"] == "swing"]

    assert swings and shown == corrected
    assert all(m["after"] == shown[m["t_s"]] for m in swings)


def test_the_points_on_a_card_come_from_the_corrected_model():
    rows = {
        r["t_s"]: {**r, "p_team0": r["p_model"], "p_shown": r["p_team0"]}
        for r in seconds(with_rosters(fight_stream()), ratings())
    }
    swings = [
        m for m in pipeline(with_rosters(fight_stream()), MODEL, LOOSE, ratings=ratings()) if m["type"] == "swing"
    ]

    assert swings
    for swing in swings:
        fight = [rows[t] for t in range(swing["start_s"] - 1, swing["t_s"] + 1)]
        split = card_causes(night_shift_model(MODEL), fight[0], fight[-1], fight)
        sign = 1 if swing["card"]["team"] == 0 else -1
        for cause, points in swing["card"]["top_causes"]:
            assert points == pytest.approx(sign * split[cause], abs=0.051)  # shown with one decimal


# When it is on: the same switch as the player ratings


@pytest.mark.parametrize("known, on", [(MIN_RATED - 1, False), (MIN_RATED, True)])
def test_it_needs_six_rated_players(known: int, on: bool):
    events = with_rosters(fight_stream())
    plain, rows = seconds(events, None), seconds(events, ratings(known))

    assert {"night_shift" in r for r in rows} == {on}
    if on:
        assert any(a["p_team0"] != b["p_model"] for a, b in zip(plain, rows))
    else:
        assert rows == plain


@pytest.mark.parametrize("mode", ["Ranked", "Unranked"])
def test_a_public_match_is_untouched_even_with_pregame(tmp_path: Path, mode: str):
    saved = tmp_path / "ratings.json"
    saved.write_text(json.dumps(ratings().to_json()))
    used, note = night_shift_ratings(1, mode, tmp_path / "none.json", saved)
    events = with_rosters(fight_stream())

    assert used is None and "public list" in note
    assert list(pipeline(events, MODEL, LOOSE, ratings=used)) == list(pipeline(events, MODEL, LOOSE))


def test_a_reconnect_keeps_it_on_and_the_percent_does_not_jump():
    """After a reconnect the players come back one by one."""
    back = snapshot(31.0)
    events = with_rosters([*snapshot(0.0), *ticks(0.25, 30.0)])
    events += [event("message", status="connected"), *back, *ticks(31.25, 40.0)]
    events += [*rosters(40.25, STRONG[:2], WEAK[:1]), *ticks(40.25, 50.0), *rosters(50.25), *ticks(50.25, 60.0), end()]
    rows = seconds(events, ratings())

    assert all("night_shift" in r for r in rows)
    assert max(abs(a["p_team0"] - b["p_team0"]) for a, b in zip(rows, rows[1:])) < 0.002


def test_once_on_it_stays_on_for_the_match():
    used = ratings(MIN_RATED)
    assert used.edge(STRONG, WEAK, 0) != 0.0 and used.applied

    used.edge((*STRONG[:5], 901), WEAK, 0)
    assert used.applied


def test_the_edge_follows_a_player_who_is_replaced_once_all_are_back():
    used = ratings()
    before = used.edge(STRONG, WEAK, 0)

    assert used.edge(STRONG[:3], (), 0) == before
    assert used.edge((*STRONG[:5], 901), WEAK, 0) == pytest.approx(before - 0.5 / 6)


def test_the_panel_is_told_when_it_is_on():
    def ticks_of(known: int) -> set:
        messages = pipeline(with_rosters(stream(until=5.0)), MODEL, LOOSE, ratings=ratings(known))
        return {m.get("pregame") for m in messages if m["type"] == "tick"}

    assert ticks_of(12) == {True}
    assert ticks_of(MIN_RATED - 1) == {None}


# When it turns on late: the jump is no change of the game, so nothing is measured across it

SWITCH_S = 300
CONFIG = SwingConfig(
    threshold_pts=8,
    hold_s=5,
    quiet_s=20,
    cooldown_s=60,
    max_fight_s=120,
    mid_boss_settle_s=20,
    objective_settle_s=999,
    lanes_end_cap_s=0,
)


def switched(**kwargs) -> list[dict]:
    """Runner rows whose only change is the correction, on from SWITCH_S: 60% becomes 80%."""
    made = rows_of(step(0.60, 0.80, SWITCH_S), **kwargs)
    return [{**r, "night_shift": True} if r["t_s"] >= SWITCH_S else r for r in made]


def starts(rows: list[dict], config: SwingConfig = CONFIG) -> list[tuple]:
    return [(s.trigger, s.start_s, s.before) for s in detect_swings(rows, config)]


def test_a_fight_under_way_makes_no_card_from_the_jump():
    around = switched(events=(290, 305))

    assert starts([{k: v for k, v in r.items() if k != "night_shift"} for r in around]) == [(None, 290, 0.60)]
    assert starts(around) == []


def test_the_seconds_before_the_jump_do_not_count_as_held():
    """A fight right after it: only seconds of the corrected odds can show that the change held."""
    detector = SwingDetector(CONFIG)
    for r in switched(events=(302,), stop=303):
        detector.feed(r)

    assert [r["t_s"] for r in detector.recent] == [300, 301, 302, 303]


def test_a_rejuvenator_buff_under_way_makes_no_recap():
    def mid_bosses(t: int) -> list[dict]:
        if t < 200:
            return []
        pickups = [3, 0] if t >= 205 else [0, 0]
        return [
            {
                "killed_s": 200,
                "killed_by": 0,
                "claimed_by": 0,
                "pickups": pickups,
                "window_end_s": 385 if t >= 205 else None,
            }
        ]

    around = switched(mid_bosses=mid_bosses)

    assert [s[0] for s in starts([{k: v for k, v in r.items() if k != "night_shift"} for r in around])] == [
        "Rejuv push"
    ]
    assert starts(around) == []


def test_a_rift_under_way_makes_no_recap():
    def rifts(t: int) -> list[dict]:
        return (
            [
                {
                    "appeared_s": 200,
                    "secured_s": 290 if t >= 290 else None,
                    "secured_by": 0 if t >= 290 else None,
                    "souls": [900, 0],
                }
            ]
            if t >= 200
            else []
        )

    around = switched(rifts=rifts)

    assert [s[0] for s in starts([{k: v for k, v in r.items() if k != "night_shift"} for r in around])] == ["Rift"]
    assert starts(around) == []


def test_players_who_arrive_after_the_sixth_move_the_odds_without_a_card():
    """The odds count 8 players from SWITCH_S on and all 12 from 20 s later, in the middle of a fight."""
    made = rows_of(step(0.60, 0.80, SWITCH_S + 20), events=(SWITCH_S + 10, SWITCH_S + 25))
    around = [{**r, "night_shift": 8 if r["t_s"] < SWITCH_S + 20 else 12} for r in made]

    assert starts([{**r, "night_shift": 12} for r in made]) == [(None, SWITCH_S + 10, 0.60)]
    assert starts(around) == []


@pytest.mark.parametrize("gap", [False, True])
def test_the_end_of_lanes_is_measured_from_the_jump(gap: bool):
    """Also when the sixth player is first seen after a reconnect."""
    around = switched()
    if gap:
        around = [r for r in around if not 280 < r["t_s"] < SWITCH_S]
        around.insert(181, {"gap_from_s": 280, "gap_to_s": SWITCH_S})

    assert starts(around, replace(CONFIG, lanes_end_cap_s=350)) == [("End of lanes", SWITCH_S, 0.80)]


def late_sixth_player() -> list:
    """Five rated players from the start; the sixth shows up at 20 s, in the second of a hero death."""
    events = with_rosters(
        stream({20.0: [hero_killed(20.0, victim=107, attacker=101, victim_team=3)]}, until=90.0), STRONG[:5], ()
    )
    late = next(i for i, e in enumerate(events) if e.name == "tick_end" and json.loads(e.data)["game_time"] == 20.0)
    return [*events[:late], *rosters(20.0), *events[late:]]


def test_a_late_sixth_player_gives_no_card_and_no_line_in_the_timeline():
    messages = list(pipeline(late_sixth_player(), MODEL, LOOSE, ratings=ratings()))
    ticks = {m["t_s"]: m for m in messages if m["type"] == "tick"}

    assert "pregame" not in ticks[19] and ticks[20]["pregame"]
    assert ticks[20]["p_team0"] - ticks[19]["p_team0"] > 0.2
    assert not [m for m in messages if m["type"] == "event" and m["t_s"] == 20]
    assert not [m for m in messages if m["type"] == "swing" and m["start_s"] <= 20]


# Replays: only recordings known to be Night Shift games


def recorded(tmp_path: Path, aired: bool) -> Path:
    """A recording whose 12 players all have a rating, watched with the Night Shift odds or without."""
    recording = tmp_path / "157000000.jsonl.gz"
    write_recording(with_rosters(fight_stream()), recording)
    if aired:
        save_ratings(ratings(), aired_ratings_file(recording))
    return recording


@pytest.mark.parametrize("aired", [False, True])
def test_a_replay_with_pregame_changes_only_a_recording_known_to_be_night_shift(tmp_path: Path, capsys, aired: bool):
    """Public recording 157279687 has 7 rated players: the players alone cannot tell."""
    recording = recorded(tmp_path, aired)
    plain, asked = tmp_path / "plain.jsonl", tmp_path / "asked.jsonl"

    live_runner.replay(recording, SHIPPED, plain, fast=True)
    live_runner.replay(recording, SHIPPED, asked, fast=True, pregame=True)

    assert (asked.read_bytes() != plain.read_bytes()) == aired
    assert ("not in the Night Shift history" in capsys.readouterr().err) == (not aired)


@pytest.mark.parametrize("aired", [False, True])
def test_the_server_replays_with_pregame_only_what_is_known_to_be_night_shift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, aired: bool
):
    recording, played = recorded(tmp_path, aired), []

    async def serve_match(events, model, config, settings, port, ratings, from_s):
        played.append(list(pipeline(events, model, config, ratings=ratings)))

    monkeypatch.setattr(stream_server, "serve_match", serve_match)
    for more in ([], ["--pregame"]):
        monkeypatch.setattr("sys.argv", ["stream_server", "--recording", str(recording), "--speed", "1000000", *more])
        stream_server.main()

    assert (played[0] != played[1]) == aired


@pytest.mark.parametrize("aired", [False, True])
def test_the_session_report_lists_the_cards_that_aired(tmp_path: Path, aired: bool):
    recording = recorded(tmp_path, aired)
    shown = pipeline(with_rosters(fight_stream()), MODEL, LOOSE, ratings=ratings() if aired else None)
    cards = [" / ".join(m["card"]["lines"]) for m in shown if m["type"] == "swing"]

    text = session_report.report(157000000, recording, tmp_path / "none", MODEL, LOOSE, None)

    assert cards
    assert [
        line.split(" | ")[1]
        for line in text.splitlines()
        if line.startswith("| ") and " held (" in line or " | yes | " in line
    ] == cards


# Every live path asks the public match list first

LISTED = [{"match_id": 5, "match_mode_parsed": "Ranked"}]
UNLISTED = [{"match_id": 6, "match_mode_parsed": "Ranked"}]


@pytest.fixture(params=["stream_server", "live_runner"])
def live_path(request, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Follows match 5 from the command line with --pregame, by its id or its broadcast URL. Gives
    what it was played with. active is the public match list, or the error that reading it gives."""
    saved = tmp_path / "ratings.json"
    saved.write_text(json.dumps(ratings().to_json()))
    used = []

    def go(active, *more: str):
        def urlopen(asked, timeout):
            if isinstance(active, Exception):
                raise active
            return io.BytesIO(json.dumps(active).encode())

        async def serve_match(*args, ratings, from_s):
            used.append(ratings)

        def run(events, model, ratings):
            used.append(ratings)
            return iter(())

        module = {"stream_server": stream_server, "live_runner": live_runner}[request.param]
        match = ["--match-id", "5"] if request.param == "stream_server" else ["live", "5"]
        monkeypatch.setattr(urllib.request, "urlopen", urlopen)
        monkeypatch.setattr(module, "spectate", lambda match_id: "https://broadcast")
        monkeypatch.setattr(module, "live_events", lambda url: iter(()))
        monkeypatch.setattr(stream_server, "serve_match", serve_match)
        monkeypatch.setattr(live_runner, "run", run)
        monkeypatch.setattr("sys.argv", [request.param, *match, "--ratings", str(saved), *more])
        module.main()
        return used.pop()

    return go


@pytest.mark.parametrize("by", [(), ("--broadcast-url", "https://broadcast")])
def test_every_live_path_leaves_a_public_match_alone(live_path, capsys, by: tuple[str, ...]):
    assert live_path(LISTED, "--pregame", *by) is None
    assert "in the public list (Ranked), so Night Shift odds stay off" in "".join(capsys.readouterr())


@pytest.mark.parametrize("by", [(), ("--broadcast-url", "https://broadcast")])
def test_every_live_path_stays_off_when_the_public_list_cannot_be_read(live_path, capsys, by: tuple[str, ...]):
    assert live_path(urllib.error.URLError("offline"), "--pregame", *by) is None
    assert "the public match list could not be checked" in "".join(capsys.readouterr())


def test_every_live_path_uses_the_night_shift_odds_on_an_unlisted_match(live_path, capsys):
    used = live_path(UNLISTED, "--pregame")

    assert isinstance(used, NightShiftRatings)
    assert used.edge(STRONG, WEAK, 0) == pytest.approx(EDGE)
    assert capsys.readouterr().out == ""


def test_without_pregame_a_live_path_reads_no_list(live_path):
    assert live_path(AssertionError("not needed")) is None


def test_the_shipped_model_holds_no_correction():
    features = seconds(with_rosters(fight_stream()), None)[-1]["features"] | {"t_s": 600}
    before = MODEL.predict(features)

    assert night_shift_model(MODEL).predict(features) != before
    assert MODEL.predict(features) == load(SHIPPED).predict(features) == before
