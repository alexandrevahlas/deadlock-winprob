"""Raw events from the deadlock-live-events server: SSE parsing, the live client and recordings."""

import gzip
import itertools
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

DEFAULT_SERVER = "http://localhost:3000"
# Entity types the state tracker reads. Everything else is left out of the stream.
SUBSCRIBED_ENTITIES = (
    "game_rules_proxy",
    "player_controller",
    "player_pawn",
    "trooper_boss",
    "boss_tier2",
    "destroyable_building",
    "boss_tier3",
)
RECONNECT_WAIT_S = 5.0
MAX_RECONNECTS = 20
# Before the first event, each attempt makes the server spectate the match, which is rate limited
# (6 an hour), so a match that does not stream is given up on quickly.
MAX_START_ATTEMPTS = 3
START_RETRY_WAIT_S = 60.0


class GaveUp(RuntimeError):
    """The live client stopped retrying."""


@dataclass(frozen=True)
class RawEvent:
    """One SSE event as received: its name, its data untouched, and the local receive time."""

    name: str
    data: str
    received: float


def parse_sse(lines: Iterable[str], clock: Callable[[], float] = time.time) -> Iterator[RawEvent]:
    """Server-sent events from text lines. Comments are skipped; multi-line data is joined with newlines."""
    name = "message"
    data: list[str] = []
    for raw in lines:
        line = raw.rstrip("\r\n")
        if not line:
            if data:
                yield RawEvent(name, "\n".join(data), clock())
            name, data = "message", []
        elif line.startswith(":"):
            continue
        else:
            field, _, value = line.partition(":")
            value = value[1:] if value.startswith(" ") else value
            if field == "event":
                name = value
            elif field == "data":
                data.append(value)


def events_url(match_id: int, server: str = DEFAULT_SERVER) -> str:
    entities = ",".join(SUBSCRIBED_ENTITIES)
    return f"{server}/v1/matches/{match_id}/live/demo/events?subscribed_entities={entities}"


def broadcast_url(url: str, server: str = DEFAULT_SERVER) -> str:
    """Events URL for a broadcast URL instead of a match id."""
    query = urllib.parse.urlencode({"broadcast_url": url, "subscribed_entities": ",".join(SUBSCRIBED_ENTITIES)})
    return f"{server}/v1/live/demo/events?{query}"


def live_events(url: str, max_reconnects: int = MAX_RECONNECTS) -> Iterator[RawEvent]:
    """Events from the server until `end`. A dropped connection is retried; the server then resends
    a full snapshot, and the state tracker reports the missing ticks as a gap."""
    attempts = 0
    streamed = False
    while True:
        attempts += 1
        try:
            with urllib.request.urlopen(url, timeout=120) as response:
                lines = (line.decode("utf-8") for line in response)
                for event in parse_sse(lines):
                    streamed = True
                    yield event
                    if event.name == "end":
                        return
            problem = "the stream closed before end"
        except urllib.error.HTTPError as error:
            problem = f"HTTP {error.code} {error.reason}"
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            problem = str(error)
        if attempts >= (max_reconnects + 1 if streamed else MAX_START_ATTEMPTS):
            raise GaveUp(f"gave up after {attempts} attempts: {problem}")
        time.sleep(RECONNECT_WAIT_S if streamed else START_RETRY_WAIT_S)


def write_recording(events: Iterable[RawEvent], path: Path) -> None:
    """Write events as gzipped JSON lines, one per event, flushed as they arrive.

    The file is created at the first event, so a match that never streams leaves no file.
    """
    events = iter(events)
    first = next(events, None)
    if first is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        for event in itertools.chain([first], events):
            f.write(json.dumps({"name": event.name, "data": event.data, "received": event.received}, ensure_ascii=False))
            f.write("\n")
            f.flush()


def read_recording(path: Path) -> Iterator[RawEvent]:
    """Events of a recording. A file cut off mid-write (a recorder that was killed) ends at its last whole line."""
    with gzip.open(path, "rt", encoding="utf-8") as f:
        try:
            for line in f:
                if line.endswith("\n"):
                    row = json.loads(line)
                    yield RawEvent(row["name"], row["data"], row["received"])
        except EOFError:
            return
