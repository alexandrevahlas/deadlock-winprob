from datetime import datetime
from pathlib import Path

from model_fixtures import synthetic_rows

from deadlock_winprob.fresh_test import keep_after, newer_partitions, score_saved
from deadlock_winprob.model import KINDS, save, train


def _manifest(base_files: dict[int, int]) -> dict:
    files = [{"kind": "base", "partition": p, "key": f"{p}_{i}"} for p, n in base_files.items() for i in range(n)]
    files.append({"kind": "delta", "partition": 157, "key": "delta"})
    return {"tables": {"match_player": {"files": files}}}


def test_newer_partitions_are_compacted_and_after_the_last_one_used():
    manifest = _manifest({153: 12, 154: 12, 155: 11, 156: 10, 157: 2})

    assert newer_partitions(manifest, 154) == [155, 156]
    assert newer_partitions(manifest, 156) == []


def test_keep_after_drops_matches_that_start_at_or_before_the_newest_seen():
    seen = datetime(2026, 12, 15, 12)
    rows = [
        {"match_id": 1, "start_time": datetime(2026, 12, 15, 11)},
        {"match_id": 2, "start_time": seen},
        {"match_id": 3, "start_time": datetime(2026, 12, 16)},
    ]

    assert [r["match_id"] for r in keep_after(rows, seen)] == [3]


def test_score_saved_scores_every_saved_model_without_changing_it(tmp_path: Path):
    train_rows = synthetic_rows(200, seed=1)
    for kind in KINDS:
        save(train(train_rows, kind), tmp_path / f"{kind}.json")
    save(train(train_rows, "logistic"), tmp_path / "model.json")
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}

    table = score_saved(tmp_path, synthetic_rows(50, seed=2, first_match_id=10_000))

    assert set(table["all"]) == {*KINDS, "picked"}
    assert 0 <= table["all"]["picked"]["favourite wins"][0] <= 1
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == before
