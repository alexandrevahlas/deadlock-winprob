import bz2
import http.server
import json
import os
import sys
import threading
import urllib.error
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import duckdb
import numpy as np
import pytest
from live_fixtures import as_replay, building, buildings, stream
from model_fixtures import even_state, synthetic_rows

from deadlock_winprob import replay_parity
from deadlock_winprob.build_training_data import write_parquet
from deadlock_winprob.live_events import RawEvent
from deadlock_winprob.model import train
from deadlock_winprob.replay_parity import (
    best_shifts,
    compare,
    drop_reason,
    dropped_matches,
    match_rows,
    newest,
    paired_rows,
    remove,
    report,
)
from deadlock_winprob.replays import ZSTD_MAGIC, ReplayStates

IDS = {
    "match_id": 5, "start_time": datetime(2026, 12, 1), "patch": None, "game_update": None,
    "team0_won": 1, "team0_hero_ids": [1], "team1_hero_ids": [2],
}  # fmt: skip


def row(t_s: int, **fields) -> dict:
    return {**IDS, **even_state(t_s), **fields}


def write(path: Path, rows: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_parquet(duckdb.connect(), rows, path)
    return path


def pairs_of(tmp_path: Path, replay: list[dict], official: list[dict]) -> dict:
    write(tmp_path / "rows" / "5.parquet", replay)
    train_file, test_file = (
        write(tmp_path / "train.parquet", official),
        write(tmp_path / "test.parquet", [row(182, match_id=6)]),
    )
    pairs, _ = paired_rows(duckdb.connect(), str(tmp_path / "rows" / "*.parquet"), [train_file, test_file])
    return pairs


# Which replays can be compared.


def test_a_replay_is_dropped_on_an_error_a_gap_no_winner_or_a_winner_that_differs_from_the_dump():
    assert drop_reason(ReplayStates(winner=0), team0_won=1) is None
    assert drop_reason(ReplayStates(winner=1), team0_won=0) is None
    assert drop_reason(ReplayStates(winner=1), team0_won=1) == "winner differs from the dump"
    assert drop_reason(ReplayStates(winner=None), team0_won=1) == "no winner"
    assert drop_reason(ReplayStates(winner=0, gaps=[(10, 14)]), team0_won=1).startswith("gaps")
    assert drop_reason(ReplayStates(winner=0, error="bad"), team0_won=1) == "error: bad"


def test_rows_start_at_0_and_carry_the_match_ids_and_label_from_the_dump():
    states = ReplayStates(seconds={-1: {"t_s": -1}, 0: {"t_s": 0}, 1: {"t_s": 1}}, winner=0)

    rows = match_rows(states, [row(182)])

    assert [r["t_s"] for r in rows] == [0, 1]
    assert rows[0]["match_id"] == 5 and rows[0]["team0_won"] == 1 and rows[0]["team1_hero_ids"] == [2]


def test_the_newest_matches_come_first():
    rows = {m: [{"start_time": datetime(2026, 12, m)}] for m in (1, 4, 2)}

    assert newest(rows, count=2) == [4, 2]


def test_a_deleted_replay_is_dropped_for_good_and_a_server_error_is_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    def failing(code: int):
        def download(url: str) -> bytes:
            raise urllib.error.HTTPError(url, code, "", None, None)

        return download

    monkeypatch.setattr(replay_parity, "download", failing(404))
    assert replay_parity.read_match(5, "http://x", [row(182)], tmp_path, "") == "no longer on Valve's servers"
    monkeypatch.setattr(replay_parity, "download", failing(503))
    with pytest.raises(urllib.error.HTTPError):
        replay_parity.read_match(5, "http://x", [row(182)], tmp_path, "")


def test_only_dropped_matches_are_read_from_the_log(tmp_path: Path):
    records = [{"match_id": 1, "dropped": "no winner"}, {"match_id": 2, "dropped": None}]
    records += [{"match_id": 3, "dropped": "no winner"}, {"match_id": 3, "dropped": None}]  # read again since
    (tmp_path / "matches.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))

    assert dropped_matches(tmp_path) == {1: "no winner"}
    assert dropped_matches(tmp_path / "missing") == {}


@pytest.mark.skipif(sys.platform == "win32", reason="Windows does not delete an open file")
def test_remove_frees_a_replay_another_process_still_has_open(tmp_path: Path):
    replay = tmp_path / "1.dem"
    replay.write_bytes(b"x" * 1000)
    with replay.open("rb") as held:  # as Docker's file sharing holds a replay it has read
        remove(replay)
        assert not replay.exists()
        assert os.fstat(held.fileno()).st_size == 0
    remove(tmp_path / "missing.dem")


@pytest.fixture
def replay_server() -> Iterator[http.server.ThreadingHTTPServer]:
    """A live-events server whose answer is `server.body`, sent whole and then closed."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(self.server.body)

        def log_message(self, *args) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def sse(events: list[RawEvent]) -> bytes:
    return "".join(f"event: {e.name}\ndata: {e.data}\n\n" for e in events).encode()


def test_a_match_is_read_once_and_one_cut_short_is_tried_again(
    tmp_path: Path, replay_server, monkeypatch: pytest.MonkeyPatch
):
    patron = next(b for b in buildings(3) if b[0] == "boss_tier3")
    core_falls = {
        t: [building("boss_tier3", t, patron[1], 3, None, health)] for t, health in ((5.0, 1), (6.0, 4000), (9.0, 0))
    }
    whole = sse(as_replay(stream(core_falls, until=12.0)))
    asked = []
    monkeypatch.setattr(replay_parity, "download", lambda url: asked.append(url) or bz2.compress(b"a replay"))
    monkeypatch.setattr(replay_parity.dump, "fetch_manifest", dict)
    monkeypatch.setattr(replay_parity.dump, "load_extensions", lambda con: None)
    monkeypatch.setattr(replay_parity, "salt_urls", lambda manifest: [])
    monkeypatch.setattr(replay_parity, "read_salts", lambda con, urls, ids: dict.fromkeys(ids, (390, 7)))
    server = f"http://127.0.0.1:{replay_server.server_port}"
    log, rows_file = tmp_path / "matches.jsonl", tmp_path / "rows" / "5.parquet"

    replay_server.body = whole[: len(whole) // 2]
    replay_parity.add_matches([row(3)], 1, tmp_path, server)
    assert log.read_text() == "" and not rows_file.exists()
    assert list((tmp_path / "files").iterdir()) == []

    replay_server.body = whole
    replay_parity.add_matches([row(3)], 1, tmp_path, server)
    assert [json.loads(line) for line in log.read_text().splitlines()] == [{"match_id": 5, "dropped": None}]
    assert duckdb.sql(f"SELECT min(t_s), max(t_s), max(patrons_0) FROM read_parquet('{rows_file}')").fetchall() == [
        (0, 8, 1)
    ]
    assert list((tmp_path / "files").iterdir()) == []

    replay_parity.add_matches([row(3)], 1, tmp_path, server)
    assert len(asked) == 2


def test_a_corrupt_replay_does_not_stop_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    corrupt = ZSTD_MAGIC + b"\xff" * 100
    monkeypatch.setattr(replay_parity, "download", lambda url: corrupt)
    monkeypatch.setattr(replay_parity.dump, "fetch_manifest", dict)
    monkeypatch.setattr(replay_parity.dump, "load_extensions", lambda con: None)
    monkeypatch.setattr(replay_parity, "salt_urls", lambda manifest: [])
    monkeypatch.setattr(replay_parity, "read_salts", lambda con, urls, ids: dict.fromkeys(ids, (390, 7)))

    replay_parity.add_matches([row(3), row(3, match_id=6)], 2, tmp_path, "")

    assert (tmp_path / "matches.jsonl").read_text() == ""
    assert list((tmp_path / "files").iterdir()) == []


def test_a_dropped_match_is_not_read_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    (tmp_path / "matches.jsonl").write_text(json.dumps({"match_id": 5, "dropped": "no winner"}) + "\n")
    wanted = []
    monkeypatch.setattr(replay_parity.dump, "fetch_manifest", dict)
    monkeypatch.setattr(replay_parity.dump, "load_extensions", lambda con: None)
    monkeypatch.setattr(replay_parity, "salt_urls", lambda manifest: [])
    monkeypatch.setattr(replay_parity, "read_salts", lambda con, urls, ids: wanted.extend(ids) or {})

    replay_parity.add_matches([row(3), row(3, match_id=6)], 1, tmp_path, "")

    assert wanted == [6]


# The comparison.


def test_rows_are_paired_at_the_same_second_and_shifted_and_other_matches_are_left_out(tmp_path: Path):
    replay = [row(t, net_worth_diff=t) for t in range(180, 186)]

    pairs = pairs_of(tmp_path, replay, [row(182), row(362)])

    assert {shift: [(a["t_s"], b["t_s"]) for a, b in rows] for shift, rows in pairs.items()} == {
        -3: [], -2: [(180, 182)], -1: [(181, 182)], 0: [(182, 182)], 1: [(183, 182)], 2: [(184, 182)], 3: [(185, 182)],
    }  # fmt: skip


def test_a_count_reached_one_second_later_is_a_difference_but_equal_within_one_second(tmp_path: Path):
    replay = [row(t, walkers_0=int(t >= 183), net_worth_diff=100 * t) for t in range(180, 186)]
    model = train(synthetic_rows(40, seed=0), "game_state_logistic")

    result = compare(pairs_of(tmp_path, replay, [row(182, walkers_0=1, net_worth_diff=18300, kill_diff=2)]), model)

    assert (result["matches"], result["rows"], result["equal"], result["equal_within_1s"]) == (1, 1, 0, 1)
    assert {name: n for name, n in result["differ_by_input"].items() if n} == {"walkers": 1}
    assert result["souls_gap"].tolist() == [100] and result["kills_gap"].tolist() == [2]
    assert result["shifts"].tolist() == [1]
    assert result["p_gap"][0] > 0 and result["p_gap_kills"][0] > 0


@pytest.mark.parametrize("field", ["walkers_0", "walkers_1"])
@pytest.mark.parametrize("seconds_off, equal, close", [(0, 1, 1), (-1, 0, 1), (1, 0, 1), (2, 0, 0), (-2, 0, 0)])
def test_counts_are_equal_within_one_second_and_no_more(
    tmp_path: Path, field: str, seconds_off: int, equal: int, close: int
):
    replay = [row(t, **{field: int(t == 182 + seconds_off)}) for t in range(179, 186)]
    model = train(synthetic_rows(40, seed=0), "game_state_logistic")

    result = compare(pairs_of(tmp_path, replay, [row(182, **{field: 1})]), model)

    assert (result["equal"], result["equal_within_1s"]) == (equal, close)


def test_dump_rows_after_the_end_of_the_replay_are_counted_as_left_out(tmp_path: Path):
    replay = write(tmp_path / "rows" / "5.parquet", [row(t) for t in range(180, 186)])
    official = write(tmp_path / "train.parquet", [row(182), row(186)])

    assert paired_rows(duckdb.connect(), str(replay), [official])[1] == 1


def test_equal_clocks_win_a_tie_between_shifts(tmp_path: Path):
    replay = [row(t) for t in range(180, 186)]

    assert best_shifts(pairs_of(tmp_path, replay, [row(182)])) == {5: 0}


def test_the_report_shows_shares_and_groups_the_reasons():
    result = {
        "matches": 2, "rows": 10, "equal": 9, "equal_within_1s": 10, "differ_by_input": {"walkers": 1},
        "souls_gap": np.zeros(10), "kills_gap": np.zeros(10), "p_gap": np.full(10, 0.01), "p_gap_kills": np.zeros(10),
        "shifts": np.array([0, 0, 1, 2]),
    }  # fmt: skip

    text = report(result, 3, {1: "gaps: [(3, 5)]", 2: "gaps: [(8, 9)]", 3: "no winner"})

    assert "9 rows (90.0%)" in text and "10 (100.0%) within one second" in text
    assert "same second in 50.0% of matches, and within one second in 75.0%" in text
    assert "Another 3 rows" in text
    assert "| probability, points | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |" in text
    assert "| walkers | 1 |" in text and "| gaps | 2 |" in text and "| no winner | 1 |" in text
