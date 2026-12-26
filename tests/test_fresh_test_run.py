"""The fresh test from cached partition files to its report, without the network."""

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import duckdb
import pytest

from deadlock_winprob import dump, fresh_test
from deadlock_winprob.build_training_data import flat_row, write_parquet
from deadlock_winprob.metrics import TIME_BUCKETS
from deadlock_winprob.model import read_rows, save, train
from deadlock_winprob.train_model import METRICS
from deadlock_winprob.training_data import match_rows
from match_fixtures import make_match
from model_fixtures import synthetic_rows
from test_dump import COLUMN_TYPES

PATCH = datetime(2026, 9, 29, 20, 25)
UPDATE = datetime(2026, 12, 13, 1, 0)
SEEN_ID, RANKED_ID, LOBBY_ID = 154_000_001, 155_000_001, 155_000_002


def write_partition(con: duckdb.DuckDBPyConnection, players: list[dict], raw_dir: Path) -> None:
    """filters_155.parquet and players_155.parquet, as dump.cache_partition writes them."""
    raw_dir.mkdir()
    source = raw_dir / "players.jsonl"
    source.write_text("\n".join(json.dumps(p, default=str) for p in players))
    for name, columns in (("filters", dump.FILTER_COLUMNS), ("players", dump.PLAYER_COLUMNS)):
        types = ", ".join(f"'{c}': '{COLUMN_TYPES[c]}'" for c in columns)
        con.execute(
            f"""COPY (SELECT * FROM read_json('{source}', format = 'newline_delimited', columns = {{{types}}}))
                TO '{raw_dir / f"{name}_155.parquet"}' (FORMAT parquet)"""
        )


@pytest.fixture
def docs_dir(tmp_path: Path, monkeypatch) -> Path:
    """One seen match, then one ranked and one DLNS match in a newer partition."""
    con = duckdb.connect()
    con.execute("SET TimeZone = 'UTC'")
    data_dir, docs_dir = tmp_path / "data", tmp_path / "docs"
    data_dir.mkdir()
    docs_dir.mkdir()
    seen = [flat_row(row, [PATCH], [PATCH]) for row in match_rows(make_match(SEEN_ID))]
    write_parquet(con, seen, data_dir / "train.parquet")
    write_parquet(con, seen, data_dir / "test.parquet")
    later = make_match(SEEN_ID)[0]["start_time"] + timedelta(days=1)
    filters = {
        "start_time": later,
        "game_mode": "Normal",
        "match_outcome": "TeamWin",
        "not_scored": False,
        "abandon_match_time_s": 0,
        "player_rank_initial_display_rank": 105,
    }
    ranked = [p | filters | {"match_mode": "Ranked"} for p in make_match(RANKED_ID)]
    lobby = [p | filters | {"match_mode": "PrivateLobby"} for p in make_match(LOBBY_ID)]
    write_partition(con, ranked + lobby, data_dir / "raw")
    (docs_dir / "dlns-match-ids.csv").write_text(f"match_id\n{LOBBY_ID}\n")
    files = [{"kind": "base", "partition": 155, "key": f"{i}.vortex"} for i in range(10)]
    monkeypatch.setattr(dump, "fetch_manifest", lambda: {"tables": {"match_player": {"files": files}}})
    monkeypatch.setattr(dump, "load_extensions", lambda con: None)
    monkeypatch.setattr(dump, "big_patch_days", lambda: [PATCH])
    monkeypatch.setattr(dump, "game_updates", lambda big_days: [*big_days, UPDATE])
    # Two short matches are too few to score; test_fresh_test.py covers score_saved.
    table = {bucket: {"picked": {name: (0.5, 0.4, 0.6) for name in METRICS}} for bucket in ("all", *TIME_BUCKETS)}
    monkeypatch.setattr(fresh_test, "score_saved", lambda models_dir, rows: table)
    monkeypatch.setattr(
        sys,
        "argv",
        ["fresh_test", "--data-dir", str(data_dir), "--docs-dir", str(docs_dir), "--models-dir", str(tmp_path)],
    )
    save(train(synthetic_rows(100, seed=1), "logistic"), tmp_path / "model.json")
    return docs_dir


def test_fresh_test_keeps_newer_matches_and_scores_them_per_update(docs_dir: Path, tmp_path: Path, monkeypatch):
    monkeypatch.setattr(fresh_test, "MIN_MATCHES", 1)

    fresh_test.main()

    scored = read_rows(tmp_path / "data" / "fresh_test.parquet")
    assert {r["match_id"] for r in scored} == {RANKED_ID}
    assert {r["game_update"] for r in scored} == {UPDATE}
    report = (docs_dir / "fresh-test.md").read_text()
    assert f"## Ascendant+ ranked\n\n1 matches, {len(scored)} rows." in report
    assert f"## DLNS games\n\n1 matches, {len(scored)} rows." in report
    assert "The newest game update known when this was built is 2026-12-13 01:00:00 UTC." in report
    assert report.count("| 2026-12-13 01:00:00 | 1 | ") == 2


def test_fresh_test_does_not_score_a_handful_of_matches(docs_dir: Path):
    fresh_test.main()

    report = (docs_dir / "fresh-test.md").read_text()
    assert "## Ascendant+ ranked\n\nToo few matches to score." in report
    assert "## DLNS games\n\nToo few matches to score." in report
    assert "| picked |" not in report
