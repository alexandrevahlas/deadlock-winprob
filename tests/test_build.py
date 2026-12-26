from datetime import datetime
from pathlib import Path

import duckdb
from match_fixtures import make_match

from deadlock_winprob import dump
from deadlock_winprob.build_training_data import OUTPUT_COLUMNS, flat_row, write_parquet
from deadlock_winprob.training_data import match_rows

BIG_DAYS = [datetime(2026, 9, 29, 20, 25)]


def test_written_parquet_keeps_every_feature_with_fixed_types(tmp_path: Path):
    rows = [flat_row(row, BIG_DAYS) for row in match_rows(make_match(match_id=7))]
    path = tmp_path / "rows.parquet"
    con = duckdb.connect()

    write_parquet(con, rows, path)

    schema = dict(con.execute(f"SELECT column_name, column_type FROM (DESCRIBE SELECT * FROM '{path}')").fetchall())
    assert set(schema) == set(OUTPUT_COLUMNS)
    assert schema["net_worth_diff"] == "BIGINT" and schema["kill_diff"] == "BIGINT"
    assert schema["net_worth_ratio"] == "DOUBLE"
    assert schema["walkers_0"] == "INTEGER" and schema["since_mid_boss_claim_s_1"] == "INTEGER"
    first = con.execute(
        f"SELECT net_worth_diff, kill_diff, patch, team0_hero_ids FROM '{path}' WHERE t_s = 542"
    ).fetchone()
    assert first == (1800, 10, datetime(2026, 9, 29).date(), [11, 12, 13, 14, 15, 16])


def manifest_with(files: list[dict]) -> dict:
    return {"public_url": "https://example.invalid", "tables": {"match_player": {"files": files}}}


def test_compacted_partitions_skips_partitions_still_filling():
    files = [{"kind": "base", "partition": p} for p in (150, 151, 152) for _ in range(12)]
    files += [{"kind": "base", "partition": 153}, {"kind": "delta", "rows_by_partition": {"153": 10, "152": 2}}]

    assert dump.compacted_partitions(manifest_with(files), count=2) == [152, 151]


def test_cache_keeps_the_newest_row_of_each_player(tmp_path: Path):
    con = duckdb.connect()
    con.execute("SET TimeZone = 'UTC'")
    source = tmp_path / "source"
    source.mkdir()
    columns = ", ".join(
        f'NULL AS "{c}"'
        for c in sorted(set(dump.FILTER_COLUMNS) | set(dump.PLAYER_COLUMNS))
        if c not in {"match_id", "player_slot", "game_mode", "match_mode", "start_time"}
    )
    con.execute(
        f"""COPY (
            SELECT * FROM (VALUES
                (152000001, 11, 1, TIMESTAMP '2026-12-12 01:00:00'),
                (152000001, 11, 2, TIMESTAMP '2026-12-12 02:00:00'),
                (152000001, 12, 3, TIMESTAMP '2026-12-12 01:00:00'),
                (153000001, 13, 4, TIMESTAMP '2026-12-12 01:00:00')
            ) AS t(match_id, account_id, player_slot, created_at),
            LATERAL (SELECT 'Normal' AS game_mode, 'Ranked' AS match_mode,
                     TIMESTAMPTZ '2026-12-12 00:00:00+00' AS start_time, {columns})
        ) TO '{source / "part.parquet"}' (FORMAT parquet)"""
    )
    manifest = {
        "public_url": str(source),
        "tables": {"match_player": {"files": [{"kind": "base", "partition": 152, "key": "part.parquet"}]}},
    }

    dump.cache_partition(con, manifest, 152, tmp_path / "raw")

    for name in ("filters", "players"):
        slots = con.execute(
            f"SELECT match_id, player_slot FROM '{tmp_path / 'raw' / f'{name}_152.parquet'}' ORDER BY ALL"
        )
        assert slots.fetchall() == [(152000001, 2), (152000001, 3)]
