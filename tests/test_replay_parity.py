import json
import os
import urllib.error
from datetime import datetime
from pathlib import Path

import duckdb
import numpy as np
import pytest

from deadlock_winprob import replay_parity
from deadlock_winprob.build_training_data import write_parquet
from deadlock_winprob.model import train
from deadlock_winprob.replay_parity import best_shifts, compare, drop_reason, dropped_matches, match_rows, newest_unread, paired_rows, remove, report
from deadlock_winprob.replays import ReplayStates
from model_fixtures import even_state, synthetic_rows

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
    train_file, test_file = write(tmp_path / "train.parquet", official), write(tmp_path / "test.parquet", [row(182, match_id=6)])
    return paired_rows(duckdb.connect(), str(tmp_path / "rows" / "*.parquet"), [train_file, test_file])


# 1. Which replays can be compared.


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


def test_the_newest_matches_not_read_yet_come_first():
    rows = {m: [{"start_time": datetime(2026, 12, m)}] for m in (1, 2, 3, 4)}

    assert newest_unread(rows, done={3}, count=2) == [4, 2]


def test_a_deleted_replay_is_dropped_for_good_and_a_server_error_is_raised(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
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
    (tmp_path / "matches.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))

    assert dropped_matches(tmp_path) == {1: "no winner"}
    assert dropped_matches(tmp_path / "missing") == {}


def test_remove_frees_a_replay_another_process_still_has_open(tmp_path: Path):
    replay = tmp_path / "1.dem"
    replay.write_bytes(b"x" * 1000)
    with replay.open("rb") as held:  # as Docker's file sharing holds a replay it has read
        remove(replay)
        assert not replay.exists()
        assert os.fstat(held.fileno()).st_size == 0
    remove(tmp_path / "missing.dem")


# 2. The comparison.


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
    assert {name: n for name, n in result["differ_by_count"].items() if n} == {"walkers": 1}
    assert result["souls_gap"].tolist() == [100] and result["kills_gap"].tolist() == [2]
    assert result["shifts"].tolist() == [1]
    assert result["p_gap"][0] > 0 and result["p_gap_kills"][0] > 0


def test_equal_clocks_win_a_tie_between_shifts(tmp_path: Path):
    replay = [row(t) for t in range(180, 186)]

    assert best_shifts(pairs_of(tmp_path, replay, [row(182)])) == {5: 0}


def test_the_report_shows_shares_and_groups_the_reasons():
    result = {
        "matches": 2, "rows": 10, "equal": 9, "equal_within_1s": 10, "differ_by_count": {"walkers": 1},
        "souls_gap": np.zeros(10), "kills_gap": np.zeros(10), "p_gap": np.full(10, 0.01), "p_gap_kills": np.zeros(10),
        "shifts": np.array([0, 1]),
    }  # fmt: skip

    text = report(result, {1: "gaps: [(3, 5)]", 2: "gaps: [(8, 9)]", 3: "no winner"})

    assert "9 rows (90.0%)" in text and "10 (100.0%) within one second" in text
    assert "same second in 50.0% of matches" in text
    assert "| probability, points | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |" in text
    assert "| walkers | 1 |" in text and "| gaps | 2 |" in text and "| no winner | 1 |" in text
