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
    SUBSCRIBED_ENTITIES,
    TROUBLE,
    GaveUp,
    RawEvent,
    broadcast_events_url,
    live_events,
    not_sent,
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


# Recorder then replay round-trips every raw event unchanged.


def test_a_recording_round_trips_every_raw_event_unchanged(tmp_path: Path):
    events = [RawEvent(e.name, e.data, 1797710793.25 + i) for i, e in enumerate(stream(until=5.0))]
    events.append(RawEvent("chat_message", '{"text":"gg  \\u00e9\\n"}', 1797710999.125))
    path = tmp_path / "157224732.jsonl.gz"

    write_recording(events, path)

    assert list(read_recording(path)) == events


# The live client retries (test_live_events_retry.py has the rest).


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


def test_the_client_reconnects_after_a_drop_once_the_match_streams(monkeypatch: pytest.MonkeyPatch):
    first = [b"event: tick_end\n", b'data: {"tick":1}\n', b"\n"]
    last = [b"event: tick_end\n", b'data: {"tick":2}\n', b"\n", b"event: end\n", b"data: end\n", b"\n"]
    server = FakeServer([first, *[not_available()] * 3, last])
    monkeypatch.setattr(urllib.request, "urlopen", server)
    monkeypatch.setattr(time, "sleep", lambda s: None)

    events = list(live_events("http://localhost:3000/x"))

    assert [e.name for e in events if e.name != TROUBLE] == ["tick_end", "tick_end", "end"]
    assert server.calls == 5


# Valve is asked directly whether it has a match that has not started


@pytest.mark.parametrize(("answer", "says_no"), [
    (nullcontext(), False), (urllib.error.HTTPError("", 404, "Broadcast has not started yet", {}, None), True),
    (urllib.error.HTTPError("", 405, "Method Not Allowed", {}, None), True),
    (urllib.error.HTTPError("", 503, "", {}, None), False), (TimeoutError(), False), (urllib.error.URLError("no network"), False),
], ids=["there", "404", "405", "503", "too long", "no network"])  # fmt: skip
def test_only_a_404_or_a_405_of_valve_says_that_the_match_is_not_sent(monkeypatch: pytest.MonkeyPatch, answer, says_no):
    asked = []

    def urlopen(request, timeout):
        asked.append((request.get_method(), request.full_url))
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)

    assert not_sent(broadcast_events_url("http://dist1-ord1.steamcontent.com/tv/159433948_861408495")) is says_no
    assert asked == [("HEAD", "http://dist1-ord1.steamcontent.com/tv/159433948_861408495/sync")]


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
                    connection.sendall(
                        b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nTransfer-Encoding: chunked\r\n\r\n"
                        + body
                    )

        threading.Thread(target=answer, daemon=True).start()
        return f"http://127.0.0.1:{listener.getsockname()[1]}/x"

    yield start
    for listener in listeners:
        listener.close()


@pytest.mark.parametrize("cut", CUTS)
def test_a_stream_cut_anywhere_is_followed_again(cut_server, monkeypatch: pytest.MonkeyPatch, cut):
    monkeypatch.setattr(time, "sleep", lambda s: None)
    url = cut_server([CUTS[cut], chunk(TICK) + chunk(b"event: end\ndata: end\n\n") + b"0\r\n\r\n"])

    assert [e.name for e in live_events(url) if e.name != TROUBLE] == ["tick_end", "tick_end", "end"]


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
