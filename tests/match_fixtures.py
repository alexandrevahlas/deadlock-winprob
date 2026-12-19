"""Small hand-made matches in the shape of match_player rows (one dict per player)."""

import copy
from datetime import datetime
from typing import Any

SNAPSHOTS = [180, 360, 540, 720, 900, 1200, 1300]
DURATION_S = 1300
TEAM0_SLOTS = [1, 2, 3, 4, 5, 6]
TEAM1_SLOTS = [7, 8, 9, 10, 11, 12]

# Match-level arrays, repeated on every player row as in the dump.
# objectives.team is the team that owns the building; destroyed_time_s 0 means not destroyed.
OBJECTIVES = [
    # (team_objective, owner, destroyed_time_s)
    ("Tier1Lane1", "Team1", 400),
    ("Tier1Lane3", "Team0", 540),
    ("Tier1Lane4", "Team1", 0),
    ("Tier2Lane1", "Team1", 700),
    ("BarrackBossLane1", "Team1", 1000),
    ("TitanShieldGenerator1", "Team1", 1100),
    ("Titan", "Team1", 1250),
    ("Core", "Team1", 1299),
]
MID_BOSS = [
    # (team_killed, team_claimed, destroyed_time_s)
    ("Team0", "Team0", 500),
    ("Team1", "Team1", 540),
    ("Team0", "Team0", 900),
]
DEATHS = {
    # slot: [(game_time_s, death_duration_s)]
    2: [(530, 20)],  # dead at 540
    3: [(500, 40)],  # respawns exactly at 540
    8: [(540, 10), (600, 30)],  # dies exactly at 540, then again after
}


def net_worth(slot: int, snapshot_index: int) -> int:
    base = 1000 if slot in TEAM0_SLOTS else 900
    return base * (snapshot_index + 1) + 10 * ((slot - 1) % 6)


def kills(slot: int, snapshot_index: int) -> int:
    if slot in TEAM0_SLOTS:
        return snapshot_index
    return snapshot_index if slot == 7 else 0


def make_match(match_id: int = 1, winning_team: str = "Team0") -> list[dict[str, Any]]:
    players = []
    for slot in TEAM0_SLOTS + TEAM1_SLOTS:
        deaths = DEATHS.get(slot, [])
        players.append(
            {
                "match_id": match_id,
                "start_time": datetime(2026, 12, 12, 20, 0),
                "duration_s": DURATION_S,
                "winning_team": winning_team,
                "team": "Team0" if slot in TEAM0_SLOTS else "Team1",
                "player_slot": slot,
                "hero_id": slot + 10,
                "net_worth": net_worth(slot, len(SNAPSHOTS) - 1),
                "kills": kills(slot, len(SNAPSHOTS) - 1),
                "objectives.team_objective": [o[0] for o in OBJECTIVES],
                "objectives.team": [o[1] for o in OBJECTIVES],
                "objectives.destroyed_time_s": [o[2] for o in OBJECTIVES],
                "mid_boss.team_killed": [m[0] for m in MID_BOSS],
                "mid_boss.team_claimed": [m[1] for m in MID_BOSS],
                "mid_boss.destroyed_time_s": [m[2] for m in MID_BOSS],
                "death_details.game_time_s": [d[0] for d in deaths],
                "death_details.death_duration_s": [d[1] for d in deaths],
                "stats.time_stamp_s": list(SNAPSHOTS),
                "stats.net_worth": [net_worth(slot, i) for i in range(len(SNAPSHOTS))],
                "stats.kills": [kills(slot, i) for i in range(len(SNAPSHOTS))],
            }
        )
    return players


OTHER_TEAM = {"Team0": "Team1", "Team1": "Team0"}


def swap_teams(players: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The same match with Team0 and Team1 exchanged everywhere."""
    swapped = copy.deepcopy(players)
    for p in swapped:
        p["team"] = OTHER_TEAM[p["team"]]
        p["winning_team"] = OTHER_TEAM[p["winning_team"]]
        for key in ("objectives.team", "mid_boss.team_killed", "mid_boss.team_claimed"):
            p[key] = [OTHER_TEAM[team] for team in p[key]]
    return swapped
