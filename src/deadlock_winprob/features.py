"""Game state at time t and the one feature function shared by training, replay and live."""

from dataclasses import dataclass

# Median respawn time in seconds by minute of death, from the deaths of the fit matches.
# Rebuilt and checked by `uv run python -m deadlock_winprob.respawn_table`.
# The match data has each death's real duration, the live feed has none, so both use this table.
# From minute 40 on, the respawn time stays at the last value.
RESPAWN_S_BY_MINUTE = (
    8, 8, 8, 8, 8, 9, 11, 13, 15, 17,
    19, 21, 23, 25, 27, 29, 31, 33, 35, 37,
    40, 43, 46, 50, 53, 56, 59, 62, 66, 69,
    71, 72, 74, 75, 77, 78, 80, 81, 83, 84,
    85,
)  # fmt: skip


def expected_respawn_s(died_s: int) -> int:
    """When a hero who died at died_s is expected back, from RESPAWN_S_BY_MINUTE. Last Stand is left out."""
    return died_s + RESPAWN_S_BY_MINUTE[min(died_s // 60, len(RESPAWN_S_BY_MINUTE) - 1)]


@dataclass(frozen=True)
class PlayerState:
    """One player at time t. died_s is when the current death started, None while alive."""

    hero_id: int
    died_s: int | None = None


@dataclass(frozen=True)
class TeamState:
    """What one team has at time t. Objective counts are enemy buildings this team destroyed."""

    net_worth: int
    kills: int
    heroes_alive: int
    guardians: int
    walkers: int
    barrack_bosses: int
    shrines: int
    patrons: int
    mid_boss_claims: int
    last_mid_boss_claim_s: int | None
    mid_boss_kills: int = 0  # mid bosses this team killed; a steal is a kill without the claim
    players: tuple[PlayerState, ...] = ()  # empty when player details are unknown


@dataclass(frozen=True)
class GameState:
    """Everything known at game time t_s (seconds)."""

    t_s: int
    team0: TeamState
    team1: TeamState


PER_TEAM_COUNTS = (
    "heroes_alive",
    "guardians",
    "walkers",
    "barrack_bosses",
    "shrines",
    "patrons",
    "mid_boss_claims",
    "mid_boss_kills",
)


TEAM_SIZE = 6
NO_HERO = 0  # hero id of an unknown player; no hero has it
HERO_SLOTS = tuple(f"hero{slot}" for slot in range(1, TEAM_SIZE + 1))


def _since(t_s: int, claim_s: int | None) -> int | None:
    return None if claim_s is None else t_s - claim_s


def respawn_wait_s(team: TeamState, t_s: int) -> int:
    """Seconds the team's dead heroes still have to wait, added up, by the respawn table."""
    return sum(max(0, expected_respawn_s(p.died_s) - t_s) for p in team.players if p.died_s is not None)


def features(state: GameState) -> dict[str, float | int | None]:
    """Features from Team0's side. Per-team features end in _0 (Team0) or _1 (Team1).

    hero1_0 to hero6_0 are Team0's hero ids in increasing order, NO_HERO where unknown.
    """
    t0, t1 = state.team0, state.team1
    out: dict[str, float | int | None] = {
        "t_s": state.t_s,
        "net_worth_diff": t0.net_worth - t1.net_worth,
        "net_worth_ratio": t0.net_worth / t1.net_worth if t1.net_worth > 0 else None,
        "kill_diff": t0.kills - t1.kills,
    }
    for name in PER_TEAM_COUNTS:
        out[f"{name}_0"] = getattr(t0, name)
        out[f"{name}_1"] = getattr(t1, name)
    out["since_mid_boss_claim_s_0"] = _since(state.t_s, t0.last_mid_boss_claim_s)
    out["since_mid_boss_claim_s_1"] = _since(state.t_s, t1.last_mid_boss_claim_s)
    out["respawn_wait_s_0"] = respawn_wait_s(t0, state.t_s)
    out["respawn_wait_s_1"] = respawn_wait_s(t1, state.t_s)
    for team, side in (("0", t0), ("1", t1)):
        hero_ids = sorted(p.hero_id for p in side.players)[:TEAM_SIZE]
        hero_ids += [NO_HERO] * (TEAM_SIZE - len(hero_ids))
        for slot, hero_id in zip(HERO_SLOTS, hero_ids):
            out[f"{slot}_{team}"] = hero_id
    return out
