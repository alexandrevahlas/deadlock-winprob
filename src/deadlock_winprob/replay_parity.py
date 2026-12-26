"""Compare full match replays, read through the live code, with the training rows built from the dump.

At every training row of a match with a replay, the counts should be equal, the net worth close,
and the model's odds close. A replay covers the whole match, so this checks many more matches
than the recordings behind docs/live-parity.md.

Usage:
  uv run python -m deadlock_winprob.replay_parity [--new N]

`--new N` first downloads and reads up to N more matches, the newest first, since Valve deletes
replays after about 30 days. It needs the live-events server built with server/replay-events.patch
(see docs/how-it-works.md). Rows are kept in data/replay/rows/, one file per match. The report on every match
there goes to docs/replay-parity.md.
"""

import argparse
import json
import os
import urllib.error
from http.client import HTTPException
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
from zstandard import ZstdError

from deadlock_winprob import dump
from deadlock_winprob.build_training_data import write_parquet
from deadlock_winprob.model import Model, load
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

Row = dict[str, Any]
Pairs = dict[int, list[tuple[Row, Row]]]  # shift in seconds -> (replay row, dump row)

ID_COLUMNS = ("match_id", "start_time", "patch", "game_update", "team0_won", "team0_hero_ids", "team1_hero_ids")
COUNTS = (
    "heroes_alive", "guardians", "walkers", "barrack_bosses", "shrines", "patrons", "mid_boss_claims", "mid_boss_kills",
)  # fmt: skip
TIMES = ("respawn_wait_s", "since_mid_boss_claim_s")
SHIFTS_S = range(-3, 4)

KNOWN_DIFFERENCES = """## Known differences

- Kills: the dump's per-player kills do not always add up to the other team's deaths, while live kills
  do, so the kill difference is the input that differs most often.
- Mid Boss steals: the dump dates every claim at the kill. Live gives the claim to the team that made
  the kill and moves it when the other team picks up the last Rejuvenator, a few seconds later. Live is
  right for the second it shows. A training row that falls between the kill and the pickup already knows
  about the steal, a small look-ahead. The claims differ in the number of rows shown above.
- Whole seconds: the dump keeps whole seconds, so a death, respawn or building close to a second
  boundary can land one second apart.""".splitlines()


def match_rows(states: ReplayStates, dump_rows: list[Row]) -> list[Row]:
    """One row per second from 0 on, with the match's ids, patch and label from its dump rows."""
    ids = {key: dump_rows[0][key] for key in ID_COLUMNS}
    return [{**ids, **features} for t_s, features in sorted(states.seconds.items()) if t_s >= 0]


def drop_reason(states: ReplayStates, team0_won: int) -> str | None:
    """Why a replay cannot be compared, or None."""
    if states.error is not None:
        return f"error: {states.error}"
    if states.winner is None:
        return "no winner"
    if states.gaps:
        return f"gaps: {states.gaps[:3]}"
    if (states.winner == 0) != bool(team0_won):
        return "winner differs from the dump"
    return None


def remove(path: Path) -> None:
    """Empty, then delete a replay file. Docker's file sharing can keep a deleted file open, which
    holds its space until Docker restarts; an emptied file holds none."""
    if path.exists():
        os.truncate(path, 0)
        path.unlink()


def read_match(match_id: int, url: str, dump_rows: list[Row], replay_dir: Path, server: str) -> str | None:
    """Download and read one replay and write its rows. Returns why it was dropped, or None."""
    try:
        data = download(url)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return "no longer on Valve's servers"
        raise
    replay = replay_dir / "files" / f"{match_id}.dem"
    try:
        decompress(data, replay)
        states = replay_states(replay_events(replay.name, server))
    finally:
        remove(replay)
        remove(replay.with_suffix(".tmp"))
    reason = drop_reason(states, dump_rows[0]["team0_won"])
    if reason is None:
        out = replay_dir / "rows" / f"{match_id}.parquet"
        write_parquet(duckdb.connect(), match_rows(states, dump_rows), out.with_suffix(".tmp"))
        out.with_suffix(".tmp").rename(out)
    return reason


def dropped_matches(replay_dir: Path) -> dict[int, str]:
    """Matches that could not be compared, with the reason. A match's last line counts."""
    log = replay_dir / "matches.jsonl"
    records = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    latest = {r["match_id"]: r["dropped"] for r in records}
    return {match_id: reason for match_id, reason in latest.items() if reason}


def newest(rows_by_match: dict[int, list[Row]], count: int) -> list[int]:
    return sorted(rows_by_match, key=lambda m: (rows_by_match[m][0]["start_time"], m), reverse=True)[:count]


def add_matches(dump_rows: list[Row], count: int, replay_dir: Path, server: str) -> None:
    rows_by_match: dict[int, list[Row]] = {}
    for row in dump_rows:
        rows_by_match.setdefault(row["match_id"], []).append(row)
    done = {int(p.stem) for p in (replay_dir / "rows").glob("*.parquet")} | set(dropped_matches(replay_dir))
    con = duckdb.connect()
    dump.load_extensions(con)
    unread = [m for m in rows_by_match if m not in done]
    salts = read_salts(con, salt_urls(dump.fetch_manifest()), unread)
    (replay_dir / "files").mkdir(parents=True, exist_ok=True)
    (replay_dir / "rows").mkdir(parents=True, exist_ok=True)
    with (replay_dir / "matches.jsonl").open("a", encoding="utf-8") as log:
        for match_id in newest({m: rows_by_match[m] for m in salts}, count):
            try:
                reason = read_match(
                    match_id, replay_url(match_id, *salts[match_id]), rows_by_match[match_id], replay_dir, server
                )
            except (
                OSError,
                HTTPException,
                ZstdError,
            ) as error:  # a bad download: not logged, so the next run tries again
                print(f"{match_id}: {error!r}", flush=True)
                continue
            log.write(json.dumps({"match_id": match_id, "dropped": reason}) + "\n")
            log.flush()
            print(f"{match_id}: {reason or 'read'}", flush=True)


def read_rows(con: duckdb.DuckDBPyConnection, sql: str) -> list[Row]:
    result = con.execute(sql)
    names = [d[0] for d in result.description]
    return [dict(zip(names, values)) for values in result.fetchall()]


def paired_rows(con: duckdb.DuckDBPyConnection, replay_rows: str, dump_files: list[Path]) -> tuple[Pairs, int]:
    """For each shift, every dump row with its replay's row that many seconds later. Also the
    number of dump rows without a replay row at the same second."""
    files = ", ".join(f"'{path}'" for path in dump_files)
    con.execute(f"CREATE OR REPLACE TEMP VIEW replay AS SELECT * FROM read_parquet('{replay_rows}')")
    con.execute(
        f"""CREATE OR REPLACE TEMP TABLE official AS SELECT * FROM read_parquet([{files}])
            WHERE match_id IN (SELECT DISTINCT match_id FROM replay)"""
    )
    official = {(r["match_id"], r["t_s"]): r for r in read_rows(con, "SELECT * FROM official ORDER BY match_id, t_s")}
    con.execute(
        f"""CREATE OR REPLACE TEMP TABLE shifted AS
            SELECT match_id, t_s + shift AS t_s, shift FROM official, range({SHIFTS_S.start}, {SHIFTS_S.stop}) s(shift)"""
    )
    pairs: Pairs = {shift: [] for shift in SHIFTS_S}
    for row in read_rows(
        con, "SELECT replay.*, shift FROM replay JOIN shifted USING (match_id, t_s) ORDER BY match_id, t_s, shift"
    ):
        shift = row.pop("shift")
        pairs[shift].append((row, official[row["match_id"], row["t_s"] - shift]))
    return pairs, len(official) - len(pairs[0])


def counts_equal(a: Row, b: Row) -> bool:
    return all(a[f"{name}_{side}"] == b[f"{name}_{side}"] for name in COUNTS for side in (0, 1))


def best_shifts(pairs: Pairs) -> dict[int, int]:
    """For each match, the shift at which the souls differ least: 0 when both clocks agree."""
    gaps: dict[int, dict[int, list[int]]] = {}
    for shift, rows in pairs.items():
        for replay, official in rows:
            gap = abs(replay["net_worth_diff"] - official["net_worth_diff"])
            gaps.setdefault(official["match_id"], {}).setdefault(shift, []).append(gap)
    return {m: min(by_shift, key=lambda s: (float(np.mean(by_shift[s])), abs(s))) for m, by_shift in gaps.items()}


def compare(pairs: Pairs, model: Model) -> dict[str, Any]:
    same_second = pairs[0]
    close = {(b["match_id"], b["t_s"]) for shift in (-1, 0, 1) for a, b in pairs[shift] if counts_equal(a, b)}
    replay, official = [a for a, _ in same_second], [b for _, b in same_second]
    with_official_kills = [{**a, "kill_diff": b["kill_diff"]} for a, b in same_second]
    p, p_official, p_kills = (np.array(model.predict_rows(rows)) for rows in (replay, official, with_official_kills))
    return {
        "matches": len({b["match_id"] for b in official}),
        "rows": len(same_second),
        "equal": sum(counts_equal(a, b) for a, b in same_second),
        "equal_within_1s": sum((b["match_id"], b["t_s"]) in close for b in official),
        "differ_by_input": {
            name: sum(any(a[f"{name}_{s}"] != b[f"{name}_{s}"] for s in (0, 1)) for a, b in same_second)
            for name in (*COUNTS, *TIMES)
        },
        "souls_gap": np.array([abs(a["net_worth_diff"] - b["net_worth_diff"]) for a, b in same_second]),
        "kills_gap": np.array([abs(a["kill_diff"] - b["kill_diff"]) for a, b in same_second]),
        "p_gap": np.abs(p - p_official),
        "p_gap_kills": np.abs(p - p_kills),
        "shifts": np.array(list(best_shifts(pairs).values())),
    }


def report(result: dict[str, Any], left_out: int, dropped: dict[int, str]) -> str:
    def spread(name: str, scale: float, digits: int) -> str:
        values = result[name] * scale
        cells = [values.mean(), *np.quantile(values, (0.5, 0.95, 0.99)), values.max()]
        return " | ".join(f"{v:,.{digits}f}" for v in cells)

    rows, shifts = result["rows"], result["shifts"]
    reasons = [reason.split(":")[0] if reason.startswith(("gaps", "error")) else reason for reason in dropped.values()]
    lines = [
        "# Replay parity",
        "",
        "Full match replays, read through the live code, against the training rows built from the dump for",
        "the same matches. Regenerate with `uv run python -m deadlock_winprob.replay_parity`.",
        "",
        f"- Matches: {result['matches']:,}, with {rows:,} rows compared. Another {left_out} rows have no replay row at their second.",
        "- The replay's winner agrees with the dump in all of them; a match where it does not is dropped and counted below.",
        f"- All counts equal (heroes alive, buildings, Mid Boss kills and claims): {result['equal']:,} rows ({result['equal'] / rows:.1%}),",
        f"  and {result['equal_within_1s']:,} ({result['equal_within_1s'] / rows:.1%}) within one second, since the dump keeps whole seconds.",
        f"- Clock: the souls fit best at the same second in {np.mean(shifts == 0):.1%} of matches, and within one second in {np.mean(abs(shifts) <= 1):.1%}.",
        "",
        "| gap at a row, replay against dump | mean | median | 95% | 99% | max |",
        "|---|---|---|---|---|---|",
        f"| probability, points | {spread('p_gap', 100, 2)} |",
        f"| probability from kills alone, points | {spread('p_gap_kills', 100, 2)} |",
        f"| net worth difference, souls | {spread('souls_gap', 1, 0)} |",
        f"| kill difference | {spread('kills_gap', 1, 1)} |",
        "",
        "| input | rows that differ |",
        "|---|---|",
        *(f"| {name} | {n:,} |" for name, n in result["differ_by_input"].items()),
        "",
        *KNOWN_DIFFERENCES,
        "",
        "| matches not compared | number |",
        "|---|---|",
        *(f"| {reason} | {reasons.count(reason):,} |" for reason in sorted(set(reasons))),
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare full match replays with the training rows.")
    parser.add_argument("--new", type=int, default=0, help="read up to this many more matches first")
    parser.add_argument("--server", default=REPLAY_SERVER)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--model", type=Path, default=Path("models/model.json"))
    parser.add_argument("--out", type=Path, default=Path("docs/replay-parity.md"))
    args = parser.parse_args()
    replay_dir = args.data_dir / "replay"
    dump_files = [args.data_dir / f"{split}.parquet" for split in ("train", "test")]
    con = duckdb.connect()
    if args.new:
        files = ", ".join(f"'{path}'" for path in dump_files)
        add_matches(
            read_rows(con, f"SELECT * FROM read_parquet([{files}]) ORDER BY match_id, t_s"),
            args.new,
            replay_dir,
            args.server,
        )
    if not list((replay_dir / "rows").glob("*.parquet")):
        raise SystemExit("no replay rows yet: run with --new N")
    pairs, left_out = paired_rows(con, str(replay_dir / "rows" / "*.parquet"), dump_files)
    args.out.write_text(
        report(compare(pairs, load(args.model)), left_out, dropped_matches(replay_dir)), encoding="utf-8"
    )
    print(args.out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
