import math
from collections import Counter

from deadlock_winprob.metrics import (
    bootstrap_indices,
    bootstrap_interval,
    brier,
    expected_calibration_error,
    favourite_wins,
    log_loss,
    time_bucket,
)

Y = [1, 0, 1, 0]
P = [0.9, 0.2, 0.6, 0.5]


# 5. Metric functions match hand-computed values.


def test_log_loss_matches_hand_computed_value():
    expected = -(math.log(0.9) + math.log(0.8) + math.log(0.6) + math.log(0.5)) / 4

    assert math.isclose(log_loss(Y, P), expected)


def test_brier_matches_hand_computed_value():
    # (0.1^2 + 0.2^2 + 0.4^2 + 0.5^2) / 4
    assert math.isclose(brier(Y, P), 0.115)


def test_ece_matches_hand_computed_value_with_one_row_per_bin():
    # Each row is alone in its bin: (0.1 + 0.2 + 0.4 + 0.5) / 4
    assert math.isclose(expected_calibration_error(Y, P), 0.3)


def test_ece_compares_bin_means_and_weights_bins_by_rows():
    # Bin 5 holds 0.55 and 0.55 with outcomes 1 and 0: |0.55 - 0.5| = 0.05, weight 2/3.
    # Bin 9 holds 1.0 (the top edge goes to the last bin) with outcome 1: error 0, weight 1/3.
    assert math.isclose(expected_calibration_error([1, 0, 1], [0.55, 0.55, 1.0]), 0.05 * 2 / 3)


def test_log_loss_stays_finite_at_certain_wrong_predictions():
    assert math.isfinite(log_loss([1, 0], [0.0, 1.0]))


# 6. Bootstrap resamples whole matches, not rows.


MATCH_IDS = [1, 1, 1, 2, 2, 2, 2, 2, 3, 3]
ROWS_PER_MATCH = {1: 3, 2: 5, 3: 2}


def test_bootstrap_draws_whole_matches_with_replacement():
    resamples = bootstrap_indices(MATCH_IDS, n=200, seed=0)

    assert len(resamples) == 200
    for indices in resamples:
        counts = Counter(MATCH_IDS[i] for i in indices)
        for match_id, rows in counts.items():
            assert rows % ROWS_PER_MATCH[match_id] == 0
        assert sum(rows // ROWS_PER_MATCH[m] for m, rows in counts.items()) == 3
    assert any(len(indices) != len(MATCH_IDS) for indices in resamples)


def test_bootstrap_is_reproducible_with_a_seed():
    a = bootstrap_indices(MATCH_IDS, n=20, seed=7)
    b = bootstrap_indices(MATCH_IDS, n=20, seed=7)

    assert all((x == y).all() for x, y in zip(a, b))


def test_bootstrap_interval_contains_the_full_sample_statistic():
    values = [0.1, 0.1, 0.1, 0.9, 0.9, 0.9, 0.9, 0.9, 0.5, 0.5]

    def mean(indices):
        return sum(values[i] for i in indices) / len(indices)

    point, low, high = bootstrap_interval(MATCH_IDS, mean, n=500, seed=0)

    assert math.isclose(point, sum(values) / len(values))
    assert low <= point <= high
    assert low >= 0.1 and high <= 0.9


# Report time buckets.


def test_time_buckets_are_half_open_minute_ranges():
    assert [time_bucket(t) for t in (180, 540, 600, 1140, 1200, 1500, 1799, 1800, 3000)] == [
        "0-10 min",
        "0-10 min",
        "10-20 min",
        "10-20 min",
        "20-30 min",
        "20-30 min",
        "20-30 min",
        "30+ min",
        "30+ min",
    ]


def test_favourite_wins_counts_a_50_50_call_as_half():
    # 0.9 and 0.6 favour Team0, which wins; 0.2 favours Team1, which wins; 0.5 is half.
    assert favourite_wins(Y, P) == 3.5 / 4
    assert favourite_wins([1, 0], [0.4, 0.7]) == 0.0
