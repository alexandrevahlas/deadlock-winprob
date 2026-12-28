"""Lining up with the stream and notes while watching."""

import json

import pytest

from deadlock_winprob.delivery import StreamSettings
from deadlock_winprob.stream_server import StreamServer, describe_offset, parse_clock, sync_offset


def test_a_feed_behind_the_stream_gives_a_positive_offset_and_no_delay():
    assert sync_offset(stream_clock_s=754, feed_clock_s=700) == {"offset_s": 54, "suggested_delay_s": 0.0}


def test_a_feed_ahead_of_the_stream_suggests_that_much_delay():
    assert sync_offset(stream_clock_s=700, feed_clock_s=730) == {"offset_s": -30, "suggested_delay_s": 30}


@pytest.mark.parametrize("text,seconds", [("12:34", 754), ("0:05", 5), ("754", 754), ("2:03", 123)])
def test_a_clock_is_read_as_typed(text, seconds):
    assert parse_clock(text) == seconds


def server(path, clock=lambda: 1000.0):
    s = StreamServer(StreamSettings(), notes=path, wall_clock=clock)
    s.heard(tick=700 * 64)
    s.publish({"type": "tick", "t_s": 700, "p_team0": 0.61, "odds": ""})
    s.publish(
        {
            "type": "swing",
            "id": "swing-690-Walker",
            "on_air": True,
            "card": {"lines": ["Amber 50% → 61%", "Walker down"]},
        }
    )
    return s


def read(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_a_note_is_saved_with_game_time_wall_time_the_percent_and_the_last_card(tmp_path):
    notes = tmp_path / "1.notes.jsonl"

    server(notes).command({"cmd": "note", "value": {"kind": "card wrong", "text": "it was a steal"}})

    assert read(notes) == [
        {
            "kind": "card wrong",
            "text": "it was a steal",
            "game_s": 700,
            "wall_time": 1000.0,
            "p_team0": 0.61,
            "last_card": {"id": "swing-690-Walker", "lines": ["Amber 50% → 61%", "Walker down"]},
        }
    ]


def test_notes_survive_a_restart_and_a_sync_is_noted(tmp_path):
    notes = tmp_path / "1.notes.jsonl"
    server(notes).command({"cmd": "note", "value": {"kind": "card right"}})

    restarted = server(notes, clock=lambda: 2000.0)
    restarted.command({"cmd": "sync", "value": "12:34"})
    restarted.command({"cmd": "note", "value": {"kind": "not a kind"}})

    saved = read(notes)
    assert [n["kind"] for n in saved] == ["card right", "sync"]
    assert saved[1]["offset_s"] == 54 and saved[1]["wall_time"] == 2000.0


def test_the_offset_is_told_in_words_with_its_sign():
    assert describe_offset(54) == "feed 54 s behind the stream"
    assert describe_offset(-17) == "feed 17 s ahead of the stream: overlay delay 17 s"


def test_a_sync_clock_that_is_not_a_number_writes_no_note(tmp_path):
    notes = tmp_path / "1.notes.jsonl"
    live = server(notes, clock=lambda: 2000.0)
    live.command({"cmd": "sync", "value": "12:34"})

    for typed in ("nan", "1e400", "-inf"):
        live.command({"cmd": "sync", "value": typed})

    assert [n["kind"] for n in read(notes)] == ["sync"]
