"""Rebuild data/train.parquet, data/test.parquet and data/private_lobby.parquet, and write data/report.md.

Usage: uv run python -m deadlock_winprob.build_training_data [--partitions N] [--min-badge B]
"""

import argparse
import json
import tempfile
from collections import Counter
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb

from deadlock_winprob import dump
from deadlock_winprob.features import HERO_SLOTS, PER_TEAM_COUNTS
from deadlock_winprob.training_data import (
    STATS_DELAY_S,
    match_rows,
    patch_for,
    select_matches,
    split_matches,
    update_for,
)

RANK_LEVELS = {"Ascendant": 101, "Phantom": 91, "Oracle": 81}
LEADER_TIMES_S = (
    540 + STATS_DELAY_S,
    1200 + STATS_DELAY_S,
    1800 + STATS_DELAY_S,
)  # rows of the snapshots stamped 540, 1200, 1800
MIN_MAIN_MATCHES = 20_000


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Rebuild the training table from the deadlock-api dump.")
    parser.add_argument("--partitions", type=int, default=16, help="newest compacted partitions to use")
    parser.add_argument("--min-badge", type=int, default=RANK_LEVELS["Ascendant"], help="lowest team badge kept")
    parser.add_argument("--test-fraction", type=float, default=0.2)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    return parser.parse_args()


def matches_of(con: duckdb.DuckDBPyConnection, match_ids: set[int]) -> Iterator[list[dict[str, Any]]]:
    """Player rows of each wanted match, one match at a time."""
    con.execute("CREATE OR REPLACE TEMP TABLE wanted (match_id UBIGINT)")
    con.executemany("INSERT INTO wanted VALUES (?)", [(m,) for m in sorted(match_ids)])
    columns = ", ".join(f'"{c}"' for c in dump.PLAYER_COLUMNS)
    result = con.execute(
        f"SELECT {columns} FROM players WHERE match_id IN (SELECT match_id FROM wanted) ORDER BY match_id, player_slot"
    )
    current: list[dict[str, Any]] = []
    while batch := result.fetchmany(10_000):
        for values in batch:
            player = dict(zip(dump.PLAYER_COLUMNS, values))
            if current and player["match_id"] != current[0]["match_id"]:
                yield current
                current = []
            current.append(player)
    if current:
        yield current


def training_rows(
    con: duckdb.DuckDBPyConnection, match_ids: set[int], big_days: list[datetime], updates: list[datetime]
) -> list[dict[str, Any]]:
    """Flat training rows: ids, patch, game update, hero ids, features and label."""
    return [flat_row(row, big_days, updates) for players in matches_of(con, match_ids) for row in match_rows(players)]


def flat_row(row: dict[str, Any], big_days: list[datetime], updates: list[datetime] | None = None) -> dict[str, Any]:
    """A match_rows row with its features as top-level columns, and the big patch and the game
    update it was played on added."""
    flat = {key: value for key, value in row.items() if key != "features"}
    game_update = update_for(row["start_time"], updates) if updates else None
    return {**flat, "patch": patch_for(row["start_time"], big_days), "game_update": game_update, **row["features"]}


# Output column types, so the Parquet schema does not depend on JSON type inference.
OUTPUT_COLUMNS = {
    "match_id": "UBIGINT",
    "start_time": "TIMESTAMP",
    "patch": "DATE",
    "game_update": "TIMESTAMP",
    "t_s": "INTEGER",
    "team0_won": "TINYINT",
    "team0_hero_ids": "INTEGER[]",
    "team1_hero_ids": "INTEGER[]",
    "net_worth_diff": "BIGINT",
    "net_worth_ratio": "DOUBLE",
    "kill_diff": "BIGINT",
    **{
        f"{name}_{team}": "INTEGER"
        for name in (*PER_TEAM_COUNTS, "since_mid_boss_claim_s", "respawn_wait_s", *HERO_SLOTS)
        for team in (0, 1)
    },
}


def write_parquet(con: duckdb.DuckDBPyConnection, rows: list[dict[str, Any]], path: Path) -> None:
    for row in rows:
        if set(row) != set(OUTPUT_COLUMNS):
            raise ValueError(f"row columns differ from OUTPUT_COLUMNS: {sorted(set(row) ^ set(OUTPUT_COLUMNS))}")
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, default=str) + "\n")
    columns = ", ".join(f"'{name}': '{kind}'" for name, kind in OUTPUT_COLUMNS.items())
    con.execute(
        f"""COPY (SELECT * FROM read_json('{f.name}', format = 'newline_delimited', columns = {{{columns}}})
                  ORDER BY match_id, t_s)
            TO '{path}' (FORMAT parquet)"""
    )
    Path(f.name).unlink()


def win_rate(rows: list[dict[str, Any]]) -> str:
    matches = {r["match_id"]: r["team0_won"] for r in rows}
    return f"{sum(matches.values()) / len(matches):.3f}" if matches else "n/a"


def matches_on(rows: list[dict[str, Any]], update: datetime | None) -> int:
    return len({r["match_id"] for r in rows if r["game_update"] == update})


def leader_win_rate(rows: list[dict[str, Any]], t_s: int) -> str:
    """How often the team ahead in net worth at t_s goes on to win (ties left out)."""
    at_t = [r for r in rows if r["t_s"] == t_s and r["net_worth_diff"] != 0]
    if not at_t:
        return "n/a"
    wins = sum((r["net_worth_diff"] > 0) == bool(r["team0_won"]) for r in at_t)
    return f"{wins / len(at_t):.3f} ({len(at_t)} matches)"


def report(
    *,
    manifest: dict[str, Any],
    partition_ranges: list[tuple[int, datetime, datetime]],
    patch_start: datetime,
    min_badge: int,
    drops: dict[str, int],
    level_counts: dict[str, int],
    splits: dict[str, list[dict[str, Any]]],
) -> str:
    lines = [
        "# Training data report",
        "",
        f"Built {datetime.now().isoformat(timespec='seconds')} from manifest version {manifest['version']}.",
        f"Current patch starts {patch_start.isoformat(sep=' ')} UTC (newest entry of {dump.BIG_PATCH_DAYS_URL}).",
        f"Team badge threshold: {min_badge}.",
        "",
        "## Partitions",
        "",
        "| partition | first start_time | last start_time |",
        "|---|---|---|",
        *(f"| {p} | {lo} | {hi} |" for p, lo, hi in partition_ranges),
        "",
        "## Matches dropped per filter step, in order",
        "",
        "| step | dropped |",
        "|---|---|",
        *(f"| {step} | {n} |" for step, n in drops.items()),
        "",
        "## Ranked matches kept at each rank level",
        "",
        "| both teams at least | matches |",
        "|---|---|",
        *(f"| {name} ({badge}) | {level_counts[name]} |" for name, badge in RANK_LEVELS.items()),
        "",
        "## Splits",
        "",
        "| split | matches | rows | Team0 win rate |",
        "|---|---|---|---|",
        *(
            f"| {name} | {len({r['match_id'] for r in rows})} | {len(rows)} | {win_rate(rows)} |"
            for name, rows in splits.items()
        ),
        "",
        "## Matches per game update (big patch days and Steam announcements, "
        f"{dump.STEAM_ANNOUNCEMENTS_URL.split('?')[0]})",
        "",
        "| game update (UTC) | train | test |",
        "|---|---|---|",
        *(
            f"| {update} | {matches_on(splits['train'], update)} | {matches_on(splits['test'], update)} |"
            for update in sorted({r["game_update"] for r in splits["train"] + splits["test"]}, key=str)
        ),
        "",
        "## Rows per snapshot time (train and test)",
        "",
        "| t_s | rows |",
        "|---|---|",
    ]
    main_rows = splits["train"] + splits["test"]
    counts = Counter(r["t_s"] for r in main_rows)
    lines += [f"| {t} | {n} |" for t, n in sorted(counts.items())]
    lines += [
        "",
        "## Net worth leader wins (train and test)",
        "",
        "| t_s | leader win rate |",
        "|---|---|",
        *(f"| {t} | {leader_win_rate(main_rows, t)} |" for t in LEADER_TIMES_S),
        "",
    ]
    if len({r["match_id"] for r in main_rows}) < MIN_MAIN_MATCHES:
        lines += [f"Warning: fewer than {MIN_MAIN_MATCHES} matches in train and test.", ""]
    return "\n".join(lines)


def main() -> None:
    args = parse_args()
    data_dir: Path = args.data_dir
    raw_dir = data_dir / "raw"
    data_dir.mkdir(parents=True, exist_ok=True)

    manifest = dump.fetch_manifest()
    big_days = dump.big_patch_days()
    patch_start = max(big_days)
    updates = dump.game_updates(big_days)
    partitions = dump.compacted_partitions(manifest, args.partitions)

    con = duckdb.connect()
    con.execute("SET TimeZone = 'UTC'")
    con.execute(f"SET temp_directory = '{raw_dir / 'tmp'}'")
    dump.load_extensions(con)
    for i, partition in enumerate(partitions, 1):
        print(f"partition {partition} ({i}/{len(partitions)})", flush=True)
        dump.cache_partition(con, manifest, partition, raw_dir)

    filters = [str(raw_dir / f"filters_{p}.parquet") for p in partitions]
    players = [str(raw_dir / f"players_{p}.parquet") for p in partitions]
    # The dump stores start_time with a time zone; work in naive UTC like the patch dates.
    utc = "* REPLACE (timezone('UTC', start_time) AS start_time)"
    con.execute(f"CREATE VIEW filters AS SELECT {utc} FROM read_parquet({filters})")
    con.execute(f"CREATE VIEW players AS SELECT {utc} FROM read_parquet({players})")
    partition_ranges = con.execute(
        f"""SELECT match_id // {dump.PARTITION_SIZE} AS p, min(start_time), max(start_time)
            FROM filters GROUP BY p ORDER BY p"""
    ).fetchall()

    level_counts = {
        name: len(select_matches(con, "filters", min_badge=badge, patch_start=patch_start).main)
        for name, badge in RANK_LEVELS.items()
    }
    selection = select_matches(con, "filters", min_badge=args.min_badge, patch_start=patch_start)

    main_rows = training_rows(con, selection.main, big_days, updates)
    start_times = {r["match_id"]: r["start_time"] for r in main_rows}
    train_ids, test_ids = split_matches(start_times, args.test_fraction)
    assert train_ids.isdisjoint(test_ids)
    splits = {
        "train": [r for r in main_rows if r["match_id"] in train_ids],
        "test": [r for r in main_rows if r["match_id"] in test_ids],
        "private_lobby": training_rows(con, selection.private_lobby, big_days, updates),
    }
    for name, rows in splits.items():
        write_parquet(con, rows, data_dir / f"{name}.parquet")

    text = report(
        manifest=manifest,
        partition_ranges=partition_ranges,
        patch_start=patch_start,
        min_badge=args.min_badge,
        drops=selection.drops,
        level_counts=level_counts,
        splits=splits,
    )
    (data_dir / "report.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
