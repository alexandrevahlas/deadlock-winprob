"""Win probability models on top of features(state): training, prediction, save and load.

Every model is symmetric: P(Team0 wins | x) + P(Team0 wins | x with teams swapped) = 1.
Every model is monotone: an own advantage never lowers P(Team0 wins), an enemy one never raises it.
"""

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import duckdb
import numpy as np
from scipy.optimize import minimize, minimize_scalar
from scipy.special import expit, logit
from sklearn.isotonic import IsotonicRegression

from deadlock_winprob.features import HERO_SLOTS, NO_HERO, PER_TEAM_COUNTS
from deadlock_winprob.metrics import bootstrap_indices, log_loss
from deadlock_winprob.training_data import split_matches

if TYPE_CHECKING:
    import lightgbm as lgb  # imported where it is used: the shipped model does not need it

FeatureRow = dict[str, Any]  # features(state) output
TrainingRow = dict[str, Any]  # a row of data/train.parquet: ids, features and team0_won

KINDS = ("constant", "net_worth_logistic", "game_state_logistic", "logistic", "lightgbm")
FORMAT_VERSION = 2  # 2: with hero weights and the respawn wait

CLAIM_CAP_S = 600  # "never claimed" counts as a claim this long ago; older claims are clipped to it
LOG_RATIO_LIMIT = 2.0
KNOTS_S = (180, 600, 1200, 1800, 2400, 3000)  # time curve of the logistic models
# Too few training matches lose a Walker before the snapshot at 9:00, or keep a lane Guardian after 30:00, to
# weigh one there: the curve would run on to 40 points and more. So a Walker keeps its weight of the first of
# these times before it, and a Guardian its own after 30:00. Snapshots hold the game 2 seconds after their
# stamp (training_data.py). Between the two times of WALKERS_LINE_S, 9:00 and 12:00, no snapshot shows how the
# weight of a Walker moves: a straight line, where the curve bends to almost nothing at 10:00.
WALKERS_LINE_S = (542, 722)
GUARDIANS_LAST_S = 1802

# Inputs that flip sign when the teams are swapped. The logistic models use only these.
DIFF_INPUTS = (
    "net_worth_diff_k",
    "log_net_worth_ratio",
    "kill_diff",
    *(f"{name}_diff" for name in PER_TEAM_COUNTS),
    "claim_freshness_diff",
    "respawn_wait_diff_100s",
)
# The game-state logistic, a baseline: no respawn wait and no heroes.
GAME_STATE_INPUTS = tuple(name for name in DIFF_INPUTS if name != "respawn_wait_diff_100s")
# Inputs of the boosted model, with the direction each one may move P(Team0 wins).
LEVEL_INPUTS: dict[str, int] = {
    "t_s": 0,
    "net_worth_diff_k": 1,
    "log_net_worth_ratio": 1,
    "kill_diff": 1,
    **{f"{name}_0": 1 for name in PER_TEAM_COUNTS},
    **{f"{name}_1": -1 for name in PER_TEAM_COUNTS},
    "claim_freshness_0": 1,
    "claim_freshness_1": -1,
    "respawn_wait_100s_0": -1,
    "respawn_wait_100s_1": 1,
}

VALIDATION_FRACTION = 0.2  # newest share of train matches used for model choice and calibration
HERO_L2 = 1e-2  # penalty on the hero weights; validation log loss was flat from 1e-4 to 1e-2
MIN_GAIN = 0.005  # validation log loss LightGBM must win by, with the whole bootstrap interval below 0
CALIBRATION_METHODS = ("platt", "isotonic")


def _missing(value: Any) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value))


def swap_features(features: FeatureRow) -> FeatureRow:
    """The same state seen from Team1's side: _0 and _1 exchanged, diffs negated, ratio inverted."""
    swapped = {}
    for name, value in features.items():
        if name.endswith("_0"):
            swapped[name[:-2] + "_1"] = value
        elif name.endswith("_1"):
            swapped[name[:-2] + "_0"] = value
        elif name in ("net_worth_diff", "kill_diff"):
            swapped[name] = -value
        elif name == "net_worth_ratio":
            if _missing(value):  # Team1 has no net worth: after the swap Team0 has none
                swapped[name] = 0.0 if features["net_worth_diff"] > 0 else None
            else:
                swapped[name] = None if value == 0 else 1 / value
        else:
            swapped[name] = value
    return swapped


def model_inputs(features: FeatureRow) -> dict[str, float]:
    """Numeric model inputs from one feature row. The only place missing values are handled.

    since_mid_boss_claim_s None (never claimed) counts as a claim CLAIM_CAP_S ago; claim freshness
    is CLAIM_CAP_S minus the capped seconds since the claim, so a fresh claim is worth the most.
    A claim time after t (an out-of-order live event) counts as a claim right now.
    net_worth_ratio None (Team1 has no net worth) is the largest ratio if Team0 has some, else even;
    a ratio of 0 (Team0 has none) is the smallest.
    """
    ratio = features["net_worth_ratio"]
    if _missing(ratio):
        log_ratio = LOG_RATIO_LIMIT if features["net_worth_diff"] > 0 else 0.0
    elif ratio <= 0:
        log_ratio = -LOG_RATIO_LIMIT
    else:
        log_ratio = round(math.log(ratio), 9)
    inputs = {
        "t_s": float(features["t_s"]),
        "net_worth_diff_k": features["net_worth_diff"] / 1000,
        "log_net_worth_ratio": max(-LOG_RATIO_LIMIT, min(LOG_RATIO_LIMIT, log_ratio)),
        "kill_diff": float(features["kill_diff"]),
    }
    for name in PER_TEAM_COUNTS:
        inputs[f"{name}_0"] = float(features[f"{name}_0"])
        inputs[f"{name}_1"] = float(features[f"{name}_1"])
        inputs[f"{name}_diff"] = inputs[f"{name}_0"] - inputs[f"{name}_1"]
    for team in ("0", "1"):
        since = features[f"since_mid_boss_claim_s_{team}"]
        inputs[f"claim_freshness_{team}"] = (
            0.0 if _missing(since) else CLAIM_CAP_S - min(max(float(since), 0.0), CLAIM_CAP_S)
        )
    inputs["claim_freshness_diff"] = inputs["claim_freshness_0"] - inputs["claim_freshness_1"]
    for team in ("0", "1"):
        inputs[f"respawn_wait_100s_{team}"] = features[f"respawn_wait_s_{team}"] / 100
    # Enemy wait minus own wait, so that, like every other diff, a larger value is better for Team0.
    inputs["respawn_wait_diff_100s"] = inputs["respawn_wait_100s_1"] - inputs["respawn_wait_100s_0"]
    return inputs


def hero_signs(features: FeatureRow) -> dict[int, float]:
    """+1 for each hero Team0 has, -1 for each hero Team1 has. Flips sign under a team swap."""
    signs: dict[int, float] = {}
    for team, sign in (("0", 1.0), ("1", -1.0)):
        for slot in HERO_SLOTS:
            hero_id = int(features[f"{slot}_{team}"])
            if hero_id != NO_HERO:
                signs[hero_id] = signs.get(hero_id, 0.0) + sign
    return signs


def _hero_matrix(rows: list[FeatureRow], heroes: tuple[int, ...]) -> np.ndarray:
    """One column per known hero; a hero not in `heroes` (new since training) is left out."""
    column = {hero_id: i for i, hero_id in enumerate(heroes)}
    matrix = np.zeros((len(rows), len(heroes)))
    for r, row in enumerate(rows):
        for hero_id, sign in hero_signs(row).items():
            if hero_id in column:
                matrix[r, column[hero_id]] = sign
    return matrix


def seen_heroes(rows: list[FeatureRow]) -> tuple[int, ...]:
    return tuple(sorted({hero_id for row in rows for hero_id in hero_signs(row)}))


def _matrix(rows: list[FeatureRow], names: tuple[str, ...]) -> np.ndarray:
    return np.array([[inputs[n] for n in names] for inputs in map(model_inputs, rows)], dtype=float)


def _swap_levels(levels: np.ndarray) -> np.ndarray:
    """LEVEL_INPUTS of the swapped state, computed exactly from the unswapped ones."""
    names = list(LEVEL_INPUTS)
    swapped = levels.copy()
    for i, name in enumerate(names):
        if name in ("net_worth_diff_k", "log_net_worth_ratio", "kill_diff"):
            swapped[:, i] = -levels[:, i]
        elif name.endswith("_0"):
            swapped[:, i] = levels[:, names.index(name[:-2] + "_1")]
        elif name.endswith("_1"):
            swapped[:, i] = levels[:, names.index(name[:-2] + "_0")]
    return swapped


def time_basis(t_s: np.ndarray) -> np.ndarray:
    """Piecewise-linear (tent) weights of each time on KNOTS_S: non-negative, summing to 1."""
    t = np.clip(np.asarray(t_s, dtype=float), KNOTS_S[0], KNOTS_S[-1])
    basis = np.zeros((len(t), len(KNOTS_S)))
    for k, knot in enumerate(KNOTS_S):
        if k > 0:
            left = KNOTS_S[k - 1]
            rising = (t >= left) & (t <= knot)
            basis[rising, k] = (t[rising] - left) / (knot - left)
        if k < len(KNOTS_S) - 1:
            right = KNOTS_S[k + 1]
            falling = (t >= knot) & (t < right)
            basis[falling, k] = (right - t[falling]) / (right - knot)
    basis[t == KNOTS_S[-1], -1] = 1.0
    return basis


def input_basis(name: str, t_s: np.ndarray) -> np.ndarray:
    """time_basis for one input: see WALKERS_LINE_S and GUARDIANS_LAST_S."""
    t = np.asarray(t_s, dtype=float)
    if name == "guardians_diff":
        return time_basis(np.minimum(t, GUARDIANS_LAST_S))
    if name != "walkers_diff":
        return time_basis(t)
    first, last = WALKERS_LINE_S
    at_first, at_last = time_basis(np.array([first, last]))
    share = np.clip((t - first) / (last - first), 0, 1)[:, None]
    return np.where((t < last)[:, None], (1 - share) * at_first + share * at_last, time_basis(t))


def _logistic_design(rows: list[FeatureRow], inputs: tuple[str, ...], heroes: tuple[int, ...] = ()) -> np.ndarray:
    """Each sign-flipping input, then each hero sign, times each of its time-basis weights. Flips sign
    exactly under a team swap."""
    diffs = np.hstack([_matrix(rows, inputs), _hero_matrix(rows, heroes)])
    t_s = np.array([r["t_s"] for r in rows])
    design = diffs[:, :, None] * time_basis(t_s)[:, None, :]
    for i, name in enumerate(inputs):
        if name in ("walkers_diff", "guardians_diff"):
            design[:, i] = diffs[:, i, None] * input_basis(name, t_s)
    return design.reshape(len(rows), -1)


def _fit_logistic(rows: list[TrainingRow], inputs: tuple[str, ...], heroes: tuple[int, ...] = ()) -> dict[str, Any]:
    """Logistic regression with no intercept on scaled sign-flipping inputs.

    No intercept on inputs that flip sign makes p(x) + p(swap(x)) = 1 exact. The weights of
    `inputs` are non-negative, which on non-negative time weights makes every own advantage raise
    p. Hero weights have either sign (a hero can be weak at some time) and a stronger penalty.
    """
    x = _logistic_design(rows, inputs, heroes)
    y = np.array([r["team0_won"] for r in rows], dtype=float)
    scale = x.std(axis=0)
    scale[scale < 1e-12] = 1.0
    xs = x / scale
    n_bounded = len(inputs) * len(KNOTS_S)
    l2 = np.full(x.shape[1], 1e-4)
    l2[n_bounded:] = HERO_L2

    def loss_and_grad(w: np.ndarray) -> tuple[float, np.ndarray]:
        p = np.clip(expit(xs @ w), 1e-15, 1 - 1e-15)
        loss = -np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)) + l2 @ (w * w)
        grad = xs.T @ (p - y) / len(y) + 2 * l2 * w
        return loss, grad

    bounds = [(0, None)] * n_bounded + [(None, None)] * (x.shape[1] - n_bounded)
    result = minimize(loss_and_grad, np.zeros(x.shape[1]), jac=True, method="L-BFGS-B", bounds=bounds)
    return {"inputs": list(inputs), "heroes": list(heroes), "scale": scale.tolist(), "weights": result.x.tolist()}


def _levels(rows: list[FeatureRow], heroes: tuple[int, ...]) -> np.ndarray:
    """Inputs of the boosted model: LEVEL_INPUTS, then one sign column per known hero."""
    return np.hstack([_matrix(rows, tuple(LEVEL_INPUTS)), _hero_matrix(rows, heroes)])


def _swap_hero_levels(levels: np.ndarray) -> np.ndarray:
    n = len(LEVEL_INPUTS)
    return np.hstack([_swap_levels(levels[:, :n]), -levels[:, n:]])


def _fit_lightgbm(
    rows: list[TrainingRow], validation: list[TrainingRow] | None, heroes: tuple[int, ...] = ()
) -> "lgb.Booster":
    """Monotone gradient boosting, trained on every row and its team-swapped copy. Hero signs have
    no forced direction."""
    import lightgbm as lgb

    params = {
        "objective": "binary",
        "learning_rate": 0.05,
        "num_leaves": 31,
        "min_data_in_leaf": 200,
        "lambda_l2": 1.0,
        "monotone_constraints": [*LEVEL_INPUTS.values(), *[0] * len(heroes)],
        "monotone_constraints_method": "advanced",
        "deterministic": True,
        "force_row_wise": True,
        "num_threads": 4,
        "seed": 0,
        "verbose": -1,
    }

    def dataset(part: list[TrainingRow]) -> lgb.Dataset:
        levels = _levels(part, heroes)
        y = np.array([r["team0_won"] for r in part], dtype=float)
        return lgb.Dataset(
            np.vstack([levels, _swap_hero_levels(levels)]), np.concatenate([y, 1 - y]), free_raw_data=False
        )

    train_set = dataset(rows)
    if validation is None:
        return lgb.train(params, train_set, num_boost_round=300)
    valid_set = dataset(validation)
    return lgb.train(
        params,
        train_set,
        num_boost_round=2000,
        valid_sets=[valid_set],
        callbacks=[lgb.early_stopping(50, verbose=False)],
    )


@dataclass
class Model:
    kind: str
    fitted: Any = None
    calibrator: dict[str, Any] | None = None
    info: dict[str, Any] = field(default_factory=dict)
    # A correction on top: the slope of the calibrated logit at each of KNOTS_S. Never saved.
    slopes: tuple[float, ...] | None = None

    def slope_at(self, t_s: float) -> float:
        """What the calibrated logit is multiplied by at game time t_s, linear between the knots."""
        return 1.0 if self.slopes is None else float(time_basis(np.array([t_s]))[0] @ np.array(self.slopes))

    def raw_rows(self, rows: list[FeatureRow]) -> np.ndarray:
        """Symmetric P(Team0 wins) before calibration."""
        if self.kind == "constant":
            return np.full(len(rows), 0.5)
        if self.kind in ("net_worth_logistic", "game_state_logistic", "logistic"):
            x = _logistic_design(rows, tuple(self.fitted["inputs"]), tuple(self.fitted["heroes"]))
            return expit((x / np.array(self.fitted["scale"])) @ np.array(self.fitted["weights"]))
        booster = self.fitted["booster"]
        levels = _levels(rows, tuple(self.fitted["heroes"]))
        own = booster.predict(levels, num_iteration=booster.best_iteration or None)
        swapped = booster.predict(_swap_hero_levels(levels), num_iteration=booster.best_iteration or None)
        return (own + 1 - swapped) / 2

    def predict_rows(self, rows: list[FeatureRow]) -> list[float]:
        """P(Team0 wins) for many rows, through the same input handling as predict."""
        p = calibrated(self.calibrator, self.raw_rows(rows))
        if self.slopes is not None:
            slope = time_basis(np.array([row["t_s"] for row in rows])) @ np.array(self.slopes)
            p = expit(slope * logit(np.clip(p, 1e-15, 1 - 1e-15)))
        return [float(x) for x in p]

    def predict(self, features: FeatureRow) -> float:
        """P(Team0 wins) for one state, symmetric under team swap."""
        return self.predict_rows([features])[0]


def calibrated(calibrator: dict[str, Any] | None, p: np.ndarray) -> np.ndarray:
    """Apply a symmetric calibrator: g(p) + g(1 - p) = 1, and g never decreases."""
    if calibrator is None:
        return p
    if calibrator["method"] == "platt":
        return expit(calibrator["slope"] * logit(np.clip(p, 1e-15, 1 - 1e-15)))
    xs, ys = np.array(calibrator["x"]), np.array(calibrator["y"])
    return (np.interp(p, xs, ys) + 1 - np.interp(1 - p, xs, ys)) / 2


def train(rows: list[TrainingRow], kind: str, validation: list[TrainingRow] | None = None) -> Model:
    """Fit a model of the given kind. Validation rows are used only for early stopping."""
    if kind == "constant":
        return Model(kind)
    if kind == "net_worth_logistic":
        return Model(kind, _fit_logistic(rows, ("net_worth_diff_k",)))
    if kind == "game_state_logistic":
        return Model(kind, _fit_logistic(rows, GAME_STATE_INPUTS))
    if kind == "logistic":
        return train_logistic(rows, DIFF_INPUTS, seen_heroes(rows))
    if kind == "lightgbm":
        heroes = seen_heroes(rows)
        return Model(kind, {"booster": _fit_lightgbm(rows, validation, heroes), "heroes": list(heroes)})
    raise ValueError(f"unknown model kind: {kind}")


def train_logistic(rows: list[TrainingRow], inputs: tuple[str, ...], heroes: tuple[int, ...] = ()) -> Model:
    """A logistic on chosen inputs and heroes, to measure what each group of inputs adds."""
    return Model("logistic", _fit_logistic(rows, inputs, heroes))


def calibrate(model: Model, validation: list[TrainingRow], method: str) -> Model:
    """Fit a symmetric calibrator (platt or isotonic) on validation rows."""
    p = model.raw_rows(validation)
    y = np.array([r["team0_won"] for r in validation], dtype=float)
    if method == "platt":
        z = logit(np.clip(p, 1e-15, 1 - 1e-15))
        result = minimize_scalar(lambda a: log_loss(y, expit(a * z)), bounds=(1e-3, 10), method="bounded")
        calibrator = {"method": "platt", "slope": float(result.x)}
    elif method == "isotonic":
        iso = IsotonicRegression(y_min=0, y_max=1, out_of_bounds="clip").fit(
            np.concatenate([p, 1 - p]), np.concatenate([y, 1 - y])
        )
        calibrator = {"method": "isotonic", "x": iso.X_thresholds_.tolist(), "y": iso.y_thresholds_.tolist()}
    else:
        raise ValueError(f"unknown calibration method: {method}")
    return Model(model.kind, model.fitted, calibrator, dict(model.info))


def _labels(rows: list[TrainingRow]) -> np.ndarray:
    return np.array([r["team0_won"] for r in rows], dtype=float)


def halves_by_match(rows: list[TrainingRow], seed: int = 0) -> tuple[list[TrainingRow], list[TrainingRow]]:
    """Two halves of rows, split by match at random: every row of a match lands in the same half."""
    match_ids = sorted({r["match_id"] for r in rows})
    first = set(np.random.default_rng(seed).permutation(match_ids)[: len(match_ids) // 2].tolist())
    return [r for r in rows if r["match_id"] in first], [r for r in rows if r["match_id"] not in first]


def cross_fitted_calibration(model: Model, validation: list[TrainingRow]) -> tuple[str | None, dict[str, float]]:
    """Pick no calibration, platt or isotonic by log loss on held-out halves of validation.

    Each calibrator is fitted on one half and scored on the other, both ways. A method is used only
    if its held-out log loss beats the uncalibrated model.
    """
    a, b = halves_by_match(validation)
    y = np.concatenate([_labels(b), _labels(a)])
    held_out = {"none": log_loss(y, np.concatenate([model.raw_rows(b), model.raw_rows(a)]))}
    for method in CALIBRATION_METHODS:
        p = np.concatenate([calibrate(model, a, method).predict_rows(b), calibrate(model, b, method).predict_rows(a)])
        held_out[method] = log_loss(y, p)
    best = min(held_out, key=lambda name: (held_out[name], name != "none"))
    return (None if best == "none" else best), held_out


def split_by_match(rows: list[TrainingRow], fraction: float) -> tuple[list[TrainingRow], list[TrainingRow]]:
    """Rows of the older matches and rows of the newest `fraction` of matches by start time."""
    start_times = {r["match_id"]: r["start_time"] for r in rows}
    older, newest = split_matches(start_times, fraction)
    return [r for r in rows if r["match_id"] in older], [r for r in rows if r["match_id"] in newest]


def validation_gain(
    y: np.ndarray, before: np.ndarray, after: np.ndarray, match_ids: list[int]
) -> tuple[float, float, float]:
    """Drop in log loss from `before` to `after`, with a 95% match-bootstrap interval."""
    gains = np.array(
        [log_loss(y[i], before[i]) - log_loss(y[i], after[i]) for i in bootstrap_indices(match_ids, 1000, seed=0)]
    )
    return log_loss(y, before) - log_loss(y, after), float(np.quantile(gains, 0.025)), float(np.quantile(gains, 0.975))


def fit_and_select(
    train_rows: list[TrainingRow], validation_fraction: float = VALIDATION_FRACTION
) -> tuple[Model, dict[str, Any]]:
    """Split train by match into fit and validation, fit every kind, pick and calibrate. Never sees test.

    Respawn wait and heroes are each kept only if the whole 95% match-bootstrap interval of their own
    validation log loss gain over the game state logistic is above 0; the logistic holds the groups
    kept. LightGBM is kept only if it beats that logistic by at least MIN_GAIN and the whole interval
    is in its favour.
    """
    fit_rows, valid_rows = split_by_match(train_rows, validation_fraction)
    models = {kind: train(fit_rows, kind, validation=valid_rows) for kind in KINDS}
    y = _labels(valid_rows)
    match_ids = [r["match_id"] for r in valid_rows]
    base = models["game_state_logistic"].raw_rows(valid_rows)

    heroes = seen_heroes(fit_rows)
    group_models = {
        "respawn wait": train_logistic(fit_rows, DIFF_INPUTS),
        "heroes": train_logistic(fit_rows, GAME_STATE_INPUTS, heroes),
        "heroes and respawn wait": models["logistic"],
    }
    group_gains = {
        name: validation_gain(y, base, m.raw_rows(valid_rows), match_ids) for name, m in group_models.items()
    }
    kept = tuple(name for name in ("respawn wait", "heroes") if group_gains[name][1] > 0)
    if kept:
        inputs = DIFF_INPUTS if "respawn wait" in kept else GAME_STATE_INPUTS
        models["logistic"] = train_logistic(fit_rows, inputs, heroes if "heroes" in kept else ())
        logistic = "logistic"
    else:
        logistic = "game_state_logistic"

    raw = {kind: model.raw_rows(valid_rows) for kind, model in models.items()}
    validation_log_loss = {kind: log_loss(y, p) for kind, p in raw.items()}
    gain, gain_low, gain_high = validation_gain(y, raw[logistic], raw["lightgbm"], match_ids)
    kind = "lightgbm" if gain >= MIN_GAIN and gain_low > 0 else logistic

    method, held_out_log_loss = cross_fitted_calibration(models[kind], valid_rows)
    picked = calibrate(models[kind], valid_rows, method) if method else models[kind]

    info = {
        "models": models,
        "fit_matches": len({r["match_id"] for r in fit_rows}),
        "validation_matches": len(set(match_ids)),
        "validation_log_loss": validation_log_loss,
        "group_gains": group_gains,
        "kept_groups": list(kept),
        "lightgbm_gain": (gain, gain_low, gain_high),
        "picked": kind,
        "calibration": method,
        "calibration_log_loss": held_out_log_loss,
    }
    picked.info = {key: value for key, value in info.items() if key != "models"}
    return picked, info


def _to_json(model: Model) -> dict[str, Any]:
    fitted = model.fitted
    if model.kind == "lightgbm":
        booster = model.fitted["booster"]
        fitted = {
            "booster": booster.model_to_string(num_iteration=booster.best_iteration or None),
            "heroes": model.fitted["heroes"],
        }
    return {
        "format_version": FORMAT_VERSION,
        "kind": model.kind,
        "claim_cap_s": CLAIM_CAP_S,
        "log_ratio_limit": LOG_RATIO_LIMIT,
        "knots_s": list(KNOTS_S),
        "fitted": fitted,
        "calibrator": model.calibrator,
        "info": model.info,
    }


def save(model: Model, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(_to_json(model)), encoding="utf-8")


def load(path: Path) -> Model:
    data = json.loads(path.read_text(encoding="utf-8"))
    saved_with = (data["format_version"], data["claim_cap_s"], data.get("log_ratio_limit"), data.get("knots_s"))
    if saved_with != (FORMAT_VERSION, CLAIM_CAP_S, LOG_RATIO_LIMIT, list(KNOTS_S)):
        raise ValueError(f"{path} was saved by an incompatible version")
    fitted = data["fitted"]
    if data["kind"] == "lightgbm":
        import lightgbm as lgb

        fitted = {"booster": lgb.Booster(model_str=fitted["booster"]), "heroes": fitted["heroes"]}
    return Model(data["kind"], fitted, data["calibrator"], data["info"])


def read_rows(path: Path) -> list[TrainingRow]:
    """Rows of a training data file (see build_training_data.py), with missing values as None."""
    result = duckdb.connect().execute(f"SELECT * FROM read_parquet('{path}')")
    names = [d[0] for d in result.description]
    return [dict(zip(names, values)) for values in result.fetchall()]
