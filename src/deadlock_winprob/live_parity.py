"""Compare the GameState replayed from recordings with game_state_at built from the dump.

At every dump stats snapshot that the recording covers, objective counts, Mid Boss kills and
claims, kills and heroes alive must match exactly, and net worth within 1% per team.

The official state comes from the dump, or from /v1/matches/{id}/metadata saved as
<metadata-dir>/<match_id>.json when the dump does not have the match yet.

Usage: uv run python -m deadlock_winprob.live_parity recordings/157279687.jsonl.gz ... [--metadata-dir DIR] [--model PATH] [--out docs/live-parity.md]
"""

import argparse
import dataclasses
import json
from pathlib import Path
from typing import Any

import duckdb

from deadlock_winprob import dump
from deadlock_winprob.features import GameState, TeamState, features, respawn_wait_s
from deadlock_winprob.live_events import read_recording
from deadlock_winprob.live_state import End, Gap, timeline
from deadlock_winprob.model import Model, load
from deadlock_winprob.training_data import STATS_DELAY_S, PlayerRow, game_state_at

NET_WORTH_TOLERANCE = 0.01
P_DIFF_SHOWN = 0.02  # seconds whose probability moves more than this are counted in the report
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
EXACT_FIELDS = tuple(f.name for f in dataclasses.fields(TeamState) if f.name not in ("net_worth", "players"))
# Fields the dump records with event times, so they can be compared at every second, not only at
# the stats snapshots: buildings, Mid Bosses and deaths.
TIMED_FIELDS = tuple(name for name in EXACT_FIELDS if name != "kills")


def dump_players(con: duckdb.DuckDBPyConnection, manifest: dict[str, Any], match_id: int) -> list[PlayerRow]:
    """The 12 player rows of a match, newest version of each, ordered by slot."""
    urls = dump.partition_urls(manifest, match_id // dump.PARTITION_SIZE)
    names = ", ".join(f'"{c}"' for c in dump.PLAYER_COLUMNS)
    rows = con.execute(
        f"""SELECT {names}
            FROM ({dump.select_rows(urls, (*dump.PLAYER_COLUMNS, "account_id", "created_at"), f"match_id = {match_id}")})
            QUALIFY row_number() OVER (PARTITION BY account_id ORDER BY created_at DESC) = 1
            ORDER BY player_slot"""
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
            "death_details.killer_player_slot": [d.get("killer_player_slot") for d in p["death_details"]],
            "stats.time_stamp_s": [s["time_stamp_s"] for s in p["stats"]],
            "stats.net_worth": [s["net_worth"] for s in p["stats"]],
            "stats.kills": [s["kills"] for s in p["stats"]],
        }
        for p in sorted(info["players"], key=lambda p: p["player_slot"])
    ]


def snapshot_times(players: list[PlayerRow]) -> list[int]:
    """The seconds the stats snapshots describe, strictly before the end: the training row times."""
    end = players[0]["duration_s"]
    return sorted({t + STATS_DELAY_S for p in players for t in p["stats.time_stamp_s"] if t + STATS_DELAY_S < end})


def player_fields(state: GameState, team: str) -> dict[str, Any]:
    """What the model reads from a team's players: its heroes and its respawn wait."""
    side = getattr(state, team)
    return {"heroes": sorted(p.hero_id for p in side.players), "respawn_wait_s": respawn_wait_s(side, state.t_s)}


def differences(
    live: GameState, official: GameState, fields: tuple[str, ...] = EXACT_FIELDS, net_worth: bool = True
) -> list[str]:
    """Each field that does not match, as 'team field: live vs dump'."""
    out = []
    for team in ("team0", "team1"):
        a, b = getattr(live, team), getattr(official, team)
        for name in fields:
            if getattr(a, name) != getattr(b, name):
                out.append(f"{team} {name}: {getattr(a, name)} vs {getattr(b, name)}")
        pa, pb = player_fields(live, team), player_fields(official, team)
        for name in pa:
            if pa[name] != pb[name]:
                out.append(f"{team} {name}: {pa[name]} vs {pb[name]}")
        if net_worth and abs(a.net_worth - b.net_worth) > NET_WORTH_TOLERANCE * max(b.net_worth, 1):
            out.append(f"{team} net_worth: {a.net_worth} vs {b.net_worth}")
    return out


def deaths_by_team(players: list[PlayerRow], t_s: int) -> dict[str, int]:
    """Deaths at or before t_s, by the team that died. Where the killer's slot is known, only
    deaths to an enemy hero count: a death to troopers or neutrals is nobody's kill."""
    team_of_slot = {p["player_slot"]: p["team"] for p in players}
    out = {"Team0": 0, "Team1": 0}
    for p in players:
        known = "death_details.killer_player_slot" in p
        killers = p["death_details.killer_player_slot"] if known else [None] * len(p["death_details.game_time_s"])
        for time_s, killer in zip(p["death_details.game_time_s"], killers):
            by_enemy = not known or team_of_slot.get(killer) not in (None, p["team"])
            if time_s <= t_s and by_enemy:
                out[p["team"]] += 1
    return out


def with_timed_fields(live: GameState, official: GameState) -> GameState:
    """The live state with the dump's buildings, Mid Bosses, heroes alive and players (heroes and deaths)."""
    teams = {
        team: dataclasses.replace(
            getattr(live, team), **{f: getattr(getattr(official, team), f) for f in (*TIMED_FIELDS, "players")}
        )
        for team in ("team0", "team1")
    }
    return dataclasses.replace(live, **teams)


def compare(recording: Path, players: list[PlayerRow], model: Model) -> dict[str, Any]:
    live: dict[int, GameState] = {}
    gaps: list[Gap] = []
    end = End()
    for item in timeline(read_recording(recording)):
        if isinstance(item, GameState):
            live[item.t_s] = item
        elif isinstance(item, Gap):
            gaps.append(item)
        else:
            end = item
    times = snapshot_times(players)
    covered = [t for t in times if t in live]
    official = {t: game_state_at(players, t) for t in live}
    mismatches = {t: diff for t in covered if (diff := differences(live[t], official[t]))}

    def p_diff(a: GameState, b: GameState) -> float:
        return model.predict(features(a)) - model.predict(features(b))

    kills_equal_deaths = 0
    for t in covered:
        deaths = deaths_by_team(players, t)
        kills_equal_deaths += (live[t].team0.kills, live[t].team1.kills) == (deaths["Team1"], deaths["Team0"])
    net_worth_equal = sum(
        (live[t].team0.net_worth, live[t].team1.net_worth) == (official[t].team0.net_worth, official[t].team1.net_worth)
        for t in covered
    )
    seconds = [t for t in sorted(live) if t < players[0]["duration_s"]]
    timed = {t: diff for t in seconds if (diff := differences(live[t], official[t], TIMED_FIELDS, net_worth=False))}
    timed_p = {t: p_diff(live[t], with_timed_fields(live[t], official[t])) for t in timed}
    return {
        "live_seconds": (min(live), max(live)) if live else None,
        "snapshots": len(times),
        "covered": len(covered),
        "mismatches": mismatches,
        "kills_equal_deaths": kills_equal_deaths,
        "net_worth_equal": net_worth_equal,
        "snapshot_p_diff": max((abs(p_diff(live[t], official[t])) for t in covered), default=0.0),
        "seconds": len(seconds),
        "timed_mismatches": timed,
        "timed_p_diff": max((abs(d) for d in timed_p.values()), default=0.0),
        "timed_p_seconds": sum(abs(d) > P_DIFF_SHOWN for d in timed_p.values()),
        "gaps": gaps,
        "winner": (end.winner, {"Team0": 0, "Team1": 1}[players[0]["winning_team"]]),
        "mid_boss": list(
            zip(
                players[0]["mid_boss.team_killed"],
                players[0]["mid_boss.team_claimed"],
                players[0]["mid_boss.destroyed_time_s"],
            )
        ),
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

- Kills: the live team kills are compared with the other team's deaths to an enemy hero in the
  dump, which the dump records per death. The dump's per-player kills do not always add up to them.
- Stats delay: a stats snapshot stamped S in the dump holds net worth and kills as live has them at
  second S + 2, so its training row, and this comparison, are at S + 2. A net worth update that
  lands within that second can still differ.
- Mid Boss claim: the dump gives the claim to the killing team, dated at the kill, and to the
  other team if it picks up the last Rejuvenator. Live does the same, so a steal shows a few
  seconds after the kill, at the other team's pickup.
- Last Stand: when a Patron loses its first phase, the remaining respawn time of its team's dead
  heroes is cut. The dump's death duration leaves the cut out; training applies it, and the result
  matches the live respawns to the second (one hero 1 s off, in 157245594).
- One-second differences: the dump keeps whole seconds, so a death, respawn or building that falls
  close to a second boundary can land one second apart.
- Respawn wait: both sides use the same respawn table from the time of death, so they differ only
  when a death time is a second apart, or when a hero was already dead when the stream was joined
  (live does not know when it died and counts a wait of 0).
"""


def report(results: dict[int, dict[str, Any]]) -> str:
    lines = [
        "# Live parity",
        "",
        "GameState replayed from each recording, compared with `game_state_at` built from the dump at every",
        "stats snapshot the recording covers. Objective counts, Mid Boss kills and claims, kills and heroes",
        f"alive must match exactly; net worth within {NET_WORTH_TOLERANCE:.0%} per team. The probability difference",
        "at a snapshot is between the live and the dump state, with the picked model.",
        "",
        "| match | live seconds | snapshots covered | with a mismatch | live kills equal dump deaths | net worth equal | max probability difference |",
        "|---|---|---|---|---|---|---|",
    ]
    for match_id, r in results.items():
        seconds = f"{r['live_seconds'][0]}-{r['live_seconds'][1]}" if r["live_seconds"] else "none"
        lines.append(
            f"| {match_id} | {seconds} | {r['covered']} of {r['snapshots']} | {len(r['mismatches'])} "
            f"| {r['kills_equal_deaths']} of {r['covered']} | {r['net_worth_equal']} of {r['covered']} "
            f"| {r['snapshot_p_diff']:.4f} |"
        )
    lines += [
        "",
        "Buildings, Mid Bosses and heroes alive have event times in the dump, so they are also compared at",
        "every second the recording covers before the end of the match. The probability difference there",
        "is between the live state and the same state with the dump's values for these fields.",
        "",
        f"| match | seconds compared | with a mismatch | max probability difference | seconds above {P_DIFF_SHOWN} | gaps | winner live / dump |",
        "|---|---|---|---|---|---|---|",
    ]
    for match_id, r in results.items():
        gaps = ", ".join(f"{g.from_s}-{g.to_s}" for g in r["gaps"]) or "none"
        live_winner, dump_winner = r["winner"]
        lines.append(
            f"| {match_id} | {r['seconds']} | {len(r['timed_mismatches'])} | {r['timed_p_diff']:.4f} "
            f"| {r['timed_p_seconds']} | {gaps} | {'none' if live_winner is None else f'Team{live_winner}'} / Team{dump_winner} |"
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
    parser.add_argument("--model", type=Path, default=Path("models/model.json"))
    parser.add_argument("--out", type=Path, default=Path("docs/live-parity.md"))
    args = parser.parse_args()
    model = load(args.model)
    manifest: dict[str, Any] | None = None
    con = duckdb.connect()
    results = {}
    for recording in args.recordings:
        match_id = int(recording.name.split(".")[0])
        saved = args.metadata_dir / f"{match_id}.json" if args.metadata_dir else None
        if saved and saved.exists():
            players = metadata_players(json.loads(saved.read_text(encoding="utf-8"))["match_info"])
        else:
            if manifest is None:  # only needed for a match without saved metadata
                manifest = dump.fetch_manifest()
                dump.load_extensions(con)
            players = dump_players(con, manifest, match_id)
        if len(players) != 12:
            print(f"{match_id}: {len(players)} player rows in the dump, skipped")
            continue
        results[match_id] = compare(recording, players, model)
    args.out.write_text(report(results), encoding="utf-8")
    print(args.out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
