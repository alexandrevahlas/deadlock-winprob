"""Download and cache the match_player columns this project needs from the deadlock-api dump."""

import json
import re
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

MANIFEST_URL = "https://data.deadlock-api.com/v2/manifest.json"
FILE_URL = re.compile(r"https://data\.deadlock-api\.com/[\w./-]+")
BIG_PATCH_DAYS_URL = "https://api.deadlock-api.com/v1/patches/big-days"
# Valve posts every game update, minor ones included, as a Steam announcement.
STEAM_ANNOUNCEMENTS_URL = (
    "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
    "?appid=1422450&count=200&maxlength=1&feeds=steam_community_announcements"
)
PARTITION_SIZE = 1_000_000  # match_player is partitioned by match_id div 1e6

# Enough to filter matches. Kept for every row, so drop counts cover all modes.
FILTER_COLUMNS = (
    "match_id",
    "start_time",
    "match_mode",
    "game_mode",
    "match_outcome",
    "winning_team",
    "not_scored",
    "team",
    "player_slot",
    "abandon_match_time_s",
    "player_rank_initial_display_rank",
)

# Enough to build features. Kept only for Normal games in Ranked or PrivateLobby.
PLAYER_COLUMNS = (
    "match_id",
    "start_time",
    "duration_s",
    "winning_team",
    "team",
    "player_slot",
    "hero_id",
    "objectives.team_objective",
    "objectives.team",
    "objectives.destroyed_time_s",
    "mid_boss.team_killed",
    "mid_boss.team_claimed",
    "mid_boss.destroyed_time_s",
    "death_details.game_time_s",
    "death_details.death_duration_s",
    "stats.time_stamp_s",
    "stats.net_worth",
    "stats.kills",
)


def fetch_json(url: str) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": "deadlock-winprob"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def fetch_manifest() -> dict[str, Any]:
    """The dump's manifest. Its file URLs are written into SQL, so any URL that is not a plain
    path on the dump's host stops here."""
    manifest = fetch_json(MANIFEST_URL)
    for f in manifest["tables"]["match_player"]["files"]:
        url = f"{manifest['public_url']}/{f['key']}"
        if not FILE_URL.fullmatch(url):
            raise ValueError(f"unexpected file URL in the dump manifest: {url!r}")
    return manifest


def big_patch_days() -> list[datetime]:
    """Big patch release times from deadlock-api, as naive UTC datetimes."""
    days = fetch_json(BIG_PATCH_DAYS_URL)
    return [datetime.fromisoformat(day.replace("Z", "+00:00")).replace(tzinfo=None) for day in days]


def update_times(news: dict[str, Any]) -> list[datetime]:
    """Times of the Steam announcements whose title names an update ("Minor Update - 11-30-2026"),
    as naive UTC datetimes. Hero releases, events and hotfixes of other modes are left out."""
    return sorted(
        datetime.fromtimestamp(item["date"], UTC).replace(tzinfo=None)
        for item in news["appnews"]["newsitems"]
        if "update" in item["title"].lower()
    )


def game_updates(big_days: list[datetime]) -> list[datetime]:
    """Every game update: the big patch days and the updates announced on Steam."""
    return sorted(set(big_days) | set(update_times(fetch_json(STEAM_ANNOUNCEMENTS_URL))))


def compacted_partitions(manifest: dict[str, Any], count: int, min_base_files: int = 10) -> list[int]:
    """The newest `count` partitions that are compacted into base files, newest first.

    The newest partitions are still filling: they have one or two base files and most of their
    rows in hourly delta files. Compacted partitions have one base file per ~400 MB.
    """
    base_files: dict[int, int] = {}
    for f in manifest["tables"]["match_player"]["files"]:
        if f["kind"] == "base":
            base_files[f["partition"]] = base_files.get(f["partition"], 0) + 1
    compacted = sorted((p for p, n in base_files.items() if n >= min_base_files), reverse=True)
    return compacted[:count]


def partition_urls(manifest: dict[str, Any], partition: int) -> list[str]:
    """Every file holding rows of a partition: its base files, plus delta and residual files with late rows."""
    urls = []
    for f in manifest["tables"]["match_player"]["files"]:
        if f.get("partition") == partition or str(partition) in f.get("rows_by_partition", {}):
            urls.append(f"{manifest['public_url']}/{f['key']}")
    return urls


def load_extensions(con: duckdb.DuckDBPyConnection) -> None:
    """Let the connection read the dump: Vortex files over HTTPS."""
    con.execute("INSTALL httpfs; LOAD httpfs; INSTALL vortex; LOAD vortex;")


def select_rows(urls: list[str], columns: tuple[str, ...], where: str) -> str:
    """SQL for the matching rows of every file.

    One SELECT per file, so columns are always matched by name. The Vortex reader has no
    union_by_name, and a list of files with different column orders can give wrong values.
    """
    names = ", ".join(f'"{c}"' for c in columns)
    return " UNION ALL ".join(f"SELECT {names} FROM '{url}' WHERE {where}" for url in urls)


def cache_partition(con: duckdb.DuckDBPyConnection, manifest: dict[str, Any], partition: int, raw_dir: Path) -> None:
    """Write filters_<p>.parquet and players_<p>.parquet to raw_dir, unless both exist.

    A player's row can be in several files: the one with the newest created_at is kept.
    """
    filters_path = raw_dir / f"filters_{partition}.parquet"
    players_path = raw_dir / f"players_{partition}.parquet"
    if filters_path.exists() and players_path.exists():
        return
    raw_dir.mkdir(parents=True, exist_ok=True)
    urls = partition_urls(manifest, partition)
    in_partition = f"match_id >= {partition * PARTITION_SIZE} AND match_id < {(partition + 1) * PARTITION_SIZE}"
    for path, columns, where in (
        (filters_path, FILTER_COLUMNS, "TRUE"),
        (players_path, PLAYER_COLUMNS, "game_mode = 'Normal' AND match_mode IN ('Ranked', 'PrivateLobby')"),
    ):
        names = ", ".join(f'"{c}"' for c in columns)
        rows = select_rows(urls, (*columns, "account_id", "created_at"), f"{in_partition} AND {where}")
        tmp = path.with_suffix(".tmp")
        con.execute(
            f"""
            COPY (
                SELECT {names} FROM ({rows})
                QUALIFY row_number() OVER (PARTITION BY match_id, account_id ORDER BY created_at DESC) = 1
            ) TO '{tmp}' (FORMAT parquet)
            """
        )
        tmp.rename(path)
