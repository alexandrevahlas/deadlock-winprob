"""Exact split of a change in the model's logit into causes.

The logistic's raw logit is z(t, x) = sum_f W_f(t) * x_f, with W_f(t) = sum_k w_fk * b_k(t) / s_fk:
weights w, tent time weights b_k(t) that are non-negative and sum to 1, the input scales s and
inputs x_f that flip sign when the teams are swapped (game state inputs, then one sign per hero).
So from (t0, x0) to (t1, x1):

    z1 - z0 = sum_f W_f(t1) * (x1_f - x0_f)  +  sum_f (W_f(t1) - W_f(t0)) * x0_f

The first sum has one term per input, each with the sign of its input's change; the second is
the time term. Heroes do not change during a match, so their part of the logit only moves with
time and lands in the time term. Calibration (Platt) scales z, so the shares carry over to the
probability.
"""

import math
from typing import Any

import numpy as np

from deadlock_winprob.model import KNOTS_S, LOG_RATIO_LIMIT, Model, calibrated, hero_signs, input_basis, model_inputs

# Model input -> the cause viewers see.
CAUSE_OF_INPUT = {
    "net_worth_diff_k": "Soul lead",
    "log_net_worth_ratio": "Soul lead",
    "kill_diff": "Team fight",
    "heroes_alive_diff": "Team fight",
    "guardians_diff": "Guardian",
    "walkers_diff": "Walker",
    "barrack_bosses_diff": "Base Guardians",
    "shrines_diff": "Shrine",
    "patrons_diff": "Patron",
    "mid_boss_claims_diff": "Mid Boss",
    "mid_boss_kills_diff": "Mid Boss",
    "claim_freshness_diff": "Mid Boss",
    "respawn_wait_diff_100s": "Team fight",
    "time": "Time",
}
CAUSES = tuple(dict.fromkeys(CAUSE_OF_INPUT.values()))
HERO_TIMES_S = (600, 1200, 1800, 2400)


def input_weights(model: Model, t_s: int) -> dict[str, float]:
    """W_f(t): the logit per unit of each input at game time t, with the model's slope at t."""
    if model.kind not in ("logistic", "game_state_logistic"):
        raise ValueError(f"an exact split needs the logistic model, not {model.kind}")
    names = [*model.fitted["inputs"], *(f"hero_{hero_id}" for hero_id in model.fitted["heroes"])]
    w = np.array(model.fitted["weights"]).reshape(len(names), len(KNOTS_S))
    s = np.array(model.fitted["scale"]).reshape(len(names), len(KNOTS_S))
    slope = model.slope_at(t_s)
    return {
        name: slope * float((w[i] * input_basis(name, np.array([t_s]))[0] / s[i]).sum()) for i, name in enumerate(names)
    }


def _even_game_p(model: Model, logits: list[float]) -> list[float]:
    """P(Team0 wins) when nothing but these logits sets the teams apart."""
    return [float(p) for p in calibrated(model.calibrator, 1 / (1 + np.exp(-np.array(logits))))]


def hero_curves(model: Model, names: dict[int, str]) -> list[tuple[str, list[float]]]:
    """Each hero's effect on P(Team0 wins) in points at HERO_TIMES_S, when Team0 has it and Team1
    does not, around an even game. By name."""
    weights = [input_weights(model, t_s) for t_s in HERO_TIMES_S]
    curves = []
    for hero_id in model.fitted["heroes"]:
        p = _even_game_p(model, [w[f"hero_{hero_id}"] for w in weights])
        curves.append((names.get(hero_id, str(hero_id)), [100 * (x - 0.5) for x in p]))
    return sorted(curves)


def draft_odds(model: Model, team0: list[int], team1: list[int]) -> list[float]:
    """P(Team0 wins) at HERO_TIMES_S from the heroes alone, in an even game. Every hero must be in the model."""
    weights = [input_weights(model, t_s) for t_s in HERO_TIMES_S]
    return _even_game_p(
        model, [sum(w[f"hero_{h}"] for h in team0) - sum(w[f"hero_{h}"] for h in team1) for w in weights]
    )


def _inputs(features: dict[str, Any]) -> dict[str, float]:
    """Model inputs with one hero_<id> sign per hero, as input_weights names them."""
    return {**model_inputs(features), **{f"hero_{hero_id}": sign for hero_id, sign in hero_signs(features).items()}}


def split_logit(model: Model, before: dict[str, Any], after: dict[str, Any]) -> dict[str, float]:
    """One term per model input plus "time", adding up to the change in the raw logit."""
    x0, x1 = _inputs(before), _inputs(after)
    w0, w1 = input_weights(model, before["t_s"]), input_weights(model, after["t_s"])
    terms = {name: w1[name] * (x1.get(name, 0.0) - x0.get(name, 0.0)) for name in w1}
    terms["time"] = sum((w1[name] - w0[name]) * x0.get(name, 0.0) for name in w1)
    return terms


def causes(model: Model, before: dict[str, Any], after: dict[str, Any]) -> dict[str, float]:
    """The logit change grouped by cause, every cause present."""
    grouped = dict.fromkeys(CAUSES, 0.0)
    for name, term in split_logit(model, before, after).items():
        # A hero's term is 0 unless the line-up changed (a reconnect with player details).
        grouped[CAUSE_OF_INPUT.get(name, "Time")] += term
    return grouped


def cause_points(model: Model, before: dict[str, Any], after: dict[str, Any]) -> dict[str, float]:
    """Each cause's share of the change in P(Team0 wins), in percentage points. The shares add up
    to the change and keep the sign of their logit term."""
    grouped = causes(model, before, after)
    total = sum(grouped.values())
    change = 100 * (model.predict(after) - model.predict(before))
    if total == 0:
        return dict.fromkeys(grouped, 0.0)
    return {cause: change * term / total for cause, term in grouped.items()}


# Crediting a fight's souls and heroes to the events that caused them.
#
# On the recordings, a kill's or a building's souls land in the same second as the event (median
# Guardian 1449, Walker 3793, Shrine 2011, Base Guardian lane 1015, Mid Boss claim 2025, kill 1003;
# a quiet second 21). So each second's soul gain of a team goes to that team's events of that second,
# split evenly, and a second with none is farm (Soul lead). A team's souls also fall, almost only in
# a second where its own hero dies: that loss goes to Team fight. The soul terms are then split
# exactly: net_worth_diff_k is linear, and log_net_worth_ratio changes by dlog n0 - dlog n1, each
# team's part split by its gain shares. Heroes alive and respawn wait split into deaths (Team fight) and
# respawns (Respawns). A rift's souls go to Rift: from the second it is secured, the team's gains go to Rift
# up to its rift souls, within RIFT_SOULS_S seconds (157778559: Sapphire's 2,814 landed as +1,878
# then +1,059). Anything that cannot be split (a ratio the model clips, an unknown team worth) stays in
# Soul lead, so the causes still add up to the logit change.

RESPAWNS = "Respawns"
RIFT = "Rift"
RIFT_SOULS_S = 3
FIGHT_CAUSES = (*CAUSES, RESPAWNS, RIFT)
BUILDING_CAUSE = {
    "guardians": "Guardian",
    "walkers": "Walker",
    "barrack_bosses": "Base Guardians",
    "shrines": "Shrine",
    "patrons": "Patron",
}


def team_worth(row: dict[str, Any]) -> tuple[float, float] | None:
    """Each team's net worth: the runner's totals when the row has them, else from the difference
    and the ratio; None when they cannot be told apart."""
    if row.get("totals"):
        souls = row["totals"]["souls"]
        return (float(souls[0]), float(souls[1]))
    features = row["features"]
    diff, ratio = features["net_worth_diff"], features["net_worth_ratio"]
    if ratio is None or ratio <= 0 or ratio == 1:
        return None
    team1 = diff / (ratio - 1)
    return (team1 * ratio, team1)


def second_events(previous: dict[str, Any], current: dict[str, Any], team: int, gain: float) -> list[str]:
    """Causes of a team's soul change in one second."""
    if gain < 0 and current[f"heroes_alive_{team}"] < previous[f"heroes_alive_{team}"]:
        return ["Team fight"]  # souls lost with its own hero
    out = [
        cause
        for feature, cause in BUILDING_CAUSE.items()
        if current[f"{feature}_{team}"] > previous[f"{feature}_{team}"]
    ]
    if any(current[f"mid_boss_{kind}_{team}"] > previous[f"mid_boss_{kind}_{team}"] for kind in ("kills", "claims")):
        out.append("Mid Boss")
    if current[f"heroes_alive_{1 - team}"] < previous[f"heroes_alive_{1 - team}"]:
        out.append("Team fight")
    return out


def fight_causes(model: Model, rows: list[dict[str, Any]]) -> dict[str, float]:
    """The logit change from the first to the last runner row, by cause, with the souls and heroes
    of each second credited to that second's events. Adds up to the change like causes()."""
    before, after = rows[0]["features"], rows[-1]["features"]
    terms = split_logit(model, before, after)
    weights = input_weights(model, after["t_s"])
    grouped = dict.fromkeys(FIGHT_CAUSES, 0.0)
    for name, term in terms.items():
        grouped[CAUSE_OF_INPUT.get(name, "Time")] += term
    soul_parts = dict.fromkeys(FIGHT_CAUSES, 0.0)
    gains: list[dict[str, float]] = [{}, {}]
    rift_left = [0.0, 0.0]  # rift souls not yet seen in a team's net worth
    rift_until = -1
    for previous, current in zip(rows, rows[1:]):
        for rift in current.get("rifts") or []:
            if (
                rift["secured_s"] is not None
                and rift["secured_s"] == current["t_s"]
                and previous["t_s"] < current["t_s"]
            ):
                rift_left = [rift_left[team] + rift["souls"][team] for team in (0, 1)]
                rift_until = current["t_s"] + RIFT_SOULS_S - 1
        if current["t_s"] > rift_until:
            rift_left = [0.0, 0.0]
        p, c = previous["features"], current["features"]
        for team, sign in ((0, 1), (1, -1)):
            # Heroes alive: a death of this team's hero, or its respawn.
            change = c[f"heroes_alive_{team}"] - p[f"heroes_alive_{team}"]
            if change:
                part = weights.get("heroes_alive_diff", 0.0) * sign * change
                grouped["Team fight"] -= part
                grouped["Team fight" if change < 0 else RESPAWNS] += part
            # Respawn wait: up with a death of this team's hero (Team fight), down as it waits (Respawns).
            wait_change = c.get(f"respawn_wait_s_{team}", 0) - p.get(f"respawn_wait_s_{team}", 0)
            if wait_change < 0:
                part = weights.get("respawn_wait_diff_100s", 0.0) * -sign * wait_change / 100
                grouped["Team fight"] -= part
                grouped[RESPAWNS] += part
        worth_before, worth_after = team_worth(previous), team_worth(current)
        if worth_before is None or worth_after is None:
            continue
        for team in (0, 1):
            gain = worth_after[team] - worth_before[team]
            rift_gain = min(max(gain, 0.0), rift_left[team])
            if rift_gain > 0:
                rift_left[team] -= rift_gain
                gains[team][RIFT] = gains[team].get(RIFT, 0.0) + rift_gain
                gain -= rift_gain
                if gain == 0:
                    continue
            events = second_events(p, c, team, gain) or ["Soul lead"]
            for cause in events:
                gains[team][cause] = gains[team].get(cause, 0.0) + gain / len(events)
    start, end = team_worth(rows[0]), team_worth(rows[-1])
    # The log ratio part splits only when the model saw the whole change: not at its clip.
    log_ratios = (model_inputs(before)["log_net_worth_ratio"], model_inputs(after)["log_net_worth_ratio"])
    unclipped = all(abs(x) < LOG_RATIO_LIMIT for x in log_ratios)
    if start is not None and end is not None:
        for team, sign in ((0, 1), (1, -1)):
            total = end[team] - start[team]
            splits = unclipped and start[team] > 0 and end[team] > 0
            log_change = math.log(end[team] / start[team]) if splits else 0.0
            for cause, gain in gains[team].items():
                if cause == "Soul lead":
                    continue
                part = weights["net_worth_diff_k"] * sign * gain / 1000
                if total != 0:  # the shares add up to 1 whatever their signs
                    part += weights["log_net_worth_ratio"] * sign * log_change * gain / total
                soul_parts[cause] += part
    for cause, part in soul_parts.items():
        grouped[cause] += part
        grouped["Soul lead"] -= part
    return grouped


def fight_points(model: Model, rows: list[dict[str, Any]]) -> dict[str, float]:
    """fight_causes in percentage points of P(Team0 wins); they add up to the change."""
    grouped = fight_causes(model, rows)
    total = sum(grouped.values())
    change = 100 * (model.predict(rows[-1]["features"]) - model.predict(rows[0]["features"]))
    if total == 0:
        return dict.fromkeys(grouped, 0.0)
    return {cause: change * term / total for cause, term in grouped.items()}
