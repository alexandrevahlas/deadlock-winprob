"""Game state at time t and the one feature function shared by training, replay and live."""

from dataclasses import dataclass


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


def _since(t_s: int, claim_s: int | None) -> int | None:
    return None if claim_s is None else t_s - claim_s


def features(state: GameState) -> dict[str, float | int | None]:
    """Features from Team0's side. Per-team features end in _0 (Team0) or _1 (Team1)."""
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
    return out
