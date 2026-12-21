import io
import json
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import nullcontext, suppress
from itertools import count
from pathlib import Path

import pytest

from deadlock_winprob.live_events import (
    MAX_RECONNECTS,
    MAX_START_ATTEMPTS,
    SUBSCRIBED_ENTITIES,
    GaveUp,
    RawEvent,
    broadcast_events_url,
    live_events,
    parse_sse,
    read_recording,
    spectate,
    write_recording,
)
from live_fixtures import stream


def test_sse_lines_become_raw_events_with_their_data_untouched():
    lines = [
        ": keep-alive\n",
        "event: message\n",
        'data: {"status":"connected"}\n',
        "\n",
        "event: player_controller_entity_update\n",
        'data: {"tick":5432, "steam_name":"Ünïcode  name"}\n',
        "\n",
        "event: error\n",
        "data: first line\n",
        "data: second line\n",
        "\n",
    ]
    clock = count(100.0, 0.5)

    events = list(parse_sse(lines, clock=lambda: next(clock)))

    assert events == [
        RawEvent("message", '{"status":"connected"}', 100.0),
        RawEvent("player_controller_entity_update", '{"tick":5432, "steam_name":"Ünïcode  name"}', 100.5),
        RawEvent("error", "first line\nsecond line", 101.0),
    ]


# 4. Recorder then replay round-trips every raw event unchanged.


def test_a_recording_round_trips_every_raw_event_unchanged(tmp_path: Path):
    events = [RawEvent(e.name, e.data, 1797710793.25 + i) for i, e in enumerate(stream(until=5.0))]
    events.append(RawEvent("chat_message", '{"text":"gg  \\u00e9\\n"}', 1797710999.125))
    path = tmp_path / "157224732.jsonl.gz"

    write_recording(events, path)

    assert list(read_recording(path)) == events


# The live client retries, but not without end before the match has started streaming.


class FakeServer:
    """Stands in for urllib.request.urlopen: each call plays the next scripted connection."""

    def __init__(self, connections: list[list[bytes] | Exception]):
        self.connections = connections
        self.calls = 0

    def __call__(self, url: str, timeout: float):
        connection = self.connections[min(self.calls, len(self.connections) - 1)]
        self.calls += 1
        if isinstance(connection, Exception):
            raise connection
        return io.BytesIO(b"".join(connection))


def not_available() -> urllib.error.HTTPError:
    return urllib.error.HTTPError("http://localhost:3000", 500, "Demo not available", {}, None)


def test_the_client_stops_after_a_few_attempts_when_the_match_never_streams(monkeypatch: pytest.MonkeyPatch):
    # Each attempt asks the server to spectate the match, and spectating is rate limited.
    server = FakeServer([not_available()])
    monkeypatch.setattr(urllib.request, "urlopen", server)
    monkeypatch.setattr(time, "sleep", lambda s: None)

    with pytest.raises(GaveUp, match="Demo not available"):
        list(live_events("http://localhost:3000/x"))

    assert server.calls == MAX_START_ATTEMPTS


def test_the_client_reconnects_after_a_drop_once_the_match_streams(monkeypatch: pytest.MonkeyPatch):
    first = [b"event: tick_end\n", b'data: {"tick":1}\n', b"\n"]
    last = [b"event: tick_end\n", b'data: {"tick":2}\n', b"\n", b"event: end\n", b"data: end\n", b"\n"]
    server = FakeServer([first, *[not_available()] * MAX_START_ATTEMPTS, last])
    monkeypatch.setattr(urllib.request, "urlopen", server)
    monkeypatch.setattr(time, "sleep", lambda s: None)

    events = list(live_events("http://localhost:3000/x"))

    assert [e.name for e in events] == ["tick_end", "tick_end", "end"]
    assert server.calls == MAX_START_ATTEMPTS + 2


def test_a_server_that_keeps_closing_the_stream_is_given_up_on(monkeypatch: pytest.MonkeyPatch):
    server = FakeServer([[b": keep-alive\n"]])
    monkeypatch.setattr(urllib.request, "urlopen", server)
    monkeypatch.setattr(time, "sleep", lambda s: None)

    with pytest.raises(GaveUp):
        list(live_events("http://localhost:3000/x"))

    assert server.calls == MAX_START_ATTEMPTS


class Clock:
    """Stands in for time.monotonic; a connection moves it on while it streams."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class TimedServer:
    """Each connection sends an event at once and another after its number of seconds, then drops.
    The last one sends `end` too."""

    def __init__(self, clock: Clock, connections_s: list[float]) -> None:
        self.clock, self.connections_s, self.calls = clock, connections_s, 0

    def __call__(self, url: str, timeout: float):
        lasts_s = self.connections_s[self.calls]
        self.calls += 1
        return nullcontext(self.lines(lasts_s))

    def lines(self, lasts_s: float):
        tick = [b"event: tick_end\n", b"data: {}\n", b"\n"]
        yield from tick
        self.clock.now += lasts_s
        yield from tick
        if self.calls == len(self.connections_s):
            yield from [b"event: end\n", b"data: end\n", b"\n"]


@pytest.fixture
def timed(monkeypatch: pytest.MonkeyPatch):
    def start(connections_s: list[float]) -> TimedServer:
        clock = Clock()
        server = TimedServer(clock, connections_s)
        monkeypatch.setattr(time, "monotonic", clock)
        monkeypatch.setattr(time, "sleep", lambda s: None)
        monkeypatch.setattr(urllib.request, "urlopen", server)
        return server

    return start


def test_short_drops_over_a_long_match_do_not_use_up_the_reconnects(timed):
    server = timed([60.0] * (3 * MAX_RECONNECTS))

    events = list(live_events("http://localhost:3000/x"))

    assert events[-1].name == "end"
    assert server.calls == 3 * MAX_RECONNECTS


def test_a_server_that_drops_every_time_is_given_up_on_after_the_reconnects(timed):
    server = timed([59.0] * (3 * MAX_RECONNECTS))

    with pytest.raises(GaveUp):
        list(live_events("http://localhost:3000/x"))

    assert server.calls == 1 + MAX_RECONNECTS


def test_a_long_connection_gives_the_reconnects_back_and_no_more(timed):
    server = timed([0.0] * 15 + [60.0] + [0.0] * (3 * MAX_RECONNECTS))

    with pytest.raises(GaveUp):
        list(live_events("http://localhost:3000/x"))

    assert server.calls == 16 + MAX_RECONNECTS


# A real server that is cut, chunked as the live-events server sends its stream.


def chunk(body: bytes) -> bytes:
    return b"%x\r\n%s\r\n" % (len(body), body)


TICK = b'event: tick_end\ndata: {"tick":1}\n\n'
NAME = 'event: player_controller_entity_update\ndata: {"steam_name":"\u00c9'.encode()
CUTS = {
    "between chunks": chunk(TICK),
    "inside a chunk": chunk(TICK) + chunk(TICK * 9)[:30],
    "inside a chunk size": chunk(TICK) + b"1",
    "inside a character": chunk(TICK) + chunk(NAME[:-1]) + b"0\r\n\r\n",
}


@pytest.fixture
def cut_server():
    """Starts a server on a free port that answers each connection with the next body, then closes it."""
    listeners = []

    def start(bodies: list[bytes]) -> str:
        listener = socket.create_server(("127.0.0.1", 0))
        listeners.append(listener)

        def answer() -> None:
            for body in bodies:
                with suppress(OSError), listener.accept()[0] as connection:  # the test may be over
                    connection.recv(65536)
                    connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nTransfer-Encoding: chunked\r\n\r\n" + body)

        threading.Thread(target=answer, daemon=True).start()
        return f"http://127.0.0.1:{listener.getsockname()[1]}/x"

    yield start
    for listener in listeners:
        listener.close()


@pytest.mark.parametrize("cut", CUTS)
def test_a_stream_cut_anywhere_is_followed_again(cut_server, monkeypatch: pytest.MonkeyPatch, cut):
    monkeypatch.setattr(time, "sleep", lambda s: None)
    url = cut_server([CUTS[cut], chunk(TICK) + chunk(b"event: end\ndata: end\n\n") + b"0\r\n\r\n"])

    assert [e.name for e in live_events(url)] == ["tick_end", "tick_end", "end"]


def test_a_match_that_never_streams_leaves_no_recording(tmp_path: Path):
    def never_streams():
        raise GaveUp("gave up after 3 attempts: HTTP 500 Demo not available")
        yield

    path = tmp_path / "recordings" / "1.jsonl.gz"
    with pytest.raises(GaveUp):
        write_recording(never_streams(), path)

    assert not path.exists()


def test_spectating_asks_the_api_once_for_the_broadcast_url(monkeypatch: pytest.MonkeyPatch):
    asked = []

    def urlopen(request: urllib.request.Request, timeout: float):
        asked.append(request.full_url)
        return io.BytesIO(json.dumps({"broadcast_url": "https://dist1-ord1.steamcontent.com/tv/18895867"}).encode())

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)

    assert spectate(157337251) == "https://dist1-ord1.steamcontent.com/tv/18895867"
    assert asked == ["https://api.deadlock-api.com/v1/matches/157337251/live/url"]


def test_the_events_url_reads_a_broadcast_and_so_never_spectates():
    url = broadcast_events_url("https://dist1-ord1.steamcontent.com/tv/18895867", "http://localhost:3000")
    parts = urllib.parse.urlsplit(url)
    query = urllib.parse.parse_qs(parts.query)

    assert (parts.netloc, parts.path) == ("localhost:3000", "/v1/live/demo/events")
    assert query["broadcast_url"] == ["https://dist1-ord1.steamcontent.com/tv/18895867"]
    assert query["subscribed_entities"] == [",".join(SUBSCRIBED_ENTITIES)]
