import bz2
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import duckdb
import pytest
import zstandard

from deadlock_winprob.build_replay_data import drop_reason, job_order, match_rows, parity, remove, write_fights
from deadlock_winprob.features import GameState, features
from deadlock_winprob.live_events import RawEvent
from deadlock_winprob.live_state import timeline
from deadlock_winprob.replays import ReplayStates, decompress, last_update_per_second, read_salts, replay_clock, replay_states, replay_url, salt_urls
from live_fixtures import MID_BOSS_TEAM, building, buildings, controller, event, hero_killed, pawn, stream, tick_of

GAME_START_S = 82.0  # game_start_time of the fixture's game rules


def as_replay(events: list[RawEvent]) -> list[RawEvent]:
    """The same stream as the server sends it from a replay file: every tick_end early by the
    game rules' game_start_time."""
    out = []
    for event in events:
        if event.name == "tick_end":
            data = json.loads(event.data)
            data["game_time"] -= GAME_START_S
            event = RawEvent(event.name, json.dumps(data), event.received)
        out.append(event)
    return out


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


# 1. A replay gives the same game states as the live path.


def test_a_replay_gives_the_same_states_as_the_live_stream():
    events = stream(a_fight(), until=40.0)

    states = replay_states(as_replay(events))

    assert states.seconds == live_seconds(events)
    assert states.gaps == [] and states.winner is None and states.error is None


# 2. Replay clock.


def test_the_replay_clock_adds_the_game_start_time_back_once():
    events = as_replay(stream(until=3.0))

    fixed = [json.loads(e.data)["game_time"] for e in replay_clock(events) if e.name == "tick_end"]

    assert fixed[0] == 0.0 and fixed[-1] == 3.0
    assert sorted(live_seconds(list(replay_clock(events)))) == [0, 1, 2, 3]


def test_without_the_replay_clock_a_replay_starts_early_by_the_game_start_time():
    seconds = sorted(live_seconds(as_replay(stream(until=3.0))))

    assert seconds[0] == -82


# 3. Thinning to each entity's last update of a second leaves every second's state unchanged.


def test_keeping_each_entitys_last_update_of_a_second_leaves_every_state_unchanged():
    events = list(replay_clock(as_replay(stream(a_fight(), until=40.0))))

    thin = list(last_update_per_second(events))

    assert len(thin) < len(events)
    assert live_seconds(thin) == live_seconds(events)
    assert [e.name for e in thin if "_entity_" not in e.name] == [e.name for e in events if "_entity_" not in e.name]


def test_thinning_keeps_creates_and_the_last_update_in_its_place():
    events = list(replay_clock(as_replay(stream({0.25: [controller(0.25, 1, 2, kills=0, net_worth=1500)],
                                                  0.5: [controller(0.5, 1, 2, kills=1, net_worth=2500)]}, until=2.0))))  # fmt: skip

    thin = list(last_update_per_second(events))
    updates = [json.loads(e.data)["net_worth"] for e in thin if e.name == "player_controller_entity_update"]

    assert updates == [2500]
    assert sum(e.name == "player_controller_entity_create" for e in thin) == 12


# 4. No peeking: rows up to t do not depend on anything after t.


def test_states_up_to_t_are_unchanged_when_everything_after_t_is_cut_or_changed():
    events = as_replay(stream(a_fight(), until=40.0))
    full = replay_states(events).seconds
    cut_at = next(i for i, e in enumerate(events) if e.name == "tick_end" and json.loads(e.data)["game_time"] == 20.75 - GAME_START_S)
    cut = replay_states(events[: cut_at + 1]).seconds
    later = events[: cut_at + 1] + as_replay(stream({30.0: [controller(30.0, 7, 3, kills=9, net_worth=90000)]}, until=40.0))[1:]
    changed = replay_states(later).seconds

    for t_s in range(0, 21):
        assert cut[t_s] == full[t_s]
        assert changed[t_s] == full[t_s]


# 5. Matches that cannot be used are dropped, with the reason.


def test_a_replay_is_dropped_on_an_error_a_gap_no_winner_or_a_winner_that_differs_from_the_dump():
    assert drop_reason(ReplayStates(winner=0), team0_won=1) is None
    assert drop_reason(ReplayStates(winner=1), team0_won=0) is None
    assert drop_reason(ReplayStates(winner=1), team0_won=1) == "winner differs from the dump"
    assert drop_reason(ReplayStates(winner=None), team0_won=1) == "no winner"
    assert drop_reason(ReplayStates(winner=0, gaps=[(10, 14)]), team0_won=1).startswith("gaps")
    assert drop_reason(ReplayStates(winner=0, error="bad"), team0_won=1) == "error: bad"


def dump_row(**fields) -> dict:
    row = {
        "match_id": 5, "start_time": datetime(2026, 12, 1), "patch": None, "game_update": None,
        "team0_won": 1, "team0_hero_ids": [1], "team1_hero_ids": [2],
    }  # fmt: skip
    return {**row, **fields}


def test_rows_start_at_0_and_carry_the_match_ids_and_label_from_the_dump():
    states = ReplayStates(seconds={-1: {"t_s": -1}, 0: {"t_s": 0}, 1: {"t_s": 1}}, winner=0)

    rows = match_rows(states, [dump_row(t_s=182)])

    assert [r["t_s"] for r in rows] == [0, 1]
    assert rows[0]["match_id"] == 5 and rows[0]["team0_won"] == 1 and rows[0]["team1_hero_ids"] == [2]


def test_parity_counts_dump_rows_whose_counts_differ_and_the_largest_souls_gap():
    replay = live_seconds(stream(until=4.0))
    dump_rows = [dump_row(**replay[2]), dump_row(**{**replay[3], "walkers_0": 1, "net_worth_diff": 250}), dump_row(t_s=9)]

    result = parity(ReplayStates(seconds=replay), dump_rows)

    assert result == {"dump_rows": 3, "compared": 2, "counts_differ": 1, "max_souls_gap": 250}


# 6. Salts, URLs, files, order.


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

    assert salt_urls(manifest("v2/tables/match_salts/0.vortex")) == ["https://data.deadlock-api.com/v2/tables/match_salts/0.vortex"]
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


def test_oldest_matches_come_first_with_validation_matches_mixed_in_early():
    starts = {m: datetime(2026, 12, 1, m) for m in range(20)}

    order = job_order(starts, validation={15, 16, 17, 18, 19}, validation_first=2)

    assert sorted(order) == list(range(20))
    assert order[:6] == [0, 1, 15, 2, 3, 17]
    assert order[6:] == [4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 16, 18, 19]


# Fight state: what new inputs are measured on.


def test_fight_state_holds_only_what_is_known_at_each_second():
    changes = a_fight()
    changes[12.5] = [event("boss_killed", tick=tick_of(12.5), objective_team=MID_BOSS_TEAM, objective_id=28, killer=101)]
    changes[14.5] = [event("rejuv_status", tick=tick_of(14.5), user_team=2, status=4)]
    changes[20.5] = [event("team_msg", tick=tick_of(20.5), team_event=3, team=3, killfeed_gold=1500)]

    fights = replay_states(as_replay(stream(changes, until=250.0))).fights

    assert [sum(fights[t]["alive_1"]) for t in (9, 11, 24, 26)] == [6, 5, 5, 6]
    assert [fights[t]["rejuv_active_0"] for t in (12, 14, 193, 194)] == [False, True, True, False]
    assert not any(f["rejuv_active_1"] for f in fights.values())
    assert [fights[t]["last_rift_s_1"] for t in (19, 20, 100)] == [None, 20, 20]
    assert fights[9]["net_worths_0"][0] == 1000 + 7 * 39


def test_fight_state_is_written_one_row_per_second(tmp_path: Path):
    states = replay_states(as_replay(stream(a_fight(), until=20.0)))
    write_fights(duckdb.connect(), states, tmp_path / "1.parquet")

    rows = duckdb.sql(f"SELECT t_s, alive_1, net_worths_0 FROM read_parquet('{tmp_path / '1.parquet'}')").fetchall()

    assert rows == [(t, f["alive_1"], f["net_worths_0"]) for t, f in sorted(states.fights.items())]


STOPPED_RUN = """
import os, time
from concurrent.futures import ProcessPoolExecutor
from deadlock_winprob.build_replay_data import exit_with_parent

pool = ProcessPoolExecutor(1, initializer=exit_with_parent)
print(pool.submit(os.getpid).result(), flush=True)
pool.submit(time.sleep, 60)
time.sleep(60)
"""


def is_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_stopping_the_run_stops_its_workers() -> None:
    run = subprocess.Popen([sys.executable, "-c", STOPPED_RUN], stdout=subprocess.PIPE, text=True)
    worker = int(run.stdout.readline())
    run.kill()
    run.wait()
    try:
        deadline = time.monotonic() + 10
        while is_running(worker) and time.monotonic() < deadline:
            time.sleep(0.2)
        assert not is_running(worker)
    finally:
        if is_running(worker):
            os.kill(worker, signal.SIGKILL)


def test_remove_frees_a_replay_another_process_still_has_open(tmp_path: Path) -> None:
    replay = tmp_path / "1.dem"
    replay.write_bytes(b"x" * 1000)
    with replay.open("rb") as held:  # as Docker's file sharing holds a replay it has read
        remove(replay)
        assert not replay.exists()
        assert os.fstat(held.fileno()).st_size == 0
    remove(tmp_path / "missing.dem")
