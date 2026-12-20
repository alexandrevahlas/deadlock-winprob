"""Train every model, pick and calibrate one, and write docs/model-report.md with its plots.

Usage: uv run python -m deadlock_winprob.train_model
"""

import argparse
import csv
import json
import statistics
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from deadlock_winprob.features import HERO_SLOTS, NO_HERO, PER_TEAM_COUNTS  # noqa: E402
from deadlock_winprob.training_data import STATS_DELAY_S  # noqa: E402
from deadlock_winprob.metrics import (  # noqa: E402
    TIME_BUCKETS,
    auc,
    bootstrap_indices,
    brier,
    expected_calibration_error,
    favourite_wins,
    log_loss,
    time_bucket,
)
from deadlock_winprob.attribution import input_weights  # noqa: E402
from deadlock_winprob.model import (  # noqa: E402
    DIFF_INPUTS,
    GAME_STATE_INPUTS,
    KINDS,
    VALIDATION_FRACTION,
    Model,
    TrainingRow,
    calibrated,
    fit_and_select,
    read_rows,
    save,
    seen_heroes,
    split_by_match,
    train,
    train_logistic,
    validation_gain,
)

METRICS: dict[str, Callable[[np.ndarray, np.ndarray], float]] = {
    "log loss": log_loss,
    "Brier": brier,
    "AUC": auc,
    "ECE": expected_calibration_error,
    "favourite wins": favourite_wins,
}
BOOTSTRAP_RESAMPLES = 1000
WORTH_TIMES_S = (540, 1200, 1800)  # stats snapshots stamped closest to 10, 20 and 30 minutes
MAX_PER_TEAM = {"guardians": 3, "walkers": 3, "barrack_bosses": 3, "shrines": 2}  # lanes 1, 3, 4; two shrines
RARE_SHARE = 0.01  # an event seen in fewer games than this at a time is "not seen"
ECE_LIMIT_OVERALL = 0.03
ECE_LIMIT_BUCKET = 0.05
HERO_TIMES_S = (600, 1200, 1800, 2400)

Interval = tuple[float, float, float]


def scores(rows: list[TrainingRow], predictions: dict[str, np.ndarray], n: int = BOOTSTRAP_RESAMPLES) -> dict[str, dict[str, Interval]]:
    """Every metric for every model, with 95% intervals from the same match-level resamples."""
    y = np.array([r["team0_won"] for r in rows], dtype=float)
    resamples = bootstrap_indices([r["match_id"] for r in rows], n, seed=0)
    table: dict[str, dict[str, Interval]] = {}
    for kind, p in predictions.items():
        table[kind] = {}
        for name, metric in METRICS.items():
            values = np.array([metric(y[i], p[i]) for i in resamples])
            values = values[~np.isnan(values)]
            table[kind][name] = (metric(y, p), float(np.quantile(values, 0.025)), float(np.quantile(values, 0.975)))
    return table


def scores_by_bucket(
    rows: list[TrainingRow], predictions: dict[str, np.ndarray], n: int = BOOTSTRAP_RESAMPLES
) -> dict[str, dict[str, dict[str, Interval]]]:
    buckets = np.array([time_bucket(r["t_s"]) for r in rows])
    out = {"all": scores(rows, predictions, n)}
    for bucket in TIME_BUCKETS:
        keep = np.flatnonzero(buckets == bucket)
        out[bucket] = scores([rows[i] for i in keep], {k: p[keep] for k, p in predictions.items()}, n)
    return out


def train_and_evaluate(
    train_rows: list[TrainingRow], test_rows: list[TrainingRow], n: int = BOOTSTRAP_RESAMPLES
) -> tuple[Model, dict[str, Any]]:
    """Fit and pick on train only, then score every model once on test."""
    picked, info = fit_and_select(train_rows)
    models: dict[str, Model] = {**info["models"], "picked": picked}
    predictions = {kind: np.array(model.predict_rows(test_rows)) for kind, model in models.items()}
    report = {
        "validation": {key: value for key, value in info.items() if key != "models"},
        "models": models,
        "test": scores_by_bucket(test_rows, predictions, n),
        "test_predictions": predictions,
    }
    return picked, report


def side_bias(rows: list[TrainingRow]) -> Interval:
    """Team0 win rate over matches, with a match-level 95% interval."""
    outcomes = np.array(list({r["match_id"]: r["team0_won"] for r in rows}.values()), dtype=float)
    rng = np.random.default_rng(0)
    means = [outcomes[rng.integers(0, len(outcomes), len(outcomes))].mean() for _ in range(BOOTSTRAP_RESAMPLES)]
    return float(outcomes.mean()), float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))


def typical_net_worth(rows: list[TrainingRow]) -> float:
    """Median team net worth, recovered from the diff and the ratio where they pin it down."""
    values = []
    for r in rows:
        ratio, diff = r["net_worth_ratio"], r["net_worth_diff"]
        if ratio is not None and abs(ratio - 1) > 0.02:
            team1 = diff / (ratio - 1)
            values += [team1, team1 * ratio]
    return statistics.median(values)


def rows_of_snapshot(rows: list[TrainingRow], stamp_s: int) -> list[TrainingRow]:
    """The rows built from the stats snapshot stamped stamp_s, which sit up to STATS_DELAY_S later."""
    return [r for r in rows if stamp_s <= r["t_s"] <= stamp_s + STATS_DELAY_S]


def worth_table(model: Model, rows: list[TrainingRow]) -> list[dict[str, Any]]:
    """Change in P(Team0 wins) from one event for Team0, starting from a typical even state."""
    table = []
    for t_s in WORTH_TIMES_S:
        at_t = rows_of_snapshot(rows, t_s)
        games = len(at_t)
        typical = {
            name: round(statistics.median([r[f"{name}_0"] for r in at_t] + [r[f"{name}_1"] for r in at_t]))
            for name in PER_TEAM_COUNTS
        }
        team_net_worth = typical_net_worth(at_t)
        even: dict[str, Any] = {
            "t_s": at_t[0]["t_s"] if at_t else t_s,
            "net_worth_diff": 0,
            "net_worth_ratio": 1.0,
            "kill_diff": 0,
            "since_mid_boss_claim_s_0": None,
            "since_mid_boss_claim_s_1": None,
            "respawn_wait_s_0": 0,
            "respawn_wait_s_1": 0,
            # No line-up: the state is even and hero-neutral.
            **{f"{slot}_{team}": NO_HERO for slot in HERO_SLOTS for team in (0, 1)},
        }
        for name, value in typical.items():
            even[f"{name}_0"] = even[f"{name}_1"] = value

        def seen(name: str) -> int:
            need = typical[name] + 1
            return sum(max(r[f"{name}_0"], r[f"{name}_1"]) >= need for r in at_t)

        # A team with more claims than kills stole at least one Mid Boss.
        steals = sum(r["mid_boss_claims_0"] != r["mid_boss_kills_0"] for r in at_t)
        events = {
            "Mid Boss": (
                {
                    "mid_boss_kills_0": typical["mid_boss_kills"] + 1,
                    "mid_boss_claims_0": typical["mid_boss_claims"] + 1,
                    "since_mid_boss_claim_s_0": 0,
                },
                seen("mid_boss_claims"),
            ),
            "Mid Boss steal vs enemy claim": (
                {
                    "mid_boss_kills_1": typical["mid_boss_kills"] + 1,
                    "mid_boss_claims_0": typical["mid_boss_claims"] + 1,
                    "since_mid_boss_claim_s_0": 0,
                },
                steals,
            ),
            "Guardian": ({"guardians_0": typical["guardians"] + 1}, seen("guardians")),
            "Walker": ({"walkers_0": typical["walkers"] + 1}, seen("walkers")),
            "Shrine": ({"shrines_0": typical["shrines"] + 1}, seen("shrines")),
            "5k soul lead": (
                {
                    "net_worth_diff": 5000,
                    "net_worth_ratio": (team_net_worth + 2500) / (team_net_worth - 2500),
                },
                sum(abs(r["net_worth_diff"]) >= 5000 for r in at_t),
            ),
        }
        # A steal is weighed against what it prevents: Team1 claiming the Mid Boss it killed.
        enemy_claim = {
            "mid_boss_kills_1": typical["mid_boss_kills"] + 1,
            "mid_boss_claims_1": typical["mid_boss_claims"] + 1,
            "since_mid_boss_claim_s_1": 0,
        }
        baselines = {"Mid Boss steal vs enemy claim": {**even, **enemy_claim}}
        for event, (change, backing) in events.items():
            after = {**even, **change}
            all_taken = any(after.get(f"{name}_0", 0) > limit for name, limit in MAX_PER_TEAM.items())
            delta = model.predict(after) - model.predict(baselines.get(event, even))
            table.append(
                {
                    "t_s": t_s,
                    "event": event,
                    "all_taken": all_taken,
                    "delta": delta if backing >= RARE_SHARE * games and not all_taken else None,
                    "games": backing,
                    "of_games": games,
                    "start": typical,
                    "team_net_worth": team_net_worth,
                }
            )
    return table


def by_update(train_rows: list[TrainingRow], test_rows: list[TrainingRow], picked: Model) -> list[dict[str, Any]]:
    """Scores per game update. A train update is scored by a logistic fitted on every other update,
    so a change in how game state maps to winning shows as a worse score there. Test is scored by
    the picked model."""

    def score(name: str, rows: list[TrainingRow], p: np.ndarray, game_state: np.ndarray | None = None) -> dict[str, Any]:
        y = np.array([r["team0_won"] for r in rows])
        return {
            "update": name,
            "matches": len({r["match_id"] for r in rows}),
            "log loss": log_loss(y, p),
            "game state log loss": None if game_state is None else log_loss(y, game_state),
            "ECE": expected_calibration_error(y, p),
            "mean p": float(p.mean()),
            "win rate": float(y.mean()),
        }

    table = []
    for update in sorted({r["game_update"] for r in train_rows}, key=str):
        held_out = [r for r in train_rows if r["game_update"] == update]
        others = [r for r in train_rows if r["game_update"] != update]
        model, game_state = train(others, "logistic"), train(others, "game_state_logistic")
        p, p_game_state = np.array(model.predict_rows(held_out)), np.array(game_state.predict_rows(held_out))
        table.append(score(f"{update} (train, left out)", held_out, p, p_game_state))
    for update in sorted({r["game_update"] for r in test_rows}, key=str):
        rows = [r for r in test_rows if r["game_update"] == update]
        table.append(score(f"{update} (test, picked)", rows, np.array(picked.predict_rows(rows))))
    return table


def group_gains(train_rows: list[TrainingRow]) -> dict[str, Interval]:
    """Validation log loss gain of each new input group over the game state logistic, fitted on the
    same fit rows."""
    fit_rows, valid_rows = split_by_match(train_rows, VALIDATION_FRACTION)
    heroes = seen_heroes(fit_rows)
    y = np.array([r["team0_won"] for r in valid_rows], dtype=float)
    match_ids = [r["match_id"] for r in valid_rows]
    base = train_logistic(fit_rows, GAME_STATE_INPUTS).raw_rows(valid_rows)
    groups = {
        "respawn wait": train_logistic(fit_rows, DIFF_INPUTS),
        "heroes": train_logistic(fit_rows, GAME_STATE_INPUTS, heroes),
        "heroes and respawn wait": train_logistic(fit_rows, DIFF_INPUTS, heroes),
    }
    return {name: validation_gain(y, base, model.raw_rows(valid_rows), match_ids) for name, model in groups.items()}


def hero_curves(model: Model, names: dict[int, str]) -> list[tuple[str, list[float]]]:
    """Each hero's effect on P(Team0 wins) in points at HERO_TIMES_S, when Team0 has it and Team1
    does not, around an even game. By name."""
    weights = [input_weights(model, t_s) for t_s in HERO_TIMES_S]
    curves = []
    for hero_id in model.fitted["heroes"]:
        raw = np.array([1 / (1 + np.exp(-w[f"hero_{hero_id}"])) for w in weights])
        points = [float(p) for p in 100 * (calibrated(model.calibrator, raw) - 0.5)]
        curves.append((names.get(hero_id, str(hero_id)), points))
    return sorted(curves)


def reliability_plot(rows: list[TrainingRow], p: np.ndarray, title: str, path: Path) -> None:
    """Mean outcome against mean prediction in 10 bins, overall and per time bucket."""
    y = np.array([r["team0_won"] for r in rows], dtype=float)
    buckets = np.array([time_bucket(r["t_s"]) for r in rows])
    panels = [("all times", np.ones(len(rows), dtype=bool))] + [(b, buckets == b) for b in TIME_BUCKETS]
    fig, axes = plt.subplots(1, len(panels), figsize=(4 * len(panels), 4), sharey=True)
    for ax, (name, keep) in zip(axes, panels):
        index = np.minimum((p[keep] * 10).astype(int), 9)
        mean_p = [p[keep][index == b].mean() for b in range(10) if (index == b).any()]
        mean_y = [y[keep][index == b].mean() for b in range(10) if (index == b).any()]
        ax.plot([0, 1], [0, 1], linestyle="--")
        ax.plot(mean_p, mean_y, marker="o")
        ax.set_title(f"{name} ({keep.sum()} rows)")
        ax.set_xlabel("predicted P(Team0 wins)")
    axes[0].set_ylabel("observed Team0 win rate")
    fig.suptitle(title)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=100)
    plt.close(fig)


def fmt(interval: Interval) -> str:
    point, low, high = interval
    return f"{point:.4f} [{low:.4f}, {high:.4f}]"


def score_table(table: dict[str, dict[str, Interval]]) -> list[str]:
    lines = ["| model | " + " | ".join(METRICS) + " |", "|---" * (len(METRICS) + 1) + "|"]
    lines += [f"| {kind} | " + " | ".join(fmt(t[name]) for name in METRICS) + " |" for kind, t in table.items()]
    return lines


def dlns_ids(path: Path) -> set[int]:
    with path.open() as f:
        return {int(row["match_id"]) for row in csv.DictReader(f)}


def checks(report: dict[str, Any], worth: list[dict[str, Any]]) -> list[str]:
    """The brief's stop-and-ask conditions, each as a line saying OK or STOP."""
    lines = []
    gain, low, high = report["validation"]["lightgbm_gain"]
    clear = report["validation"]["picked"] == "lightgbm"
    lines.append(f"- {'OK' if clear else 'STOP'}: LightGBM gain over the logistic on validation log loss {gain:.4f} [{low:.4f}, {high:.4f}].")
    overall = report["test"]["all"]["picked"]["ECE"][0]
    lines.append(f"- {'OK' if overall <= ECE_LIMIT_OVERALL else 'STOP'}: test ECE {overall:.4f} (limit {ECE_LIMIT_OVERALL}).")
    for bucket in TIME_BUCKETS:
        ece = report["test"][bucket]["picked"]["ECE"][0]
        lines.append(f"- {'OK' if ece <= ECE_LIMIT_BUCKET else 'STOP'}: test ECE {bucket} {ece:.4f} (limit {ECE_LIMIT_BUCKET}).")
    method = report["validation"]["calibration"]
    if method:
        raw = report["test"]["all"][report["validation"]["picked"]]["ECE"][0]
        verdict = "OK" if overall <= raw else "STOP"
        lines.append(f"- {verdict}: {method} calibration on test ECE {overall:.4f}, uncalibrated {raw:.4f}.")
    wrong = [w for w in worth if w["delta"] is not None and w["delta"] < 0]
    lines.append(f"- {'OK' if not wrong else 'STOP'}: every event in the worth table raises Team0's probability.")
    return lines


def write_report(
    path: Path,
    report: dict[str, Any],
    bias: Interval,
    worth: list[dict[str, Any]],
    lobby: dict[str, dict[str, dict[str, Interval]]],
    dlns: dict[str, dict[str, dict[str, Interval]]],
    sizes: dict[str, tuple[int, int]],
    updates: list[dict[str, Any]] | None = None,
    groups: dict[str, Interval] | None = None,
    heroes: list[tuple[str, list[float]]] | None = None,
) -> None:
    v = report["validation"]
    gain, low, high = v["lightgbm_gain"]
    lines = [
        "# Model report",
        "",
        f"Built {datetime.now().date().isoformat()} by `uv run python -m deadlock_winprob.train_model`.",
        "",
        "## Data",
        "",
        "| set | matches | rows |",
        "|---|---|---|",
        *(f"| {name} | {m} | {r} |" for name, (m, r) in sizes.items()),
        "",
        f"Train is split by match: the newest 20% ({v['validation_matches']} matches) is validation, the rest "
        f"({v['fit_matches']} matches) is for fitting. Test is used once, for this report.",
        "",
        f"Side bias: Team0 wins {fmt(bias)} of train matches. Every model is made symmetric anyway: "
        "P(Team0) + P(Team1) = 1 and no side advantage is assumed.",
        "",
        "## Model choice (validation)",
        "",
        "| model | validation log loss |",
        "|---|---|",
        *(f"| {kind} | {loss:.4f} |" for kind, loss in v["validation_log_loss"].items()),
        "",
        f"Heroes and respawn wait, gain over the game state logistic: {fmt(v['hero_gain'])} (95% match bootstrap). "
        "They are kept only if the whole interval is above 0.",
        "",
        f"LightGBM gain over the kept logistic: {gain:.4f} [{low:.4f}, {high:.4f}] (95% match bootstrap). "
        f"It is kept only if the gain is at least 0.005 and the whole interval is above 0. Picked: **{v['picked']}**.",
        "",
        f"Calibration: **{v['calibration'] or 'none'}**. Validation is split in two halves by match; each "
        "calibrator is fitted on one half and scored on the other, both ways, and is used only if its held-out "
        "log loss beats no calibration: "
        + ", ".join(f"{name} {loss:.4f}" for name, loss in v["calibration_log_loss"].items())
        + ".",
        "",
        "This rule replaced an earlier one (Platt when validation ECE is above 0.01) after the first run of this "
        "report showed Platt making test calibration worse. The test set below was therefore seen once before "
        "the rule was final and is no longer untouched. `uv run python -m deadlock_winprob.fresh_test` scores the "
        "saved models on newer matches, without refitting.",
        "",
        "## Test",
        "",
        "Every metric with a 95% interval from 1,000 match-level bootstrap resamples. "
        "`picked` is the chosen model after calibration. ECE is biased upward on resamples, so an ECE "
        "interval can sit mostly above its point value.",
        "",
    ]
    lines += [
        "### How often the favourite wins",
        "",
        "Share of test snapshots where the team `picked` gives more than 50% wins the match.",
        "",
        "| game time | favourite wins |",
        "|---|---|",
        *(f"| {b} | {fmt(report['test'][b]['picked']['favourite wins'])} |" for b in ("all", *TIME_BUCKETS)),
        "",
    ]
    for bucket in ("all", *TIME_BUCKETS):
        lines += [f"### {'All times' if bucket == 'all' else bucket}", "", *score_table(report["test"][bucket]), ""]
    lines += [
        "![Reliability on test](model-report/reliability-test.png)",
        "",
    ]
    if updates:
        lines += [
            "## By game update",
            "",
            "Each train update is scored by a logistic fitted on all the other updates, so if an update changed "
            "how game state maps to winning, its score is worse than the others. Times are UTC: big patch days "
            "and the updates Valve announces on Steam. Log loss depends on the game length mix of an update, so "
            "compare ECE and mean p against win rate more than log loss across updates.",
            "",
            "`game state only` is the logistic without heroes and respawn wait, fitted the same way, so the "
            "gap shows whether hero strengths learned on the other updates carry over.",
            "",
            "| update | matches | log loss | game state only | ECE | mean p | win rate |",
            "|---|---|---|---|---|---|---|",
            *(
                f"| {u['update']} | {u['matches']} | {u['log loss']:.4f} "
                f"| {'' if u['game state log loss'] is None else format(u['game state log loss'], '.4f')} "
                f"| {u['ECE']:.4f} | {u['mean p']:.3f} | {u['win rate']:.3f} |"
                for u in updates
            ),
            "",
        ]
    if groups:
        lines += [
            "## Heroes and respawn wait",
            "",
            "Each group added to the game state logistic, fitted on the fit matches and scored on validation. "
            "Gain is the drop in validation log loss, with a 95% match-bootstrap interval.",
            "",
            "- Heroes: for each hero, +1 if Team0 has it and -1 if Team1 has it, with its own weight at each "
            "time knot, so a hero can be strong early and weak late. The weights are penalised more than the "
            "game state ones and have no forced sign.",
            "- Respawn wait: seconds the dead heroes of each team still have to wait, added up, from a table of "
            "the median respawn time by minute of death. Live has no respawn time, so training uses the same "
            "table instead of the real durations.",
            "",
            "| group | validation gain |",
            "|---|---|",
            *(f"| {name} | {fmt(interval)} |" for name, interval in groups.items()),
            "",
        ]
    if heroes:
        lines += [
            "### Hero strength by game time",
            "",
            "Change in Team0's win probability, in points, when Team0 has the hero and Team1 does not, around an "
            "even game, from the picked model's hero weights. It is measured at equal souls, objectives and time, "
            "so it is what the hero adds beyond the game state, not its raw win rate. Fewer than 10% of games "
            "reach 40 minutes, so that column is the least certain.",
            "",
            "| hero | " + " | ".join(f"{t // 60} min" for t in HERO_TIMES_S) + " |",
            "|---" * (len(HERO_TIMES_S) + 1) + "|",
            *(f"| {name} | " + " | ".join(f"{p:+.1f}" for p in points) + " |" for name, points in heroes),
            "",
        ]
    lines += [
        "## DLNS games",
        "",
        f"{sizes['DLNS'][0]} Night Shift matches ({sizes['DLNS'][1]} rows) from docs/dlns-match-ids.csv. "
        "This is a small sample: the intervals are wide and ECE with 10 bins on so few rows is mostly noise, "
        "so read these numbers as a sanity check, not a verdict.",
        "",
        *score_table(dlns["all"]),
        "",
        "![Reliability on DLNS games](model-report/reliability-dlns.png)",
        "",
        "## All private lobby games",
        "",
        f"{sizes['private lobby'][0]} matches. No rank filter applies to private lobbies, so this mixes scrims, "
        "tournaments and casual custom games.",
        "",
        *score_table(lobby["all"]),
        "",
        "## What is it worth",
        "",
        "Change in Team0's win probability, in percentage points, when Team0 gets one more of each, starting "
        "from a typical even state at that time (both teams at the median of every count, equal net worth, "
        "and any mid boss claim more than 10 minutes old). Times are the snapshots closest to 10, 20 and 30 minutes. "
        f"\"not seen\" means fewer than {RARE_SHARE:.0%} of validation games at that time reach that state. "
        "Games is how many validation games at that time do. \"all taken\" means the typical team already "
        "destroyed every building of that kind. A Mid Boss is a kill and a claim by Team0. A steal (Team1 "
        "kills the Mid Boss, Team0 picks up the Rejuvenators) is compared with what it prevents, Team1 "
        "claiming the Mid Boss it killed; its games are those where a team claimed a Mid Boss it did not kill.",
        "",
        "| event | " + " | ".join(f"{t // 60}:{t % 60:02d}" for t in WORTH_TIMES_S) + " |",
        "|---" * (len(WORTH_TIMES_S) + 1) + "|",
    ]
    for event in dict.fromkeys(w["event"] for w in worth):
        cells = []
        for t_s in WORTH_TIMES_S:
            w = next(x for x in worth if x["event"] == event and x["t_s"] == t_s)
            if w["all_taken"]:
                cells.append("all taken")
                continue
            value = "not seen" if w["delta"] is None else f"{100 * w['delta']:+.1f}"
            cells.append(f"{value} ({w['games']} of {w['of_games']} games)")
        lines.append(f"| {event} | " + " | ".join(cells) + " |")
    lines += ["", "Typical even state per team:", ""]
    for t_s in WORTH_TIMES_S:
        w = next(x for x in worth if x["t_s"] == t_s)
        start = ", ".join(f"{k} {v}" for k, v in w["start"].items())
        lines.append(f"- {t_s // 60}:{t_s % 60:02d}: net worth {w['team_net_worth']:.0f}, {start}")
    lines += ["", "## Checks", "", *checks(report, worth), ""]
    path.write_text("\n".join(lines))


def main() -> None:
    parser = argparse.ArgumentParser(description="Train, pick and calibrate the win probability model.")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--models-dir", type=Path, default=Path("models"))
    parser.add_argument("--docs-dir", type=Path, default=Path("docs"))
    parser.add_argument("--heroes", type=Path, default=Path("data/heroes.json"), help="hero id to name")
    args = parser.parse_args()

    train_rows = read_rows(args.data_dir / "train.parquet")
    test_rows = read_rows(args.data_dir / "test.parquet")
    lobby_rows = read_rows(args.data_dir / "private_lobby.parquet")
    dlns = dlns_ids(args.docs_dir / "dlns-match-ids.csv")
    dlns_rows = [r for r in lobby_rows if r["match_id"] in dlns]

    picked, report = train_and_evaluate(train_rows, test_rows)
    models = report["models"]
    for kind in KINDS:
        save(models[kind], args.models_dir / f"{kind}.json")
    save(picked, args.models_dir / "model.json")

    def predict_all(rows: list[TrainingRow]) -> dict[str, np.ndarray]:
        return {kind: np.array(model.predict_rows(rows)) for kind, model in models.items()}

    lobby_scores = scores_by_bucket(lobby_rows, predict_all(lobby_rows))
    dlns_scores = scores_by_bucket(dlns_rows, predict_all(dlns_rows))
    _, validation_rows = split_by_match(train_rows, VALIDATION_FRACTION)
    worth = worth_table(picked, validation_rows)

    plots = args.docs_dir / "model-report"
    reliability_plot(test_rows, report["test_predictions"]["picked"], "Test (Ascendant+ ranked)", plots / "reliability-test.png")
    reliability_plot(dlns_rows, np.array(picked.predict_rows(dlns_rows)), "DLNS games", plots / "reliability-dlns.png")

    def size(rows: list[TrainingRow]) -> tuple[int, int]:
        return len({r["match_id"] for r in rows}), len(rows)

    sizes = {"train": size(train_rows), "test": size(test_rows), "private lobby": size(lobby_rows), "DLNS": size(dlns_rows)}
    updates = by_update(train_rows, test_rows, picked)
    groups = group_gains(train_rows)
    names = {int(k): v for k, v in json.loads(args.heroes.read_text()).items()} if args.heroes.exists() else {}
    heroes = hero_curves(picked, names) if picked.kind == "logistic" else None
    write_report(
        args.docs_dir / "model-report.md", report, side_bias(train_rows), worth, lobby_scores, dlns_scores, sizes, updates, groups, heroes
    )
    print((args.docs_dir / "model-report.md").read_text())


if __name__ == "__main__":
    main()
