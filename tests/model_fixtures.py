"""Small synthetic matches in the shape of module 01 rows, with features from the real feature function."""

from datetime import datetime, timedelta

import numpy as np

from deadlock_winprob.features import GameState, TeamState, features

SNAPSHOTS = [180, 360, 540, 720, 900, 1200, 1500, 1800, 2100]


def team(rng: np.random.Generator, t_s: int, edge: float) -> TeamState:
    """A plausible team at t_s; edge > 0 makes it a little stronger."""
    minutes = t_s / 60
    objectives = minutes / 6 * (1 + edge)
    return TeamState(
        net_worth=int(6 * 450 * minutes * (1 + 0.15 * edge) + rng.normal(0, 800)),
        kills=int(max(0, minutes * (1 + edge) + rng.normal(0, 2))),
        heroes_alive=int(rng.integers(3, 7)),
        guardians=int(min(3, rng.poisson(min(objectives, 3)))),
        walkers=int(min(3, rng.poisson(max(0, objectives - 2)))),
        barrack_bosses=int(min(3, rng.poisson(max(0, objectives - 4) / 2))),
        shrines=int(min(2, rng.poisson(max(0, objectives - 5) / 3))),
        patrons=0,
        mid_boss_claims=int(rng.poisson(max(0, minutes - 15) / 15 * (1 + edge))),
        last_mid_boss_claim_s=None,
    )


def with_last_claim(state: TeamState, rng: np.random.Generator, t_s: int) -> TeamState:
    if state.mid_boss_claims == 0:
        return state
    claim = int(rng.integers(max(900, t_s - 900), t_s + 1)) if t_s >= 900 else None
    return TeamState(**{**state.__dict__, "last_mid_boss_claim_s": claim})


def synthetic_rows(n_matches: int, seed: int, first_match_id: int = 1) -> list[dict]:
    """Rows like data/train.parquet. Team0 wins more often when it is stronger."""
    rng = np.random.default_rng(seed)
    start = datetime(2026, 12, 1)
    rows = []
    for i in range(n_matches):
        match_id = first_match_id + i
        edge = float(rng.normal(0, 0.6))
        won = int(rng.random() < 1 / (1 + np.exp(-2.5 * edge)))
        for t_s in SNAPSHOTS:
            t0 = with_last_claim(team(rng, t_s, edge / 2), rng, t_s)
            t1 = with_last_claim(team(rng, t_s, -edge / 2), rng, t_s)
            rows.append(
                {
                    "match_id": match_id,
                    "start_time": start + timedelta(minutes=37 * i),
                    "t_s": t_s,
                    "team0_won": won,
                    **features(GameState(t_s, t0, t1)),
                }
            )
    return rows


def even_state(t_s: int) -> dict:
    """Both teams equal at t_s, no mid boss claimed yet."""
    side = TeamState(
        net_worth=int(2700 * t_s / 60),
        kills=t_s // 120,
        heroes_alive=5,
        guardians=1,
        walkers=1 if t_s >= 1200 else 0,
        barrack_bosses=0,
        shrines=0,
        patrons=0,
        mid_boss_claims=0,
        last_mid_boss_claim_s=None,
    )
    return features(GameState(t_s, side, side))
