"""Rebuild RESPAWN_S_BY_MINUTE from the deaths of the fit matches, and check the stored table.

uv run python -m deadlock_winprob.respawn_table
"""

import argparse
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

import duckdb
import numpy as np

from deadlock_winprob.features import RESPAWN_S_BY_MINUTE
from deadlock_winprob.model import VALIDATION_FRACTION, read_rows, split_by_match

LAST_MINUTE = len(RESPAWN_S_BY_MINUTE) - 1  # deaths from this minute on share one value


def respawn_table(deaths: Iterable[tuple[int, int]], last_minute: int = LAST_MINUTE) -> tuple[int, ...]:
    """Median respawn time, rounded, for each minute of death 0..last_minute, from (died_s, duration_s) pairs."""
    by_minute: dict[int, list[int]] = defaultdict(list)
    for died_s, duration_s in deaths:
        by_minute[min(died_s // 60, last_minute)].append(duration_s)
    missing = [m for m in range(last_minute + 1) if not by_minute[m]]
    if missing:
        raise ValueError(f"no deaths in minutes {missing}")
    return tuple(round(float(np.median(by_minute[m]))) for m in range(last_minute + 1))


def fit_deaths(train_rows: list[dict], players: Iterable[dict]) -> list[tuple[int, int]]:
    """(died_s, duration_s) of every death in the fit matches of train. Validation and test deaths are left out."""
    fit_rows, _ = split_by_match(train_rows, VALIDATION_FRACTION)
    fit_ids = {r["match_id"] for r in fit_rows}
    return [
        (died_s, duration_s)
        for p in players
        if p["match_id"] in fit_ids
        for died_s, duration_s in zip(p["death_details.game_time_s"], p["death_details.death_duration_s"])
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    args = parser.parse_args()

    train_rows = read_rows(args.data_dir / "train.parquet")
    con = duckdb.connect()
    con.execute("CREATE TEMP TABLE wanted (match_id UBIGINT)")
    con.executemany("INSERT INTO wanted VALUES (?)", [(m,) for m in sorted({r["match_id"] for r in train_rows})])
    columns = ("match_id", "death_details.game_time_s", "death_details.death_duration_s")
    result = con.execute(
        f"SELECT {', '.join(f'"{c}"' for c in columns)} FROM read_parquet('{args.data_dir / 'raw' / 'players_*.parquet'}') "
        "WHERE match_id IN (SELECT match_id FROM wanted)"
    ).fetchall()
    table = respawn_table(fit_deaths(train_rows, (dict(zip(columns, values)) for values in result)))
    print("RESPAWN_S_BY_MINUTE =", table)
    print("matches the stored table" if table == RESPAWN_S_BY_MINUTE else "differs from the stored table")


if __name__ == "__main__":
    main()
