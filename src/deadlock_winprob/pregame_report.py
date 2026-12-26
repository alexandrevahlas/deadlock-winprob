"""Choose and score the pre-game prior on DLNS games, and write docs/pregame-report.md.

Usage:
  uv run python -m deadlock_winprob.pregame_report [--history PATH] [--model PATH] [--lobbies PATH] [--out PATH]

1. Rating K and half-life: walk-forward log loss on DLNS games from SELECT_FROM to CUTOFF
   (earlier games only warm the ratings up).
2. Pre-game, DLNS games from CUTOFF on: 50/50, the current model at 0:00 (heroes only), the
   ratings alone, and the model plus the rating edge.
3. Fade: DLNS games that also have game-state rows (the private lobby set), scored for each fade
   time on the older half by date, the newer half and all of them. The halves disagree, so
   pregame.FADE_S is a judgment call with no held-out check.
Intervals are 95% bootstraps that draw whole series, since games of one series are not independent.
"""

import argparse
import math
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from deadlock_winprob.features import GameState, PlayerState, TeamState, features
from deadlock_winprob.metrics import TIME_BUCKETS, bootstrap_indices, brier, favourite_wins, log_loss, time_bucket
from deadlock_winprob.model import Model, load, read_rows
from deadlock_winprob.pregame import (
    CUTOFF,
    DAY_S,
    DEFAULT_HISTORY,
    FADE_S,
    HALF_LIFE_DAYS,
    RATING_K,
    DlnsGame,
    add_prior,
    combine,
    logit,
    read_history,
    sigmoid,
    walk_forward,
)
from deadlock_winprob.train_model import dlns_ids

SELECT_FROM = "2026-03-01"
K_GRID = (0.05, 0.1, 0.15, 0.2, 0.3, 0.4)
HALF_LIFE_GRID = (30.0, 60.0, 90.0, 180.0, 365.0, math.inf)
SHRINK_GRID = (10, 30, 100)
WINDOW_GRID = (60.0, 120.0, math.inf)
HERO_WEIGHT_GRID = (0.25, 0.5, 1.0)
FADE_GRID = (0, 300, 600, 900, 1200, 1500, 1800, 2400, 3000, 3600)


def _unix(day: str) -> int:
    return int(datetime.fromisoformat(day).replace(tzinfo=UTC).timestamp())


def outcomes(games: list[DlnsGame]) -> np.ndarray:
    return np.array([1.0 if g.team0_won else 0.0 for g in games])


def choose_ratings(games: list[DlnsGame]) -> list[tuple[float, float, float]]:
    """(log loss, k, half-life) on games from SELECT_FROM to CUTOFF for every grid point, best first."""
    scored = [i for i, g in enumerate(games) if _unix(SELECT_FROM) <= g.start_time < _unix(CUTOFF)]
    y = outcomes(games)[scored]
    results = []
    for k in K_GRID:
        for half_life in HALF_LIFE_GRID:
            edges = np.array(walk_forward(games, k, half_life))[scored]
            results.append((log_loss(y, [sigmoid(e) for e in edges]), k, half_life))
    return sorted(results)


def start_probability(model: Model, heroes0: tuple[int, ...], heroes1: tuple[int, ...]) -> float:
    """The current model at 0:00 with only the heroes known: everything else even."""

    def team(heroes: tuple[int, ...]) -> TeamState:
        return TeamState(0, 0, len(heroes), 0, 0, 0, 0, 0, 0, None, 0, tuple(PlayerState(h) for h in heroes))

    return model.predict(features(GameState(0, team(heroes0), team(heroes1))))


def hero_adjustments(games: list[DlnsGame], shrink: float, window_days: float) -> list[float]:
    """Experiment, not used live: each game's DLNS hero edge for Team0 from the games before it.
    A hero's win rate over the last window_days is shrunk toward 50% by `shrink` pseudo games;
    the edge is the sum of Team0's heroes' logits minus Team1's."""
    out = []
    for i, game in enumerate(games):
        wins: dict[int, float] = {}
        played: dict[int, int] = {}
        for past in games[:i]:
            if game.start_time - past.start_time > window_days * DAY_S:
                continue
            for heroes, won in ((past.heroes0, past.team0_won), (past.heroes1, not past.team0_won)):
                for h in heroes:
                    played[h] = played.get(h, 0) + 1
                    wins[h] = wins.get(h, 0.0) + won
        edge = {
            h: logit((wins.get(h, 0.0) + shrink / 2) / (played.get(h, 0) + shrink)) for h in game.heroes0 + game.heroes1
        }
        out.append(sum(edge[h] for h in game.heroes0) - sum(edge[h] for h in game.heroes1))
    return out


def unrated_players(games: list[DlnsGame]) -> list[tuple[int, int]]:
    """For each game, how many of Team0's and Team1's players had no earlier DLNS game."""
    seen: set[int] = set()
    out = []
    for game in games:
        out.append((sum(a not in seen for a in game.team0), sum(a not in seen for a in game.team1)))
        seen.update(game.team0, game.team1)
    return out


def gain(y: np.ndarray, before: np.ndarray, after: np.ndarray, groups: list[str]) -> tuple[float, float, float]:
    """Drop in log loss from `before` to `after`, with a 95% interval over whole series."""
    draws = [log_loss(y[i], before[i]) - log_loss(y[i], after[i]) for i in bootstrap_indices(groups, 1000, seed=0)]
    return log_loss(y, before) - log_loss(y, after), float(np.quantile(draws, 0.025)), float(np.quantile(draws, 0.975))


def _gain_text(g: tuple[float, float, float]) -> str:
    return f"{g[0]:+.4f} [{g[1]:+.4f}, {g[2]:+.4f}]"


def lobby_rows(all_rows: list[dict], games: list[DlnsGame]) -> list[dict]:
    """Game-state rows of the DLNS games in the history, oldest game first."""
    order = {g.match_id: i for i, g in enumerate(games)}
    rows = [r for r in all_rows if r["match_id"] in order]
    return sorted(rows, key=lambda r: (order[r["match_id"]], r["t_s"]))


def report(history: Path, model_path: Path, lobbies: Path) -> str:
    games = read_history(history)
    model = load(model_path)
    lines = [
        "# Pre-game odds",
        "",
        f"DLNS history: {len(games)} games from dlns-stats.co.uk, "
        f"{datetime.fromtimestamp(games[0].start_time, UTC):%Y-%m-%d} to {datetime.fromtimestamp(games[-1].start_time, UTC):%Y-%m-%d}.",
        "",
    ]

    # 1. Ratings.
    grid = choose_ratings(games)
    best_ll, best_k, best_half_life = grid[0]
    n_select = sum(_unix(SELECT_FROM) <= g.start_time < _unix(CUTOFF) for g in games)
    lines += [
        "## Ratings",
        "",
        f"Chosen on {n_select} games from {SELECT_FROM} to {CUTOFF} (walk-forward, earlier games warm up): "
        f"K {best_k}, half-life {best_half_life:g} days, log loss {best_ll:.4f}. In use: K {RATING_K}, half-life {HALF_LIFE_DAYS:g} days.",
        "",
        "| K | half-life (days) | log loss |",
        "|---|---|---|",
    ]
    lines += [f"| {k} | {h:g} | {ll:.4f} |" for ll, k, h in grid[:8]]

    # 2. Pre-game, games after the cutoff.
    edges = np.array(walk_forward(games, RATING_K, HALF_LIFE_DAYS))
    after = [i for i, g in enumerate(games) if g.start_time >= _unix(CUTOFF)]
    y = outcomes(games)[after]
    series = [games[i].series for i in after]
    p_even = np.full(len(after), 0.5)
    p_heroes = np.array([start_probability(model, games[i].heroes0, games[i].heroes1) for i in after])
    p_ratings = np.array([sigmoid(edges[i]) for i in after])
    p_both = np.array([combine(p_heroes[j], edges[i], 0) for j, i in enumerate(after)])
    lines += [
        "",
        f"## Pre-game, {len(after)} games from {CUTOFF} ({len(set(series))} series)",
        "",
        "| prior | log loss | Brier | favourite wins | gain vs 50/50 |",
        "|---|---|---|---|---|",
    ]
    for name, p in (
        ("50/50", p_even),
        ("model at 0:00 (heroes)", p_heroes),
        ("ratings only", p_ratings),
        ("model at 0:00 + ratings", p_both),
    ):
        lines.append(
            f"| {name} | {log_loss(y, p):.4f} | {brier(y, p):.4f} | {favourite_wins(y, p):.3f} | {_gain_text(gain(y, p_even, p, series))} |"
        )
    lines += [
        "",
        f"Model + ratings vs model at 0:00 (what the overlay shows today): {_gain_text(gain(y, p_heroes, p_both, series))}.",
    ]
    # Stand-ins and new players: a player with no earlier game rates 0, which shrinks the side's edge.
    unrated = unrated_players(games)
    some = [j for j, i in enumerate(after) if max(unrated[i]) >= 2]
    lines += [
        "",
        f"Games with 2 or more players new to DLNS on one side: {len(some)} of {len(after)}. "
        f"Log loss there: model at 0:00 {log_loss(y[some], p_heroes[some]):.4f}, with ratings {log_loss(y[some], p_both[some]):.4f}."
        if some
        else "",
        "",
    ]
    bins = np.digitize(p_both, [0.35, 0.5, 0.65])
    lines += ["", "| model + ratings | games | mean p | Team0 won |", "|---|---|---|---|"]
    for b, label in enumerate(("under 35%", "35-50%", "50-65%", "65% and over")):
        mask = bins == b
        if mask.any():
            lines.append(f"| {label} | {mask.sum()} | {p_both[mask].mean():.3f} | {y[mask].mean():.3f} |")

    # Experiment: DLNS hero win rates on top of model at 0:00 + ratings, chosen before the cutoff.
    before_cut = [i for i, g in enumerate(games) if _unix(SELECT_FROM) <= g.start_time < _unix(CUTOFF)]
    y_before = outcomes(games)[before_cut]
    base_before = np.array(
        [combine(start_probability(model, games[i].heroes0, games[i].heroes1), edges[i], 0) for i in before_cut]
    )
    trials = []
    for shrink in SHRINK_GRID:
        for window in WINDOW_GRID:
            adjust = hero_adjustments(games, shrink, window)
            for weight in HERO_WEIGHT_GRID:
                p = np.array([add_prior(base_before[j], weight * adjust[i]) for j, i in enumerate(before_cut)])
                trials.append((log_loss(y_before, p), shrink, window, weight, adjust))
    _, shrink, window, weight, adjust = min(trials, key=lambda t: t[0])
    p_hero_rates = np.array([add_prior(p_both[j], weight * adjust[i]) for j, i in enumerate(after)])
    hero_gain = gain(y, p_both, p_hero_rates, series)
    lines += [
        "",
        "## Experiment: DLNS hero win rates",
        "",
        f"Each hero's DLNS win rate from earlier games in the last {window:g} days, shrunk by {shrink} pseudo games, "
        f"weight {weight} (chosen before {CUTOFF}). On top of model at 0:00 + ratings, after {CUTOFF}: "
        f"{_gain_text(hero_gain)}. {'Kept' if hero_gain[1] > 0 else 'Not kept: the interval is not fully above 0'}.",
    ]

    # 3. Fade, on DLNS games with game-state rows.
    all_rows = read_rows(lobbies)
    lobby_match_ids = {r["match_id"] for r in all_rows}
    rows = lobby_rows(all_rows, games)
    edge_of = {g.match_id: edges[i] for i, g in enumerate(games)}
    series_of = {g.match_id: g.series for g in games}
    match_ids = sorted(
        {r["match_id"] for r in rows}, key=lambda m: next(i for i, g in enumerate(games) if g.match_id == m)
    )
    older = set(match_ids[: len(match_ids) // 2])
    y_rows = np.array([float(r["team0_won"]) for r in rows])
    p_model = np.array(model.predict_rows(rows))
    groups = [series_of[r["match_id"]] for r in rows]

    def with_fade(fade_s: float) -> np.ndarray:
        return np.array([combine(p, edge_of[r["match_id"]], r["t_s"], fade_s) for p, r in zip(p_model, rows)])

    pick = [i for i, r in enumerate(rows) if r["match_id"] in older]
    score = [i for i, r in enumerate(rows) if r["match_id"] not in older]
    by_fade = sorted((log_loss(y_rows[pick], with_fade(f)[pick]), f) for f in FADE_GRID)
    dlns = dlns_ids(Path("docs/dlns-match-ids.csv"))
    in_lobbies = {m for m in lobby_match_ids if m in dlns}
    lines += [
        "",
        f"## Fade, {len(match_ids)} DLNS games with game-state rows ({len(rows)} rows)",
        "",
        f"{len(in_lobbies) - len(match_ids)} more DLNS games in the dump have no dlns-stats roster and are left out. "
        "The fade is a judgment call: the halves disagree, so the value in use is the best on all of these games "
        "and has no held-out check.",
        "",
        f"Best fade on the older {len(older)} games: {by_fade[0][1]} s; on the newer {len(match_ids) - len(older)}: "
        f"{min((log_loss(y_rows[score], with_fade(f)[score]), f) for f in FADE_GRID)[1]} s; on all of them: "
        f"{min((log_loss(y_rows, with_fade(f)), f) for f in FADE_GRID)[1]} s. In use: {FADE_S} s.",
        "",
        "| fade (s) | log loss, older half | log loss, newer half | log loss, all |",
        "|---|---|---|---|",
    ]
    for f in FADE_GRID:
        p = with_fade(f)
        lines.append(
            f"| {f} | {log_loss(y_rows[pick], p[pick]):.4f} | {log_loss(y_rows[score], p[score]):.4f} | {log_loss(y_rows, p):.4f} |"
        )
    p_live = with_fade(FADE_S)
    lines += [
        "",
        f"All {len(match_ids)} games, model + prior (fade {FADE_S} s) vs model: {_gain_text(gain(y_rows, p_model, p_live, groups))}.",
        "",
        "| phase | rows | model | model + prior |",
        "|---|---|---|---|",
    ]
    for bucket in TIME_BUCKETS:
        mask = np.array([time_bucket(r["t_s"]) == bucket for r in rows])
        if mask.any():
            lines.append(
                f"| {bucket} | {mask.sum()} | {log_loss(y_rows[mask], p_model[mask]):.4f} | {log_loss(y_rows[mask], p_live[mask]):.4f} |"
            )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--history", type=Path, default=DEFAULT_HISTORY)
    parser.add_argument("--model", type=Path, default=Path("models/model.json"))
    parser.add_argument("--lobbies", type=Path, default=Path("data/private_lobby.parquet"))
    parser.add_argument("--out", type=Path, default=Path("docs/pregame-report.md"))
    args = parser.parse_args()
    text = report(args.history, args.model, args.lobbies)
    args.out.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
