"""Score the saved models on matches newer than every match they were trained or tested on.

Nothing is refitted: the models in models/ are loaded as they are. Rows come from compacted
dump partitions newer than the newest partition in data/test.parquet, with the filters of
the training data, and only matches that start after the newest train or test match are kept.

Usage: uv run python -m deadlock_winprob.fresh_test
"""

import argparse
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb
import numpy as np

from deadlock_winprob import dump
from deadlock_winprob.build_training_data import RANK_LEVELS, training_rows, write_parquet
from deadlock_winprob.metrics import TIME_BUCKETS
from deadlock_winprob.model import KINDS, Model, TrainingRow, load, read_rows
from deadlock_winprob.train_model import Interval, by_update, dlns_ids, score_table, scores_by_bucket
from deadlock_winprob.training_data import select_matches

MIN_MATCHES = 30  # fewer matches than this are not scored: the intervals would say nothing


def newer_partitions(manifest: dict[str, Any], last_partition: int) -> list[int]:
    """Compacted partitions after last_partition, oldest first."""
    compacted = dump.compacted_partitions(manifest, count=len(manifest["tables"]["match_player"]["files"]))
    return sorted(p for p in compacted if p > last_partition)


def keep_after(rows: list[TrainingRow], newest_seen: datetime) -> list[TrainingRow]:
    """Rows of matches that start strictly after newest_seen."""
    return [r for r in rows if r["start_time"] > newest_seen]


def score_saved(models_dir: Path, rows: list[TrainingRow]) -> dict[str, dict[str, dict[str, Interval]]]:
    """Scores of every saved model, loaded from models_dir as it is."""
    paths = {kind: models_dir / f"{kind}.json" for kind in KINDS} | {"picked": models_dir / "model.json"}
    predictions = {kind: np.array(load(path).predict_rows(rows)) for kind, path in paths.items()}
    return scores_by_bucket(rows, predictions)


def update_section(rows: list[TrainingRow], picked: Model, updates: list[datetime]) -> list[str]:
    """One line per game update the rows were played on, scored by the picked model."""
    return [
        "### By game update",
        "",
        f"Scored by the picked model. The newest game update known when this was built is {max(updates)} UTC.",
        "",
        "| update (UTC) | matches | log loss | ECE | mean p | win rate |",
        "|---|---|---|---|---|---|",
        *(
            f"| {u['update'].removesuffix(' (test, picked)')} | {u['matches']} | {u['log loss']:.4f} | {u['ECE']:.4f} "
            f"| {u['mean p']:.3f} | {u['win rate']:.3f} |"
            for u in by_update([], rows, picked)
        ),
        "",
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Score the saved models on newer matches, without refitting.")
    parser.add_argument("--min-badge", type=int, default=RANK_LEVELS["Ascendant"])
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--models-dir", type=Path, default=Path("models"))
    parser.add_argument("--docs-dir", type=Path, default=Path("docs"))
    args = parser.parse_args()

    seen = read_rows(args.data_dir / "train.parquet") + read_rows(args.data_dir / "test.parquet")
    newest_seen = max(r["start_time"] for r in seen)
    last_partition = max(r["match_id"] for r in seen) // dump.PARTITION_SIZE
    manifest = dump.fetch_manifest()
    partitions = newer_partitions(manifest, last_partition)
    if not partitions:
        print(f"No compacted partition after {last_partition} yet. Run this again later.")
        return

    raw_dir = args.data_dir / "raw"
    big_days = dump.big_patch_days()
    updates = dump.game_updates(big_days)
    con = duckdb.connect()
    con.execute("SET TimeZone = 'UTC'")
    dump.load_extensions(con)
    for partition in partitions:
        print(f"partition {partition}", flush=True)
        dump.cache_partition(con, manifest, partition, raw_dir)
    utc = "* REPLACE (timezone('UTC', start_time) AS start_time)"
    for view in ("filters", "players"):
        files = [str(raw_dir / f"{view}_{p}.parquet") for p in partitions]
        con.execute(f"CREATE VIEW {view} AS SELECT {utc} FROM read_parquet({files})")
    selection = select_matches(con, "filters", min_badge=args.min_badge, patch_start=max(big_days))
    ranked = keep_after(training_rows(con, selection.main, big_days, updates), newest_seen)
    dlns = dlns_ids(args.docs_dir / "dlns-match-ids.csv")
    lobby = keep_after(training_rows(con, selection.private_lobby & dlns, big_days, updates), newest_seen)
    if not ranked:
        print("No ranked match newer than the test set passed the filters.")
        return
    write_parquet(con, ranked, args.data_dir / "fresh_test.parquet")

    lines = [
        "# Fresh test",
        "",
        f"Built {datetime.now().date().isoformat()} by `uv run python -m deadlock_winprob.fresh_test`. "
        f"Partitions {partitions[0]} to {partitions[-1]}, matches starting after {newest_seen:%Y-%m-%d %H:%M} UTC. "
        "The saved models are scored as they are; nothing is refitted.",
        "",
    ]
    for name, rows in (("Ascendant+ ranked", ranked), ("DLNS games", lobby)):
        if len({r["match_id"] for r in rows}) < MIN_MATCHES:
            lines += [f"## {name}", "", "Too few matches to score.", ""]
            continue
        table = score_saved(args.models_dir, rows)
        lines += [f"## {name}", "", f"{len({r['match_id'] for r in rows})} matches, {len(rows)} rows.", ""]
        for bucket in ("all", *TIME_BUCKETS):
            lines += [f"### {'All times' if bucket == 'all' else bucket}", "", *score_table(table[bucket]), ""]
        lines += update_section(rows, load(args.models_dir / "model.json"), updates)
    (args.docs_dir / "fresh-test.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
