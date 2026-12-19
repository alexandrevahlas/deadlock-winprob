"""Probability metrics and a bootstrap that resamples whole matches."""

from collections.abc import Callable, Sequence

import numpy as np
from scipy.stats import rankdata

EPS = 1e-15


def log_loss(y: Sequence[int], p: Sequence[float]) -> float:
    y_arr = np.asarray(y, dtype=float)
    p_arr = np.clip(np.asarray(p, dtype=float), EPS, 1 - EPS)
    return float(-np.mean(y_arr * np.log(p_arr) + (1 - y_arr) * np.log(1 - p_arr)))


def brier(y: Sequence[int], p: Sequence[float]) -> float:
    return float(np.mean((np.asarray(p, dtype=float) - np.asarray(y, dtype=float)) ** 2))


def expected_calibration_error(y: Sequence[int], p: Sequence[float], bins: int = 10) -> float:
    """Equal-width bins on [0, 1]; the weighted mean of |mean p - mean y| over non-empty bins."""
    y_arr = np.asarray(y, dtype=float)
    p_arr = np.asarray(p, dtype=float)
    index = np.minimum((p_arr * bins).astype(int), bins - 1)
    total = 0.0
    for b in np.unique(index):
        in_bin = index == b
        total += in_bin.sum() * abs(p_arr[in_bin].mean() - y_arr[in_bin].mean())
    return float(total / len(p_arr))


def auc(y: Sequence[int], p: Sequence[float]) -> float:
    """Area under the ROC curve from ranks; nan when only one class is present."""
    y_arr = np.asarray(y, dtype=int)
    positives = y_arr.sum()
    negatives = len(y_arr) - positives
    if positives == 0 or negatives == 0:
        return float("nan")
    ranks = rankdata(np.asarray(p, dtype=float))
    return float((ranks[y_arr == 1].sum() - positives * (positives + 1) / 2) / (positives * negatives))


def favourite_wins(y: Sequence[int], p: Sequence[float]) -> float:
    """Share of rows where the team the model favours wins; a 50/50 call counts as half."""
    y_arr = np.asarray(y, dtype=float)
    p_arr = np.asarray(p, dtype=float)
    right = np.where(p_arr == 0.5, 0.5, (p_arr > 0.5) == (y_arr == 1))
    return float(right.mean())


def bootstrap_indices(match_ids: Sequence[int], n: int, seed: int) -> list[np.ndarray]:
    """n resamples of row indices, each drawing whole matches with replacement."""
    ids = np.asarray(match_ids)
    matches, inverse = np.unique(ids, return_inverse=True)
    order = np.argsort(inverse, kind="stable")
    rows_of = np.split(order, np.cumsum(np.bincount(inverse))[:-1])
    rng = np.random.default_rng(seed)
    resamples = []
    for _ in range(n):
        drawn = rng.integers(0, len(matches), size=len(matches))
        resamples.append(np.concatenate([rows_of[i] for i in drawn]))
    return resamples


def bootstrap_interval(
    match_ids: Sequence[int],
    statistic: Callable[[np.ndarray], float],
    n: int = 1000,
    seed: int = 0,
) -> tuple[float, float, float]:
    """Statistic on all rows, and the 2.5% and 97.5% quantiles over match-level resamples."""
    point = statistic(np.arange(len(match_ids)))
    values = np.array([statistic(indices) for indices in bootstrap_indices(match_ids, n, seed)])
    values = values[~np.isnan(values)]
    return float(point), float(np.quantile(values, 0.025)), float(np.quantile(values, 0.975))


TIME_BUCKETS = ("0-10 min", "10-20 min", "20-30 min", "30+ min")


def time_bucket(t_s: int) -> str:
    """Report bucket of a snapshot time: [0, 10), [10, 20), [20, 30) and 30+ minutes."""
    return TIME_BUCKETS[min(int(t_s // 600), 3)]
