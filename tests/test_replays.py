import bz2
import io
import json
import urllib.request
from pathlib import Path

import duckdb
import pytest
import zstandard

from deadlock_winprob.features import GameState, features
from deadlock_winprob.live_events import RawEvent
from deadlock_winprob.live_state import timeline
from deadlock_winprob.replays import (
    decompress,
    download,
    read_salts,
    replay_clock,
    replay_states,
    replay_url,
    salt_urls,
)
from live_fixtures import GAME_START_S, as_replay, building, buildings, controller, hero_killed, pawn, stream


def live_seconds(events: list[RawEvent]) -> dict[int, dict]:
    return {item.t_s: features(item) for item in timeline(events) if isinstance(item, GameState)}


def a_fight() -> dict[float, list[RawEvent]]:
    """Souls every tick, a hero death and respawn, and a Walker that falls part way into a second."""
    walker = next(b for b in buildings(3) if b[0] == "boss_tier2")
    changes: dict[float, list[RawEvent]] = {}
    for i in range(1, 160):
        t = i * 0.25
        changes[t] = [controller(t, 1, 2, kills=i // 40, net_worth=1000 + 7 * i)]
    changes[10.5] += [hero_killed(10.5, victim=107, attacker=101, victim_team=3), pawn(10.5, 107, 3, health=0)]
    changes[25.25] = [*changes[25.25], pawn(25.25, 107, 3, health=800)]
    changes[30.5] += [building(walker[0], 30.5, walker[1], 3, walker[2], 1200)]
    changes[30.75] += [building(walker[0], 30.75, walker[1], 3, walker[2], 0)]
    return changes


# A replay gives the same game states as the live path.


def test_a_replay_gives_the_same_states_as_the_live_stream():
    events = stream(a_fight(), until=40.0)

    states = replay_states(as_replay(events))

    assert states.seconds == live_seconds(events)
    assert states.gaps == [] and states.winner is None and states.error is None


# Replay clock.


def test_the_replay_clock_adds_the_game_start_time_back_once():
    events = as_replay(stream(until=3.0))

    fixed = [json.loads(e.data)["game_time"] for e in replay_clock(events) if e.name == "tick_end"]

    assert fixed[0] == 0.0 and fixed[-1] == 3.0
    assert sorted(live_seconds(list(replay_clock(events)))) == [0, 1, 2, 3]


def test_without_the_replay_clock_a_replay_starts_early_by_the_game_start_time():
    seconds = sorted(live_seconds(as_replay(stream(until=3.0))))

    assert seconds[0] == -82


# No peeking: rows up to t do not depend on anything after t.


def test_states_up_to_t_are_unchanged_when_everything_after_t_is_cut_or_changed():
    events = as_replay(stream(a_fight(), until=40.0))
    full = replay_states(events).seconds
    cut_at = next(
        i
        for i, e in enumerate(events)
        if e.name == "tick_end" and json.loads(e.data)["game_time"] == 20.75 - GAME_START_S
    )
    cut = replay_states(events[: cut_at + 1]).seconds
    later = (
        events[: cut_at + 1]
        + as_replay(stream({30.0: [controller(30.0, 7, 3, kills=9, net_worth=90000)]}, until=40.0))[1:]
    )
    changed = replay_states(later).seconds

    for t_s in range(0, 21):
        assert cut[t_s] == full[t_s]
        assert changed[t_s] == full[t_s]


# Salts, URLs, files.


def test_salts_are_read_only_for_matches_with_both_a_cluster_and_a_salt(tmp_path: Path):
    path = tmp_path / "salts.parquet"
    con = duckdb.connect()
    con.execute(
        f"""COPY (SELECT * FROM (VALUES (1, 390, 11, 7), (2, NULL, 12, 8), (3, 125, 13, NULL), (4, 185, 14, 9))
            AS t(match_id, cluster_id, metadata_salt, replay_salt)) TO '{path}' (FORMAT parquet)"""
    )

    assert read_salts(con, [str(path)], [1, 2, 3]) == {1: (390, 7)}
    assert replay_url(1, 390, 7) == "http://replay390.valve.net/1422450/1_7.dem.bz2"


def test_a_salts_url_off_the_dump_host_is_refused():
    def manifest(key: str, host: str = "https://data.deadlock-api.com") -> dict:
        return {"public_url": host, "tables": {"match_salts": {"files": [{"key": key}]}}}

    assert salt_urls(manifest("v2/tables/match_salts/0.vortex")) == [
        "https://data.deadlock-api.com/v2/tables/match_salts/0.vortex"
    ]
    for bad in (manifest("0.vortex' UNION SELECT 1 --"), manifest("0.vortex", host="https://example.com")):
        with pytest.raises(ValueError, match="unexpected file URL"):
            salt_urls(bad)


def test_zstd_and_bzip2_replays_are_both_written_out(tmp_path: Path):
    payload = b"PBDEMS2\x00" + bytes(range(256)) * 100
    decompress(zstandard.ZstdCompressor().compress(payload), tmp_path / "a.dem")
    decompress(bz2.compress(payload), tmp_path / "b.dem")

    assert (tmp_path / "a.dem").read_bytes() == payload
    assert (tmp_path / "b.dem").read_bytes() == payload
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("size, parts", [(1000, 8), (1001, 8), (3, 8), (1000, 1)])
def test_a_download_in_parts_gives_the_whole_file(monkeypatch: pytest.MonkeyPatch, size: int, parts: int):
    payload = bytes(i % 251 for i in range(size))
    monkeypatch.setattr(urllib.request, "urlopen", ranged(payload, size))

    assert download("http://x", parts) == payload


def test_a_download_shorter_than_announced_is_refused(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(urllib.request, "urlopen", ranged(b"x" * 90, size=100))

    with pytest.raises(OSError, match="90 bytes, expected 100"):
        download("http://x", 4)


def ranged(payload: bytes, size: int):
    """urlopen for a server that answers ranged requests on a file it says has `size` bytes."""

    def urlopen(request: urllib.request.Request, timeout: float):
        start, end = map(int, request.get_header("Range").removeprefix("bytes=").split("-"))
        response = io.BytesIO(payload[start : end + 1])
        response.headers = {"Content-Range": f"bytes {start}-{end}/{size}"}
        return response

    return urlopen
