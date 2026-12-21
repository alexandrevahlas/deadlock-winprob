"""Per-second rows from full match replays of the train and test matches.

Usage:
  uv run python -m deadlock_winprob.build_replay_data [--splits train test] [--limit N] [--workers N]

Needs the live-events server built with server/live-events.patch, with data/replay/files mounted
as /replays (see the README). Matches are taken oldest first, since Valve deletes replays after
about 30 days. Each match is written to data/replay/rows/<match_id>.parquet, with its fight state
in data/replay/fights/, or logged in data/replay/matches.jsonl when it is dropped, so a stopped run
picks up where it left off. The replay salts come from data/replay/salts.parquet when it is there, else from the dump.
Replay files are deleted once read.
"""

import argparse
import json
import os
import shutil
import tempfile
import threading
import time
import urllib.error
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from deadlock_winprob import dump
from deadlock_winprob.build_training_data import write_parquet
from deadlock_winprob.model import VALIDATION_FRACTION
from deadlock_winprob.training_data import split_matches
from deadlock_winprob.replays import (
    REPLAY_SERVER,
    ReplayStates,
    decompress,
    download,
    read_salts,
    replay_events,
    replay_states,
    replay_url,
    salt_urls,
)

ROW_KEYS = ("match_id", "start_time", "patch", "game_update", "team0_won", "team0_hero_ids", "team1_hero_ids")
PARITY_FIELDS = (
    "heroes_alive_0", "heroes_alive_1", "guardians_0", "guardians_1", "walkers_0", "walkers_1",
    "barrack_bosses_0", "barrack_bosses_1", "shrines_0", "shrines_1", "patrons_0", "patrons_1",
    "mid_boss_claims_0", "mid_boss_claims_1", "mid_boss_kills_0", "mid_boss_kills_1",
)  # fmt: skip
FIGHT_COLUMNS = {"t_s": "INTEGER"} | {
    f"{name}_{side}": kind
    for name, kind in (
        ("net_worths", "INTEGER[]"), ("alive", "BOOLEAN[]"), ("healths", "INTEGER[]"), ("max_healths", "INTEGER[]"),
        ("rejuv_active", "BOOLEAN"), ("rejuv_revives_used", "INTEGER"), ("last_rift_s", "INTEGER"), ("has_urn", "BOOLEAN"),
    )
    for side in (0, 1)
}  # fmt: skip


@dataclass(frozen=True)
class Job:
    match_id: int
    url: str
    dump_rows: list[dict[str, Any]]  # the match's module 01 rows, for the label, ids and parity
    data_dir: Path
    server: str
    min_free_gb: float


def exit_with_parent(check_s: float = 1.0) -> None:
    """Pool initializer: end the worker once the run that started it is gone, so a stopped run
    leaves no workers downloading. Their replay files are removed by the next run."""
    parent = os.getppid()

    def watch() -> None:
        while os.getppid() == parent:
            time.sleep(check_s)
        os._exit(1)

    threading.Thread(target=watch, daemon=True).start()


def remove(path: Path) -> None:
    """Empty, then delete a replay file. Docker's file sharing can keep a deleted file open, which
    holds its space until Docker restarts; an emptied file holds none."""
    if path.exists():
        os.truncate(path, 0)
        path.unlink()


def wait_for_disk(path: Path, min_free_gb: float, wait_s: float = 60.0) -> None:
    """Block until the disk holding `path` has at least `min_free_gb` free."""
    while shutil.disk_usage(path).free < min_free_gb * 1e9:
        print(f"less than {min_free_gb:g} GB free on disk, waiting", flush=True)
        time.sleep(wait_s)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build per-second rows from full match replays.")
    parser.add_argument("--splits", nargs="+", default=["train", "test"])
    parser.add_argument("--limit", type=int, default=None, help="at most this many new matches")
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--validation-first", type=int, default=600, help="validation matches mixed in early, for a learning curve")
    parser.add_argument("--server", default=REPLAY_SERVER)
    parser.add_argument("--min-free-gb", type=float, default=15.0, help="pause downloads while the disk has less free")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    return parser.parse_args()


def match_rows(states: ReplayStates, dump_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per second from 0 on, with the match's ids, patch and label from its dump rows."""
    base = {key: dump_rows[0][key] for key in ROW_KEYS}
    return [{**base, **features} for t_s, features in sorted(states.seconds.items()) if t_s >= 0]


def write_fights(con: duckdb.DuckDBPyConnection, states: ReplayStates, path: Path) -> None:
    """One row of fight state per second from 0 on."""
    rows = [fight for t_s, fight in sorted(states.fights.items()) if t_s >= 0]
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
        f.writelines(json.dumps(row) + "\n" for row in rows)
    columns = ", ".join(f"'{name}': '{kind}'" for name, kind in FIGHT_COLUMNS.items())
    con.execute(
        f"""COPY (SELECT * FROM read_json('{f.name}', format = 'newline_delimited', columns = {{{columns}}}) ORDER BY t_s)
            TO '{path}' (FORMAT parquet, COMPRESSION zstd)"""
    )
    Path(f.name).unlink()


def drop_reason(states: ReplayStates, team0_won: int) -> str | None:
    """Why a replay's rows cannot be used, or None."""
    if states.error is not None:
        return f"error: {states.error}"
    if states.winner is None:
        return "no winner"
    if states.gaps:
        return f"gaps: {states.gaps[:3]}"
    if (states.winner == 0) != bool(team0_won):
        return "winner differs from the dump"
    return None


def parity(states: ReplayStates, dump_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Replay against dump at the dump's rows: counts that differ, and the largest souls gap."""
    rows = [r for r in dump_rows if r["t_s"] in states.seconds]
    differ = sum(any(states.seconds[r["t_s"]][f] != r[f] for f in PARITY_FIELDS) for r in rows)
    souls = max((abs(states.seconds[r["t_s"]]["net_worth_diff"] - r["net_worth_diff"]) for r in rows), default=None)
    return {"dump_rows": len(dump_rows), "compared": len(rows), "counts_differ": differ, "max_souls_gap": souls}


def build_match(job: Job) -> dict[str, Any]:
    """Download, read and write one match. Returns its log record."""
    record: dict[str, Any] = {"match_id": job.match_id}
    wait_for_disk(job.data_dir, job.min_free_gb)
    start = time.monotonic()
    try:
        data = download(job.url)
    except urllib.error.HTTPError as error:
        return {**record, "dropped": f"download: HTTP {error.code}"}
    record["download_s"] = round(time.monotonic() - start, 1)
    record["mb"] = round(len(data) / 1e6)
    files = job.data_dir / "replay" / "files"
    replay = files / f"{job.match_id}.dem"
    try:
        decompress(data, replay)
        del data
        start = time.monotonic()
        states = replay_states(replay_events(replay.name, job.server))
        record["parse_s"] = round(time.monotonic() - start, 1)
    finally:
        remove(replay)
        remove(replay.with_suffix(".tmp"))
    reason = drop_reason(states, job.dump_rows[0]["team0_won"])
    record["parity"] = parity(states, job.dump_rows)
    if reason is not None:
        return {**record, "dropped": reason}
    rows = match_rows(states, job.dump_rows)
    out = job.data_dir / "replay" / "rows" / f"{job.match_id}.parquet"
    tmp = out.with_suffix(".tmp")
    write_fights(duckdb.connect(), states, job.data_dir / "replay" / "fights" / f"{job.match_id}.parquet")
    write_parquet(duckdb.connect(), rows, tmp)
    tmp.rename(out)
    return {**record, "rows": len(rows)}


def job_order(start_times: dict[int, Any], validation: set[int], validation_first: int) -> list[int]:
    """Oldest first, since Valve deletes the oldest replays first, with one validation match in
    every three, spread over the validation dates, until `validation_first` of them are in, so a learning curve can be read early.
    Validation matches are the newest train matches, which would otherwise come last."""
    oldest = sorted(start_times, key=lambda m: (start_times[m], m))
    in_validation = [m for m in oldest if m in validation]
    early = in_validation[:: max(1, len(in_validation) // max(1, validation_first))][:validation_first]
    early_set = set(early)
    rest = [m for m in oldest if m not in early_set]
    order: list[int] = []
    while early or rest:
        order += rest[:2]
        rest = rest[2:]
        order += early[:1]
        early = early[1:]
    return order


def done_matches(data_dir: Path) -> set[int]:
    """Matches already written or dropped for good. Download errors other than 404 are retried."""
    done = {int(p.stem) for p in (data_dir / "replay" / "rows").glob("*.parquet")}
    log = data_dir / "replay" / "matches.jsonl"
    if log.exists():
        for line in log.read_text().splitlines():
            record = json.loads(line)
            if "dropped" in record and not record["dropped"].startswith("download: HTTP 5"):
                done.add(record["match_id"])
    return done


def main() -> None:
    args = parse_args()
    data_dir: Path = args.data_dir
    for sub in ("rows", "fights", "files"):
        (data_dir / "replay" / sub).mkdir(parents=True, exist_ok=True)
    for stale in (data_dir / "replay" / "files").iterdir():  # left by a run that was stopped
        remove(stale)
    con = duckdb.connect()
    con.execute("SET TimeZone = 'UTC'")
    con.execute("INSTALL httpfs; LOAD httpfs;")
    rows_by_match: dict[int, list[dict[str, Any]]] = {}
    split_ids: dict[str, set[int]] = {}
    for split in args.splits:
        result = con.execute(f"SELECT * FROM read_parquet('{data_dir / f'{split}.parquet'}') ORDER BY match_id, t_s")
        names = [d[0] for d in result.description]
        for values in result.fetchall():
            row = dict(zip(names, values))
            rows_by_match.setdefault(row["match_id"], []).append(row)
            split_ids.setdefault(split, set()).add(row["match_id"])
    done = done_matches(data_dir)
    salts_file = data_dir / "replay" / "salts.parquet"
    urls = [str(salts_file)] if salts_file.exists() else salt_urls(dump.fetch_json(dump.MANIFEST_URL))
    salts = read_salts(con, urls, rows_by_match)
    train_starts = {m: rows[0]["start_time"] for m, rows in rows_by_match.items() if m in split_ids.get("train", set())}
    _, validation = split_matches(train_starts, VALIDATION_FRACTION) if train_starts else (set(), set())
    starts = {m: rows[0]["start_time"] for m, rows in rows_by_match.items() if m in salts and m not in done}
    todo = job_order(starts, validation, args.validation_first)
    print(f"{len(rows_by_match)} matches, {len(salts)} with a replay salt, {len(done)} done, {len(todo)} to do", flush=True)
    todo = todo[: args.limit]
    jobs = [Job(m, replay_url(m, *salts[m]), rows_by_match[m], data_dir, args.server, args.min_free_gb) for m in todo]
    log = data_dir / "replay" / "matches.jsonl"
    with ProcessPoolExecutor(args.workers, initializer=exit_with_parent) as pool, log.open("a") as out:
        futures = {pool.submit(build_match, job): job.match_id for job in jobs}
        for i, future in enumerate(as_completed(futures), 1):
            try:
                record = future.result()
            except Exception as error:  # a broken match must not stop the run; it is retried next time
                print(f"{futures[future]} failed: {error!r}", flush=True)
                continue
            out.write(json.dumps(record) + "\n")
            out.flush()
            print(f"{i}/{len(jobs)} {json.dumps(record)}", flush=True)


if __name__ == "__main__":
    main()
