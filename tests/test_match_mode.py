"""The feed's own match mode: the Night Shift odds never touch a match that is not a private lobby, in
the public list or not. Read in replays: 2 in a Night Shift game (156423701), 4 in a ranked match
(155728129), 1 in an unranked one (155999998)."""

import json
import threading
from pathlib import Path

import pytest
from live_fixtures import end, entity, event, snapshot, stream, ticks
from test_delivery import LOOSE, fight_stream
from test_night_shift_correction import MODEL, SHIPPED, ratings, rosters, seconds, with_rosters
from test_pregame import FIXTURE

from deadlock_winprob import live_runner, session_report, stream_server
from deadlock_winprob.delivery import pipeline
from deadlock_winprob.live_events import write_recording
from deadlock_winprob.pregame import aired_ratings_file, ratings_for_recording, read_history, save_ratings
from deadlock_winprob.viewer_session import Roster, run_feed

PUBLIC = [1, 4]  # unranked, ranked
PRIVATE_LOBBY = 2


def with_mode(events: list, mode: int | None, game_time: float = 0.0) -> list:
    """The stream with the match mode in its opening game rules, as the live server sends it."""
    at = next(i for i, e in enumerate(events) if e.name == "tick_end" and json.loads(e.data)["game_time"] == game_time)
    return [*events[:at], entity("game_rules_proxy", "update", game_time, 60, match_mode=mode), *events[at:]]


# Live


@pytest.mark.parametrize("mode", PUBLIC)
def test_a_public_match_missing_from_the_list_is_untouched(mode: int):
    """All 12 players have a rating, so only the feed can tell."""
    events = with_mode(with_rosters(fight_stream()), mode)

    assert seconds(events, ratings()) == seconds(events, None)
    assert list(pipeline(events, MODEL, LOOSE, ratings=ratings())) == list(pipeline(events, MODEL, LOOSE))


@pytest.mark.parametrize("mode", [PRIVATE_LOBBY, None, 0])
def test_a_private_lobby_and_a_feed_without_the_mode_keep_the_rule_of_today(mode: int | None):
    """None: a recording made before, or a live server that was not rebuilt. 0 is "invalid": not set yet."""
    events = with_mode(with_rosters(fight_stream()), mode)

    assert all("night_shift" in r for r in seconds(events, ratings()))
    assert not any("night_shift" in r for r in seconds(events, ratings(known=5)))


@pytest.mark.parametrize("mode, on", [(PRIVATE_LOBBY, True), (4, False)])
def test_a_mode_that_is_not_set_yet_is_replaced_by_the_real_one(mode: int, on: bool):
    events = with_mode(with_mode(with_rosters(fight_stream()), 0), mode, game_time=2.0)

    assert {"night_shift" in r for r in seconds(events, ratings()) if r["t_s"] >= 2} == {on}


def test_an_unknown_mode_stays_off():
    events = with_mode(with_rosters(fight_stream()), 9)

    assert not any("night_shift" in r for r in seconds(events, ratings()))


def test_a_public_match_stays_off_after_a_reconnect_that_has_not_sent_the_mode_yet():
    events = with_mode(with_rosters([*snapshot(0.0), *ticks(0.25, 30.0)]), 4)
    events += [event("message", status="connected"), *snapshot(31.0), *rosters(31.0), *ticks(31.25, 40.0), end()]

    assert not any("night_shift" in r for r in seconds(events, ratings()))


def test_a_mode_that_arrives_late_turns_the_odds_off_and_the_jump_makes_no_card():
    events = with_mode(with_rosters(fight_stream()), 4, game_time=12.0)
    rows = seconds(events, ratings())
    messages = list(pipeline(events, MODEL, LOOSE, ratings=ratings()))

    assert [r["t_s"] for r in rows if "night_shift" in r] == list(range(12))
    assert not [m for m in messages if m["type"] == "swing" and m["start_s"] <= 12 <= m["t_s"]]
    assert not [m for m in messages if m["type"] == "event" and m["t_s"] == 12]


@pytest.mark.parametrize(
    "mode, said",
    [(4, {"type": "ratings", "applied": False, "public": True}), (PRIVATE_LOBBY, {"type": "ratings", "applied": True})],
)
def test_the_viewer_is_told_that_the_feed_ruled_the_odds_out(mode: int, said: dict):
    published: list[dict] = []
    events = with_mode(with_rosters(stream(until=5.0)), mode)

    run_feed(events, MODEL, LOOSE, ratings(), Roster({}), threading.Event(), published.append)

    assert [m for m in published if m["type"] == "ratings"] == [said]


# Recordings


def test_a_public_recording_saved_with_ratings_replays_without_them(tmp_path: Path):
    """`watch --pregame` on a public match that was not in the list."""
    recording = tmp_path / "157000000.jsonl.gz"
    write_recording(with_mode(with_rosters(fight_stream()), 4), recording)
    save_ratings(ratings(), aired_ratings_file(recording))
    plain, asked = tmp_path / "plain.jsonl", tmp_path / "asked.jsonl"

    live_runner.replay(recording, SHIPPED, plain, fast=True)
    live_runner.replay(recording, SHIPPED, asked, fast=True, pregame=True)

    assert asked.read_bytes() == plain.read_bytes()


DAMAGED = [
    "",
    '{"k": 0.3, "play',
    "[]",
    '{"k": 0.3}',
    '{"k": 0.3, "half_life_days": null, "players": {"1": [0.5, 1e999]}}',
]


def damaged(tmp_path: Path, saved: str) -> Path:
    recording = tmp_path / "157000000.jsonl.gz"
    write_recording(with_rosters(fight_stream()), recording)
    aired_ratings_file(recording).write_text(saved)
    return recording


@pytest.mark.parametrize("saved", DAMAGED)
def test_a_session_report_with_a_damaged_ratings_file_names_it_and_goes_on(tmp_path: Path, capsys, saved: str):
    recording = damaged(tmp_path, saved)

    text = session_report.report(157000000, recording, tmp_path / "none", MODEL, LOOSE, None)

    assert (
        capsys.readouterr().err
        == f"The cards are listed without the Night Shift odds: {aired_ratings_file(recording)} cannot be read.\n"
    )
    aired_ratings_file(recording).unlink()
    assert text == session_report.report(157000000, recording, tmp_path / "none", MODEL, LOOSE, None)


@pytest.mark.parametrize("saved", DAMAGED)
def test_a_replay_with_a_damaged_ratings_file_gives_that_reason_only(tmp_path: Path, capsys, saved: str):
    recording = damaged(tmp_path, saved)
    plain, asked = tmp_path / "plain.jsonl", tmp_path / "asked.jsonl"

    live_runner.replay(recording, SHIPPED, plain, fast=True)
    live_runner.replay(recording, SHIPPED, asked, fast=True, pregame=True)

    assert asked.read_bytes() == plain.read_bytes()
    assert capsys.readouterr().err == f"Night Shift odds stay off: {aired_ratings_file(recording)} cannot be read.\n"


def test_the_server_names_a_damaged_ratings_file_once(tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch):
    recording, used = damaged(tmp_path, "{"), []

    async def serve_match(*args, ratings, from_s):
        used.append(ratings)

    monkeypatch.setattr(stream_server, "serve_match", serve_match)
    monkeypatch.setattr("sys.argv", ["stream_server", "--recording", str(recording), "--pregame"])
    stream_server.main()

    assert used == [None]
    assert capsys.readouterr().out == f"Night Shift odds stay off: {aired_ratings_file(recording)} cannot be read.\n"


def test_a_damaged_file_of_a_game_in_the_history_is_replaced_by_the_games_before_it(tmp_path: Path):
    history = tmp_path / "games.json"
    history.write_text(json.dumps([json.loads(FIXTURE.read_text())]))
    game = read_history(history)[0]
    recording = tmp_path / f"{game.match_id}.jsonl.gz"
    aired_ratings_file(recording).write_text("")

    used, note = ratings_for_recording(recording, history)

    assert used is not None
    assert note == f"{aired_ratings_file(recording)} cannot be read: the ratings come from the games before this match."


# The live server's patches


def test_both_server_patches_send_the_match_mode():
    """replay-events.patch goes on top of live-events.patch, so only the first one adds the field."""
    server = Path(__file__).resolve().parents[1] / "server"
    live, replay = (server / "live-events.patch").read_text(), (server / "replay-events.patch").read_text()

    assert '+pub(super) const MATCH_MODE_HASH: u64 = fkey_from_path(&["m_pGameRules", "m_eMatchMode"]);' in live
    assert "+            match_mode: entity.get_value(&MATCH_MODE_HASH)," in live
    assert "MATCH_MODE_HASH" not in replay


def test_the_live_server_asks_again_for_the_same_piece_and_never_takes_a_cut_for_the_end():
    """A silence of 60 s in the feed was a dead request that nobody gave up on."""
    patch = (Path(__file__).resolve().parents[1] / "server" / "live-events.patch").read_text()

    assert (
        "+            .connect_timeout(Duration::from_secs(3))\n+            .read_timeout(Duration::from_secs(5))"
        in patch
    )
    assert (
        "+const MAX_TRANSIENT_RETRIES: u32 = 300;" in patch
        and "+const TRANSIENT_RETRY_MAX_DELAY: Duration = Duration::from_secs(2);" in patch
    )
    assert "+const MAX_DELTAFRAME_RETRIES: u32 = 120;" in patch  # 60 s for a piece that is not there yet
    assert "+const DELTAFRAME_RETRY_DELAY: Duration = Duration::from_millis(500);" in patch
    assert "-                    BroadcastHttpClientError::StatusCode(http::StatusCode::NOT_FOUND) => None," in patch
