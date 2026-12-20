"""Full match replays: find them on Valve's replay servers, download them, and read them through
the live-events server as the same events a live match sends.

Valve keeps a replay for about 30 days. Its address needs the match's cluster and replay salt,
which the dump's match_salts table has. The server's replay route (server/live-events.patch)
parses a replay file from its /replays folder with the same code as a live broadcast, so a
replay gives the same GameStates as watching the match live.
"""

import bz2
import json
import re
import threading
import urllib.parse
import urllib.request
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
import zstandard

from deadlock_winprob.features import GameState, features
from deadlock_winprob.live_events import SUBSCRIBED_ENTITIES, RawEvent, parse_sse
from deadlock_winprob.live_state import End, Gap, timeline

REPLAY_URL = "http://replay{cluster_id}.valve.net/1422450/{match_id}_{salt}.dem.bz2"
REPLAY_SERVER = "http://localhost:3100"
DOWNLOAD_PARTS = 8  # ranged requests per replay; one stream gets a quarter of the bandwidth
ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"  # newer replays are zstd despite the .bz2 name
USER_AGENT = "deadlock-winprob"


def salt_urls(manifest: dict[str, Any]) -> list[str]:
    """The dump's match_salts files."""
    return [f"{manifest['public_url']}/{f['key']}" for f in manifest["tables"]["match_salts"]["files"]]


def read_salts(con: duckdb.DuckDBPyConnection, urls: list[str], match_ids: Iterable[int]) -> dict[int, tuple[int, int]]:
    """(cluster_id, replay_salt) of each match that has both. Matches without them have no replay."""
    con.execute("CREATE OR REPLACE TEMP TABLE wanted_salts (match_id UBIGINT)")
    con.executemany("INSERT INTO wanted_salts VALUES (?)", [(m,) for m in sorted(set(match_ids))])
    rows = con.execute(
        """SELECT match_id, any_value(cluster_id), any_value(replay_salt)
           FROM read_parquet($urls)
           WHERE match_id IN (SELECT match_id FROM wanted_salts)
             AND cluster_id IS NOT NULL AND replay_salt IS NOT NULL
           GROUP BY match_id""",
        {"urls": urls},
    ).fetchall()
    return {match_id: (cluster_id, salt) for match_id, cluster_id, salt in rows}


def replay_url(match_id: int, cluster_id: int, salt: int) -> str:
    return REPLAY_URL.format(cluster_id=cluster_id, match_id=match_id, salt=salt)


def _get(url: str, headers: dict[str, str]) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **headers})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def download(url: str, parts: int = DOWNLOAD_PARTS) -> bytes:
    """A whole replay, fetched in `parts` ranged requests at once. Raises HTTPError 404 once
    Valve has deleted it."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Range": "bytes=0-0"})
    with urllib.request.urlopen(request, timeout=60) as response:
        size = int(response.headers["Content-Range"].rsplit("/", 1)[1])
    chunk = -(-size // parts)
    pieces: list[bytes | BaseException] = [b""] * parts

    def fetch(i: int) -> None:
        try:
            pieces[i] = _get(url, {"Range": f"bytes={i * chunk}-{min(size, (i + 1) * chunk) - 1}"})
        except BaseException as error:  # re-raised below, in the caller's thread
            pieces[i] = error

    threads = [threading.Thread(target=fetch, args=(i,)) for i in range(parts)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    for piece in pieces:
        if isinstance(piece, BaseException):
            raise piece
    data = b"".join(piece for piece in pieces if isinstance(piece, bytes))
    if len(data) != size:
        raise OSError(f"replay download is {len(data)} bytes, expected {size}")
    return data


def decompress(data: bytes, path: Path) -> None:
    """Write the replay file inside a download (zstd, or bzip2 for replays before July 2026)."""
    tmp = path.with_suffix(".tmp")
    with tmp.open("wb") as out:
        if data.startswith(ZSTD_MAGIC):
            zstandard.ZstdDecompressor().copy_stream(_Reader(data), out)
        else:
            out.write(bz2.decompress(data))
    tmp.rename(path)


@dataclass
class _Reader:
    data: bytes
    position: int = 0

    def read(self, size: int = -1) -> bytes:
        end = len(self.data) if size < 0 else self.position + size
        chunk = self.data[self.position : end]
        self.position += len(chunk)
        return chunk


def replay_events(file_name: str, server: str = REPLAY_SERVER) -> Iterator[RawEvent]:
    """Events of a replay file in the server's /replays folder, until `end` or `error`."""
    query = urllib.parse.urlencode({"file": file_name, "subscribed_entities": ",".join(SUBSCRIBED_ENTITIES)})
    with urllib.request.urlopen(f"{server}/v1/replay/events?{query}", timeout=600) as response:
        for event in parse_sse(line.decode("utf-8") for line in response):
            yield event
            if event.name in ("end", "error"):
                return


def replay_clock(events: Iterable[RawEvent]) -> Iterator[RawEvent]:
    """Events with the game time of a replay put right.

    The server computes game_time as tick time minus the game rules' game_start_time, which is
    right for a broadcast. A replay's tick 0 is already the game start, so the subtraction makes
    it early by game_start_time; it is added back on every tick_end, the only event the timeline
    reads the time from.
    """
    start = 0.0
    for event in events:
        if event.name.startswith("game_rules_proxy_entity"):
            data = json.loads(event.data)
            if isinstance(data.get("game_start_time"), (int, float)):
                start = float(data["game_start_time"])
        elif event.name == "tick_end" and start:
            data = json.loads(event.data)
            if isinstance(data.get("game_time"), (int, float)):
                data["game_time"] += start
                event = RawEvent(event.name, json.dumps(data), event.received)
        yield event


ENTITY_INDEX = re.compile(r'"entity_index":(\d+)')


def last_update_per_second(events: Iterable[RawEvent]) -> Iterator[RawEvent]:
    """Events with each entity's updates thinned to its last one in each second of game time.

    A replay sends every entity every tick (64 a second), and an update carries the entity's whole
    state, while the timeline writes one GameState per second. Keeping only each entity's last
    update of a second leaves the state at the end of every second as it was, at a fraction of
    the decoding. Creates, deletes, tick_end and every other event are kept, in order.
    """
    second_events: list[RawEvent] = []
    tick_events: list[RawEvent] = []
    second: int | None = None
    for event in events:
        tick_events.append(event)
        if event.name != "tick_end":
            continue
        data = json.loads(event.data)
        game_time = data.get("game_time")
        tick_second = int(game_time // 1) if isinstance(game_time, (int, float)) else second
        if tick_second != second:
            yield from _keep_last_updates(second_events)
            second_events, second = [], tick_second
        second_events += tick_events
        tick_events = []
    yield from _keep_last_updates(second_events + tick_events)


def _keep_last_updates(events: list[RawEvent]) -> list[RawEvent]:
    seen: set[tuple[str, str]] = set()
    kept: list[RawEvent] = []
    for event in reversed(events):
        if event.name.endswith("_entity_update"):
            match = ENTITY_INDEX.search(event.data)
            if match is not None:
                key = (event.name, match.group(1))
                if key in seen:
                    continue
                seen.add(key)
        kept.append(event)
    kept.reverse()
    return kept


@dataclass
class ReplayStates:
    """Features of every second of a replay, and how the replay ended."""

    seconds: dict[int, dict[str, Any]] = field(default_factory=dict)
    gaps: list[tuple[int, int]] = field(default_factory=list)
    winner: int | None = None
    error: str | None = None


def replay_states(events: Iterable[RawEvent]) -> ReplayStates:
    """Run replay events through the live timeline and the shared feature function."""
    out = ReplayStates()
    for item in timeline(last_update_per_second(replay_clock(events))):
        if isinstance(item, GameState):
            out.seconds[item.t_s] = features(item)
        elif isinstance(item, Gap):
            out.gaps.append((item.from_s, item.to_s))
        elif isinstance(item, End):
            out.winner, out.error = item.winner, item.error
    return out
