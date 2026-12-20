"""Turn match_player rows from the deadlock-api dump into training rows."""

from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import duckdb

from deadlock_winprob.features import GameState, PlayerState, TeamState, features

# One match_player row: column name as in the dump -> value.
PlayerRow = dict[str, Any]

TEAMS = ("Team0", "Team1")
# A stats snapshot stamped S holds the game as it was at S + 2 (checked against live recordings).
STATS_DELAY_S = 2
# Last Stand: when a team's Patron loses its first phase, the remaining respawn time of its dead
# heroes is cut once: by 20 s from 30 s up, to 10 s between 10 and 30 s, unchanged at 10 s or less.
LAST_STAND_CUT_S = 20
LAST_STAND_FLOOR_S = 10
OTHER_TEAM = {"Team0": "Team1", "Team1": "Team0"}

# Columns game_state_at and match_rows read.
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


def objective_tier(team_objective: str) -> str | None:
    """Feature name for a building in objectives.team_objective. Core ends the game and is no feature."""
    if team_objective.startswith("Tier1"):
        return "guardians"
    if team_objective.startswith("Tier2"):
        return "walkers"
    if team_objective.startswith("BarrackBoss"):
        return "barrack_bosses"
    if team_objective.startswith("TitanShieldGenerator"):
        return "shrines"
    if team_objective == "Titan":
        return "patrons"
    return None


def _snapshot_value(player: PlayerRow, column: str, t_s: int) -> int:
    """Value of a stats array at the newest snapshot that describes t_s or earlier, 0 before the first one."""
    i = bisect_right(player["stats.time_stamp_s"], t_s - STATS_DELAY_S)
    return player[column][i - 1] if i > 0 else 0


def respawn_s(died_s: int, duration_s: int, patron_fell_s: int | None) -> int:
    """When a death ends. The dump's duration leaves out the Last Stand cut."""
    respawn = died_s + duration_s
    if patron_fell_s is None or not died_s < patron_fell_s < respawn:
        return respawn
    remaining = respawn - patron_fell_s
    if remaining >= LAST_STAND_FLOOR_S + LAST_STAND_CUT_S:
        return respawn - LAST_STAND_CUT_S
    return min(respawn, patron_fell_s + LAST_STAND_FLOOR_S)


def _patron_fell_s(match: PlayerRow, team: str) -> int | None:
    """When the Patron of team lost its first phase, None if it did not."""
    for kind, owner, destroyed_s in zip(
        match["objectives.team_objective"], match["objectives.team"], match["objectives.destroyed_time_s"]
    ):
        if kind == "Titan" and owner == team and destroyed_s > 0:
            return destroyed_s
    return None


def _died_s(player: PlayerRow, t_s: int, patron_fell_s: int | None) -> int | None:
    """When the player's death at t_s started, None if alive at t_s."""
    deaths = zip(player["death_details.game_time_s"], player["death_details.death_duration_s"])
    started = [died for died, duration in deaths if died <= t_s < respawn_s(died, duration, patron_fell_s)]
    return max(started) if started else None


def _is_alive(player: PlayerRow, t_s: int, patron_fell_s: int | None) -> bool:
    return _died_s(player, t_s, patron_fell_s) is None


def game_state_at(players: list[PlayerRow], t_s: int) -> GameState:
    """Fill a GameState from the 12 player rows of one match, using only what happened at or before t_s.

    objectives.* and mid_boss.* are match level and repeated on every player row.
    objectives.team is the owner of the building, so a destroyed building counts for the other team.
    A destroyed_time_s of 0 means the building is still standing.
    """
    match = players[0]
    counts: dict[str, dict[str, int]] = {
        team: {"guardians": 0, "walkers": 0, "barrack_bosses": 0, "shrines": 0, "patrons": 0} for team in TEAMS
    }
    for kind, owner, destroyed_s in zip(
        match["objectives.team_objective"], match["objectives.team"], match["objectives.destroyed_time_s"]
    ):
        tier = objective_tier(kind)
        if tier is None or owner not in OTHER_TEAM or not 0 < destroyed_s <= t_s:
            continue
        counts[OTHER_TEAM[owner]][tier] += 1

    claims = {team: 0 for team in TEAMS}
    last_claim: dict[str, int | None] = {team: None for team in TEAMS}
    for team, claimed_s in zip(match["mid_boss.team_claimed"], match["mid_boss.destroyed_time_s"]):
        if team in claims and claimed_s <= t_s:
            claims[team] += 1
            last_claim[team] = max(claimed_s, last_claim[team] or 0)
    kills = {team: 0 for team in TEAMS}
    for team, killed_s in zip(match["mid_boss.team_killed"], match["mid_boss.destroyed_time_s"]):
        if team in kills and killed_s <= t_s:
            kills[team] += 1

    def team_state(team: str) -> TeamState:
        members = sorted((p for p in players if p["team"] == team), key=lambda p: p["player_slot"])
        patron_fell_s = _patron_fell_s(match, team)
        return TeamState(
            net_worth=sum(_snapshot_value(p, "stats.net_worth", t_s) for p in members),
            kills=sum(_snapshot_value(p, "stats.kills", t_s) for p in members),
            heroes_alive=sum(_is_alive(p, t_s, patron_fell_s) for p in members),
            mid_boss_claims=claims[team],
            last_mid_boss_claim_s=last_claim[team],
            mid_boss_kills=kills[team],
            players=tuple(
                PlayerState(
                    hero_id=p["hero_id"],
                    net_worth=_snapshot_value(p, "stats.net_worth", t_s),
                    died_s=_died_s(p, t_s, patron_fell_s),
                )
                for p in members
            ),
            **counts[team],
        )

    return GameState(t_s=t_s, team0=team_state("Team0"), team1=team_state("Team1"))


def match_rows(players: list[PlayerRow]) -> list[dict[str, Any]]:
    """One row per stats snapshot of the match, at the second the snapshot describes, strictly
    before the end of the match.

    The dump has a last snapshot at duration_s, the moment the Core dies; it is left out.
    """
    match = players[0]
    snapshots = sorted(
        {t + STATS_DELAY_S for p in players for t in p["stats.time_stamp_s"] if t + STATS_DELAY_S < match["duration_s"]}
    )
    hero_ids = {
        team: [p["hero_id"] for p in sorted(players, key=lambda p: p["player_slot"]) if p["team"] == team]
        for team in TEAMS
    }
    return [
        {
            "match_id": match["match_id"],
            "start_time": match["start_time"],
            "t_s": t_s,
            "features": features(game_state_at(players, t_s)),
            "team0_won": int(match["winning_team"] == "Team0"),
            "team0_hero_ids": hero_ids["Team0"],
            "team1_hero_ids": hero_ids["Team1"],
        }
        for t_s in snapshots
    ]


def patch_for(start_time: datetime, big_patch_days: list[datetime]) -> str | None:
    """Date of the newest big patch at or before start_time, as YYYY-MM-DD."""
    earlier = [day for day in big_patch_days if day <= start_time]
    return max(earlier).date().isoformat() if earlier else None


def update_for(start_time: datetime, updates: list[datetime]) -> datetime | None:
    """Release time of the newest game update at or before start_time."""
    earlier = [update for update in updates if update <= start_time]
    return max(earlier) if earlier else None


@dataclass(frozen=True)
class MatchSelection:
    main: set[int]
    private_lobby: set[int]
    drops: dict[str, int]


def contiguous_rank(badge: int) -> int:
    """Badge (tier * 10 + subrank 1-6) on a scale with no gaps: 6 steps per tier."""
    return (badge // 10) * 6 + badge % 10 - 1


def select_matches(
    con: duckdb.DuckDBPyConnection, table: str, *, min_badge: int, patch_start: datetime
) -> MatchSelection:
    """Apply the match filters in order and count the matches each step drops.

    Ranked matches go to main; PrivateLobby matches have no rank data and skip the badge filter.
    A team's badge is the average of its players' player_rank_initial_display_rank on the
    contiguous scale, leaving out players with no rank (0 or missing).
    """
    rank = "CAST(player_rank_initial_display_rank AS INTEGER)"
    contiguous = f"CASE WHEN {rank} > 0 THEN ({rank} // 10) * 6 + {rank} % 10 - 1 END"
    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE match_summary AS
        SELECT
            match_id,
            any_value(start_time) AS start_time,
            any_value(match_mode) AS match_mode,
            any_value(game_mode) AS game_mode,
            any_value(match_outcome) AS match_outcome,
            any_value(winning_team) AS winning_team,
            bool_or(coalesce(not_scored, false)) AS not_scored,
            count(*) AS players,
            count(DISTINCT player_slot) AS slots,
            count(*) FILTER (WHERE team = 'Team0') AS team0_players,
            max(abandon_match_time_s) AS abandon_s,
            avg({contiguous}) FILTER (WHERE team = 'Team0') AS team0_rank,
            avg({contiguous}) FILTER (WHERE team = 'Team1') AS team1_rank
        FROM {table}
        GROUP BY match_id
        """
    )
    threshold = contiguous_rank(min_badge)
    steps = [
        ("game_mode", "game_mode = 'Normal'"),
        ("match_outcome", "match_outcome = 'TeamWin' AND winning_team IN ('Team0', 'Team1')"),
        ("not_scored", "NOT not_scored"),
        ("match_mode", "match_mode IN ('Ranked', 'PrivateLobby')"),
        ("players", "players = 12 AND slots = 12 AND team0_players = 6"),
        ("abandons", "abandon_s = 0"),
        ("patch", f"start_time >= TIMESTAMP '{patch_start.isoformat(sep=' ')}'"),
        (
            "badge",
            f"match_mode = 'PrivateLobby' OR (team0_rank >= {threshold} AND team1_rank >= {threshold})",
        ),
    ]
    passed = "TRUE"
    drops = {}
    for name, condition in steps:
        (dropped,) = con.execute(
            f"SELECT count(*) FROM match_summary WHERE ({passed}) AND NOT coalesce(({condition}), false)"
        ).fetchone()
        drops[name] = dropped
        passed = f"{passed} AND coalesce(({condition}), false)"

    def ids(mode: str) -> set[int]:
        rows = con.execute(f"SELECT match_id FROM match_summary WHERE ({passed}) AND match_mode = '{mode}'")
        return {match_id for (match_id,) in rows.fetchall()}

    return MatchSelection(main=ids("Ranked"), private_lobby=ids("PrivateLobby"), drops=drops)


def split_matches(start_times: dict[int, datetime], test_fraction: float) -> tuple[set[int], set[int]]:
    """Split match ids into train and test; test holds the newest matches by start time."""
    ordered = sorted(start_times, key=lambda match_id: (start_times[match_id], match_id))
    n_test = round(len(ordered) * test_fraction)
    cut = len(ordered) - n_test
    return set(ordered[:cut]), set(ordered[cut:])
