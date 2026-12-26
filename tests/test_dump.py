"""The dump reader on Vortex files, the format deadlock-api publishes."""

from datetime import UTC, datetime
from pathlib import Path

import duckdb
import pytest

from deadlock_winprob import dump
from deadlock_winprob.live_parity import dump_players

COLUMN_TYPES = {
    "match_id": "UBIGINT",
    "account_id": "UINTEGER",
    "created_at": "TIMESTAMPTZ",
    "start_time": "TIMESTAMPTZ",
    "duration_s": "UINTEGER",
    "match_mode": "VARCHAR",
    "game_mode": "VARCHAR",
    "match_outcome": "VARCHAR",
    "winning_team": "VARCHAR",
    "not_scored": "BOOLEAN",
    "team": "VARCHAR",
    "player_slot": "UINTEGER",
    "hero_id": "UTINYINT",
    "abandon_match_time_s": "UINTEGER",
    "player_rank_initial_display_rank": "UINTEGER",
    "objectives.team_objective": "VARCHAR[]",
    "objectives.team": "VARCHAR[]",
    "objectives.destroyed_time_s": "UINTEGER[]",
    "mid_boss.team_killed": "VARCHAR[]",
    "mid_boss.team_claimed": "VARCHAR[]",
    "mid_boss.destroyed_time_s": "UINTEGER[]",
    "death_details.game_time_s": "UINTEGER[]",
    "death_details.death_duration_s": "UINTEGER[]",
    "stats.time_stamp_s": "UINTEGER[]",
    "stats.net_worth": "UINTEGER[]",
    "stats.kills": "UINTEGER[]",
}
PLAYER = {
    "match_id": 152000001,
    "account_id": 11,
    "created_at": "2026-12-12 01:00:00+00",
    "start_time": "2026-12-12 00:00:00+00",
    "duration_s": 1800,
    "match_mode": "Ranked",
    "game_mode": "Normal",
    "match_outcome": "TeamWin",
    "winning_team": "Team1",
    "not_scored": False,
    "team": "Team0",
    "player_slot": 1,
    "hero_id": 7,
    "abandon_match_time_s": 0,
    "player_rank_initial_display_rank": 105,
    "objectives.team_objective": ["Core", "Tier1Lane1"],
    "objectives.team": ["Team0", "Team1"],
    "objectives.destroyed_time_s": [1800, 0],
    "mid_boss.team_killed": ["Team1"],
    "mid_boss.team_claimed": ["Team0"],
    "mid_boss.destroyed_time_s": [1300],
    "death_details.game_time_s": [400, 900],
    "death_details.death_duration_s": [12, 30],
    "stats.time_stamp_s": [180, 360],
    "stats.net_worth": [1500, 3200],
    "stats.kills": [0, 2],
}


@pytest.fixture
def con() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("SET TimeZone = 'UTC'")
    try:
        dump.load_extensions(con)
    except duckdb.IOException as error:
        # Offline and never installed. A 404 means the extension does not exist: that is an error.
        if "Failed to download extension" not in str(error) or "(HTTP 404)" in str(error):
            raise
        pytest.skip(f"DuckDB httpfs or vortex extension not installed and no network: {error}")
    return con


def write_vortex(con: duckdb.DuckDBPyConnection, path: Path, rows: list[dict], columns: list[str]) -> None:
    casts = ", ".join(f'CAST(? AS {COLUMN_TYPES[c]}) AS "{c}"' for c in columns)
    selects = " UNION ALL ".join(f"SELECT {casts}" for _ in rows)
    con.execute(f"COPY ({selects}) TO '{path}' (FORMAT vortex)", [row[c] for row in rows for c in columns])


@pytest.fixture
def manifest(con: duckdb.DuckDBPyConnection, tmp_path: Path) -> dict:
    """A base file, and a delta file with its columns in another order, a newer version of
    player 11, matches of other modes and the first match of the next partition."""
    base = [
        PLAYER | {"account_id": 12, "player_slot": 2},
        PLAYER,
        PLAYER | {"match_id": 152000000, "match_mode": "PrivateLobby"},
    ]
    write_vortex(con, tmp_path / "base.vortex", base, list(COLUMN_TYPES))
    newer = PLAYER | {"created_at": "2026-12-12 02:00:00+00", "hero_id": 8, "stats.kills": [1, 3]}
    late = [
        newer,
        PLAYER | {"match_id": 152000002, "match_mode": "Unranked"},
        PLAYER | {"match_id": 152000003, "game_mode": "StreetBrawl"},
        PLAYER | {"match_id": 153000000},
    ]
    write_vortex(con, tmp_path / "delta.vortex", late, list(reversed(COLUMN_TYPES)))
    files = [
        {"kind": "base", "partition": 152, "key": "base.vortex"},
        {"kind": "delta", "rows_by_partition": {"152": 3, "153": 1}, "key": "delta.vortex"},
    ]
    return {"public_url": str(tmp_path), "tables": {"match_player": {"files": files}}}


def expected(columns: tuple[str, ...], **changes: object) -> tuple:
    start = datetime(2026, 12, 12, tzinfo=UTC)
    return tuple((PLAYER | {"start_time": start} | changes)[c] for c in columns)


def test_vortex_files_are_cached_with_the_columns_types_and_values_of_the_dump(con, manifest, tmp_path):
    dump.cache_partition(con, manifest, 152, tmp_path / "raw")

    for name, columns in (("filters", dump.FILTER_COLUMNS), ("players", dump.PLAYER_COLUMNS)):
        path = tmp_path / "raw" / f"{name}_152.parquet"
        schema = con.execute(f"SELECT column_name, column_type FROM (DESCRIBE SELECT * FROM '{path}')").fetchall()
        assert schema == [(c, COLUMN_TYPES[c].replace("TIMESTAMPTZ", "TIMESTAMP WITH TIME ZONE")) for c in columns]
    newer = {"hero_id": 8, "stats.kills": [1, 3]}
    players = con.execute(
        f"SELECT * FROM '{tmp_path / 'raw' / 'players_152.parquet'}' ORDER BY match_id, player_slot"
    ).fetchall()
    assert players == [
        expected(dump.PLAYER_COLUMNS, match_id=152000000, match_mode="PrivateLobby"),
        expected(dump.PLAYER_COLUMNS, **newer),
        expected(dump.PLAYER_COLUMNS, account_id=12, player_slot=2),
    ]
    filters = con.execute(
        f"SELECT * FROM '{tmp_path / 'raw' / 'filters_152.parquet'}' ORDER BY match_id, player_slot"
    ).fetchall()
    assert filters == [
        expected(dump.FILTER_COLUMNS, match_id=152000000, match_mode="PrivateLobby"),
        expected(dump.FILTER_COLUMNS),
        expected(dump.FILTER_COLUMNS, player_slot=2),
        expected(dump.FILTER_COLUMNS, match_id=152000002, match_mode="Unranked"),
        expected(dump.FILTER_COLUMNS, match_id=152000003, game_mode="StreetBrawl"),
    ]


def manifest_of(public_url: str, key: str) -> dict:
    return {
        "public_url": public_url,
        "tables": {"match_player": {"files": [{"kind": "base", "partition": 152, "key": key}]}},
    }


def test_manifest_with_plain_urls_on_the_dump_host_is_accepted(monkeypatch):
    manifest = manifest_of(
        "https://data.deadlock-api.com", "v2/tables/match_player/g3/base/part-152/20261219T112400Z-61-0.vortex"
    )
    monkeypatch.setattr(dump, "fetch_json", lambda url: manifest)

    assert dump.fetch_manifest() == manifest


@pytest.mark.parametrize(
    ("public_url", "key"),
    [
        ("https://data.deadlock-api.com", "v2/a' UNION ALL SELECT 1 --.vortex"),
        ("https://data.deadlock-api.com", "v2/a'.vortex"),
        ("https://data.deadlock-api.com", "v2/a b.vortex"),
        ("https://data.deadlock-api.com", "v2/a.vortex\n"),
        ("http://data.deadlock-api.com", "v2/a.vortex"),
        ("https://example.invalid", "v2/a.vortex"),
        ("https://data.deadlock-api.com.example.invalid", "v2/a.vortex"),
        ("https://data.deadlock-api.com@example.invalid", "v2/a.vortex"),
    ],
)
def test_manifest_with_an_unexpected_file_url_is_refused(monkeypatch, public_url: str, key: str):
    monkeypatch.setattr(dump, "fetch_json", lambda url: manifest_of(public_url, key))

    with pytest.raises(ValueError, match="unexpected file URL"):
        dump.fetch_manifest()


def test_columns_are_matched_by_name_when_files_order_them_differently(con, tmp_path):
    first, second = tmp_path / "first.vortex", tmp_path / "second.vortex"
    con.execute(f"COPY (SELECT 1::UINTEGER AS a, 'x' AS b, 5::UINTEGER AS c) TO '{first}' (FORMAT vortex)")
    con.execute(f"COPY (SELECT 6::UINTEGER AS c, 'y' AS b, 2::UINTEGER AS a) TO '{second}' (FORMAT vortex)")

    rows = con.execute(dump.select_rows([str(first), str(second)], ("a", "b", "c"), "TRUE")).fetchall()

    assert sorted(rows) == [(1, "x", 5), (2, "y", 6)]


def test_live_parity_reads_the_newest_player_rows_of_a_match(con, manifest):
    players = dump_players(con, manifest, 152000001)

    assert [(p["player_slot"], p["hero_id"], p["stats.kills"]) for p in players] == [(1, 8, [1, 3]), (2, 7, [0, 2])]
