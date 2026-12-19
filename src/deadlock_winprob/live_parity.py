"""Compare the GameState replayed from recordings with game_state_at built from the dump.

At every dump stats snapshot that the recording covers, objective counts, Mid Boss kills and
claims, kills and heroes alive must match exactly, and net worth within 1% per team.

The official state comes from the dump, or from /v1/matches/{id}/metadata saved as
<metadata-dir>/<match_id>.json when the dump does not have the match yet.

Usage: uv run python -m deadlock_winprob.live_parity recordings/157279687.jsonl.gz ... [--metadata-dir DIR] [--out docs/live-parity.md]
"""

import argparse
import dataclasses
import json
from pathlib import Path
from typing import Any

import duckdb

from deadlock_winprob import dump
from deadlock_winprob.features import GameState, TeamState
from deadlock_winprob.live_events import read_recording
from deadlock_winprob.live_state import Gap, timeline
from deadlock_winprob.training_data import PlayerRow, game_state_at

NET_WORTH_TOLERANCE = 0.01
# ECitadelTeamObjective ids, named as in the dump's objectives.team_objective.
OBJECTIVE_NAMES = {
    0: "Core",
    **{lane: f"Tier1Lane{lane}" for lane in range(1, 5)},
    **{4 + lane: f"Tier2Lane{lane}" for lane in range(1, 5)},
    9: "Titan",
    10: "TitanShieldGenerator1",
    11: "TitanShieldGenerator2",
    **{11 + lane: f"BarrackBossLane{lane}" for lane in range(1, 5)},
}
EXACT_FIELDS = tuple(f.name for f in dataclasses.fields(TeamState) if f.name != "net_worth")
# Fields the dump records with event times, so they can be compared at every second, not only at
# the stats snapshots: buildings, Mid Bosses and deaths.
TIMED_FIELDS = tuple(name for name in EXACT_FIELDS if name != "kills")


def dump_players(con: duckdb.DuckDBPyConnection, manifest: dict[str, Any], match_id: int) -> list[PlayerRow]:
    """The 12 player rows of a match, newest version of each, ordered by slot."""
    urls = dump.partition_urls(manifest, match_id // dump.PARTITION_SIZE)
    columns = ", ".join(f'"{c}"' for c in dump.PLAYER_COLUMNS)
    rows = con.execute(
        f"""SELECT {columns} FROM read_parquet($urls, union_by_name = true) WHERE match_id = $match_id
            QUALIFY row_number() OVER (PARTITION BY account_id ORDER BY created_at DESC) = 1
            ORDER BY player_slot""",
        {"urls": urls, "match_id": match_id},
    ).fetchall()
    return [dict(zip(dump.PLAYER_COLUMNS, row)) for row in rows]


def metadata_players(info: dict[str, Any]) -> list[PlayerRow]:
    """Player rows in the dump's shape from a match metadata response's match_info."""
    team = {0: "Team0", 1: "Team1"}
    objectives = info["objectives"]
    match = {
        "match_id": info["match_id"],
        "duration_s": info["duration_s"],
        "winning_team": team[info["winning_team"]],
        "objectives.team_objective": [OBJECTIVE_NAMES.get(o["team_objective_id"], "") for o in objectives],
        "objectives.team": [team[o["team"]] for o in objectives],
        "objectives.destroyed_time_s": [o["destroyed_time_s"] or 0 for o in objectives],
        "mid_boss.team_killed": [team[m["team_killed"]] for m in info["mid_boss"]],
        "mid_boss.team_claimed": [team[m["team_claimed"]] for m in info["mid_boss"]],
        "mid_boss.destroyed_time_s": [m["destroyed_time_s"] for m in info["mid_boss"]],
    }
    return [
        {
            **match,
            "team": team[p["team"]],
            "player_slot": p["player_slot"],
            "hero_id": p["hero_id"],
            "death_details.game_time_s": [d["game_time_s"] for d in p["death_details"]],
            "death_details.death_duration_s": [d["death_duration_s"] for d in p["death_details"]],
            "stats.time_stamp_s": [s["time_stamp_s"] for s in p["stats"]],
            "stats.net_worth": [s["net_worth"] for s in p["stats"]],
            "stats.kills": [s["kills"] for s in p["stats"]],
        }
        for p in sorted(info["players"], key=lambda p: p["player_slot"])
    ]


def snapshot_times(players: list[PlayerRow]) -> list[int]:
    """Stats snapshot times strictly before the end, as in training."""
    end = players[0]["duration_s"]
    return sorted({t for p in players for t in p["stats.time_stamp_s"] if t < end})


def differences(live: GameState, official: GameState, fields: tuple[str, ...] = EXACT_FIELDS, net_worth: bool = True) -> list[str]:
    """Each field that does not match, as 'team field: live vs dump'."""
    out = []
    for team in ("team0", "team1"):
        a, b = getattr(live, team), getattr(official, team)
        for name in fields:
            if getattr(a, name) != getattr(b, name):
                out.append(f"{team} {name}: {getattr(a, name)} vs {getattr(b, name)}")
        if net_worth and abs(a.net_worth - b.net_worth) > NET_WORTH_TOLERANCE * max(b.net_worth, 1):
            out.append(f"{team} net_worth: {a.net_worth} vs {b.net_worth}")
    return out


def compare(recording: Path, players: list[PlayerRow]) -> dict[str, Any]:
    live: dict[int, GameState] = {}
    gaps: list[Gap] = []
    for item in timeline(read_recording(recording)):
        if isinstance(item, GameState):
            live[item.t_s] = item
        else:
            gaps.append(item)
    times = snapshot_times(players)
    covered = [t for t in times if t in live]
    mismatches = {t: diff for t in covered if (diff := differences(live[t], game_state_at(players, t)))}
    seconds = [t for t in sorted(live) if t < players[0]["duration_s"]]
    timed = {
        t: diff
        for t in seconds
        if (diff := differences(live[t], game_state_at(players, t), TIMED_FIELDS, net_worth=False))
    }
    return {
        "seconds": len(seconds),
        "timed_mismatches": timed,
        "live_seconds": (min(live), max(live)) if live else None,
        "snapshots": len(times),
        "covered": len(covered),
        "gaps": gaps,
        "mismatches": mismatches,
        "mid_boss": list(zip(players[0]["mid_boss.team_killed"], players[0]["mid_boss.team_claimed"], players[0]["mid_boss.destroyed_time_s"])),
    }


def runs(mismatches: dict[int, list[str]]) -> list[str]:
    """Consecutive seconds with the same differences, one line each."""
    lines: list[str] = []
    start = prev = None
    for t, diff in [*sorted(mismatches.items()), (None, None)]:
        if prev is not None and (t != prev + 1 or diff != mismatches[prev]):
            seconds = f"{start} s" if start == prev else f"{start}-{prev} s"
            lines.append(f"- {seconds}: " + "; ".join(mismatches[prev]))
            start = None
        if start is None:
            start = t
        prev = t
    return lines


KNOWN_DIFFERENCES = """\
## Known differences

- Kills: at all 11 compared snapshots, the live team kills equal the other team's deaths in the
  dump. The dump's per-player kills do not add up to those deaths: they differ by up to 3 per team
  and snapshot. The probability from live and dump state differs by at most 0.007 at these snapshots.
- Mid Boss claim: the dump dates the claim at the kill, live knows it at the first Rejuvenator
  pickup, about 7 s later, and moves it if the other team picks up the last one.
- Late respawns: late in a game several heroes of one team can respawn at the same moment, 4 to
  20 s before the death duration in the dump says. Live counts them alive from the respawn.
- One-second differences: the dump keeps whole seconds, so a death, respawn or building that falls
  close to a second boundary can land one second apart.
"""


def report(results: dict[int, dict[str, Any]]) -> str:
    lines = [
        "# Live parity",
        "",
        "GameState replayed from each recording, compared with `game_state_at` built from the dump at every",
        "stats snapshot the recording covers. Objective counts, Mid Boss kills and claims, kills and heroes",
        f"alive must match exactly; net worth within {NET_WORTH_TOLERANCE:.0%} per team.",
        "",
        "Buildings, Mid Bosses and deaths have event times in the dump, so they are also compared at every",
        "second the recording covers before the end of the match.",
        "",
        "| match | live seconds | snapshots covered | snapshots with a mismatch | seconds compared | seconds with a mismatch | gaps |",
        "|---|---|---|---|---|---|---|",
    ]
    for match_id, r in results.items():
        seconds = f"{r['live_seconds'][0]}-{r['live_seconds'][1]}" if r["live_seconds"] else "none"
        gaps = ", ".join(f"{g.from_s}-{g.to_s}" for g in r["gaps"]) or "none"
        lines.append(
            f"| {match_id} | {seconds} | {r['covered']} of {r['snapshots']} | {len(r['mismatches'])} "
            f"| {r['seconds']} | {len(r['timed_mismatches'])} | {gaps} |"
        )
    for match_id, r in results.items():
        lines += ["", f"## {match_id}", "", f"Mid Bosses in the dump (killed, claimed, second): {r['mid_boss']}", ""]
        lines.append("Stats snapshots:" if r["mismatches"] else "Stats snapshots: no mismatch.")
        for t, diff in r["mismatches"].items():
            lines.append(f"- {t} s: " + "; ".join(diff))
        lines += ["", "Every second:" if r["timed_mismatches"] else "Every second: no mismatch."]
        lines += runs(r["timed_mismatches"])
    return "\n".join(lines) + "\n\n" + KNOWN_DIFFERENCES


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare replayed recordings with the dump.")
    parser.add_argument("recordings", type=Path, nargs="+", help="recordings/<match_id>.jsonl.gz")
    parser.add_argument("--metadata-dir", type=Path, help="saved metadata responses, used before the dump")
    parser.add_argument("--out", type=Path, default=Path("docs/live-parity.md"))
    args = parser.parse_args()
    manifest = dump.fetch_json(dump.MANIFEST_URL)
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs;")
    results = {}
    for recording in args.recordings:
        match_id = int(recording.name.split(".")[0])
        saved = args.metadata_dir / f"{match_id}.json" if args.metadata_dir else None
        if saved and saved.exists():
            players = metadata_players(json.loads(saved.read_text())["match_info"])
        else:
            players = dump_players(con, manifest, match_id)
        if len(players) != 12:
            print(f"{match_id}: {len(players)} player rows in the dump, skipped")
            continue
        results[match_id] = compare(recording, players)
    args.out.write_text(report(results))
    print(args.out.read_text())


if __name__ == "__main__":
    main()
