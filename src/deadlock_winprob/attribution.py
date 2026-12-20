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

from typing import Any

import numpy as np

from deadlock_winprob.model import Model, hero_signs, model_inputs, time_basis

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


def input_weights(model: Model, t_s: int) -> dict[str, float]:
    """W_f(t): the logit per unit of each input at game time t."""
    if model.kind not in ("logistic", "game_state_logistic"):
        raise ValueError(f"an exact split needs the logistic model, not {model.kind}")
    names = [*model.fitted["inputs"], *(f"hero_{hero_id}" for hero_id in model.fitted["heroes"])]
    basis = time_basis(np.array([t_s]))[0]
    w = np.array(model.fitted["weights"]).reshape(len(names), len(basis))
    s = np.array(model.fitted["scale"]).reshape(len(names), len(basis))
    return {name: float((w[i] * basis / s[i]).sum()) for i, name in enumerate(names)}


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
