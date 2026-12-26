"""A recording started at a chosen game time: --from 12:34."""

import asyncio
import json
import threading
from pathlib import Path

import pytest

from deadlock_winprob import live_runner, stream_server
from deadlock_winprob.live_events import RawEvent, write_recording
from deadlock_winprob.live_runner import paced
from deadlock_winprob.stream_server import feed
from live_fixtures import building, buildings, stream, tick_end
from test_delivery import LOOSE, MODEL


def two_walkers() -> list[RawEvent]:
    """Team0 takes a Walker at 130, Team1 one at 200."""
    changes = {}
    for t, team in ((130.0, 3), (200.0, 2)):
        _, index, lane = next(b for b in buildings(team) if b[0] == "boss_tier2")
        changes[t] = [building("boss_tier2", t, index, team, lane, 0)]
    return stream(changes, until=260.0)


class Loop:
    def call_soon_threadsafe(self, call, *args):
        call(*args)


class Screen:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def names(self) -> tuple[str, str]:
        return "Amber", "Sapphire"

    def heard(self, paused=None, tick=None) -> None: ...
    def trouble(self, text) -> None: ...
    def seen(self, players) -> None: ...

    def publish(self, message: dict) -> None:
        self.sent.append(message)


def sent(from_s: float) -> list[dict]:
    screen = Screen()
    feed(screen, Loop(), two_walkers(), MODEL, LOOSE, from_s=from_s)
    return screen.sent


def cards(messages: list[dict]) -> list[dict]:
    return [m for m in messages if m["type"] == "swing"]


def test_only_the_cards_from_that_time_are_sent_and_they_are_those_of_a_full_run():
    full = sent(0)
    first, second = cards(full)
    assert first["on_air"] and second["on_air"]

    for from_s, expected in ((first["t_s"], [first, second]), (first["t_s"] + 1, [second]), (second["t_s"] + 1, [])):
        started = sent(from_s)

        assert cards(started) == expected
        assert [m for m in started if m["type"] != "swing"] == [m for m in full if m["type"] != "swing"]


@pytest.fixture
def slept(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """A clock that only moves when the program sleeps."""
    waits: list[float] = []
    monkeypatch.setattr(live_runner.time, "monotonic", lambda: sum(waits))
    monkeypatch.setattr(live_runner.time, "sleep", waits.append)
    return waits


def test_what_comes_before_that_time_is_read_without_waiting(slept):
    events = [RawEvent("tick_end", tick_end(t).data, 1000.0 + t) for t in range(10)]

    before = [(event, sum(slept)) for event in paced(events, 2, from_s=6)]

    assert [event for event, _ in before] == events
    assert [waited for _, waited in before] == [0, 0, 0, 0, 0, 0, 0, 0, 0.5, 1]  # second 7 starts the clock


def test_without_a_time_everything_is_paced(slept):
    events = [RawEvent("tick_end", tick_end(t).data, 1000.0 + t) for t in range(4)]

    assert len(list(paced(events, 1))) == 4
    assert sum(slept) == 3


def test_a_tick_without_a_game_time_is_still_before_it(slept):
    events = [
        RawEvent("tick_end", json.dumps({"tick": 1, "game_time": None}), 0.0),
        RawEvent("tick_end", tick_end(5).data, 50.0),
    ]

    assert list(paced(events, 1, from_s=5)) == events
    assert slept == []


@pytest.mark.parametrize(("asked", "expected"), [([], 0), (["--from", "13:00"], 780), (["--from", "780"], 780)])
def test_the_server_takes_a_game_clock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asked, expected):
    recording, paced_from, fed_from = tmp_path / "1.jsonl.gz", [], []
    write_recording(two_walkers(), recording)
    fed = threading.Event()

    def feed(*args):
        fed_from.append(args[-1])
        fed.set()

    async def release_loop(server):
        await asyncio.to_thread(fed.wait, 5)

    monkeypatch.setattr(stream_server, "paced", lambda events, speed, from_s: paced_from.append(from_s) or [])
    monkeypatch.setattr(stream_server, "feed", feed)
    monkeypatch.setattr(stream_server.StreamServer, "release_loop", release_loop)
    monkeypatch.setattr("sys.argv", ["stream_server", "--recording", str(recording), "--port", "0", *asked])
    stream_server.main()

    assert paced_from == [expected]
    assert fed_from == [expected]


def test_a_time_that_is_no_clock_is_refused(monkeypatch: pytest.MonkeyPatch, capsys):
    monkeypatch.setattr("sys.argv", ["stream_server", "--recording", "x.jsonl.gz", "--from", "soon"])

    with pytest.raises(SystemExit):
        stream_server.parse_args()

    assert "--from" in capsys.readouterr().err


def test_a_live_match_cannot_start_from_a_time(monkeypatch: pytest.MonkeyPatch, capsys):
    monkeypatch.setattr("sys.argv", ["stream_server", "--match-id", "158000001", "--from", "13:00"])

    with pytest.raises(SystemExit):
        stream_server.parse_args()

    assert "--from needs --recording" in capsys.readouterr().err
