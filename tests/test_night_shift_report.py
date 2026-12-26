"""The Night Shift calibration report: its slopes and its gain, on rows whose true slope is known."""

from datetime import datetime

import numpy as np
import pytest
from model_fixtures import even_state
from test_night_shift_correction import SHIPPED

from deadlock_winprob.model import Model, load
from deadlock_winprob.night_shift_report import DECIDES, Sample, files_with, reliability, with_interval
from deadlock_winprob.pregame import NIGHT_SHIFT_SLOPES, logit, night_shift_model

MODEL = load(SHIPPED)


def rows_won_as(model: Model, matches: int, seed: int) -> list[dict]:
    """Snapshots with random leads in souls, each with a result drawn with the model's own probability."""
    rng = np.random.default_rng(seed)
    rows = []
    for match_id in range(1, matches + 1):
        for t_s in (182, 542, 902, 1202, 1502, 1802, 2102, 2402):
            features = even_state(t_s)
            lead = int(np.clip(rng.normal(0, 0.12), -0.4, 0.4) * 2700 * t_s / 60)
            team = 2700 * t_s / 60
            features |= {"net_worth_diff": 2 * lead, "net_worth_ratio": (team + lead) / (team - lead)}
            rows.append({**features, "match_id": match_id, "start_time": datetime(2026, 12, 1)})
    won = rng.random(len(rows)) < np.array(model.predict_rows(rows))
    return [{**r, "team0_won": int(w)} for r, w in zip(rows, won)]


def sample(rows: list[dict]) -> Sample:
    return Sample(rows, MODEL, str, {})


def test_a_calibrated_model_has_a_slope_of_one_and_gains_nothing_from_the_correction():
    right = sample(rows_won_as(MODEL, 2500, seed=1))

    assert right.slopes()[DECIDES][0] == pytest.approx(1.0, abs=0.06)
    assert right.log_loss_gain()[0] < 0


def test_the_slopes_of_the_correction_are_found_again_and_it_gains():
    cautious = sample(rows_won_as(night_shift_model(MODEL), 2500, seed=2))

    assert cautious.knot_slopes() == pytest.approx(NIGHT_SHIFT_SLOPES[:4], abs=0.15)
    gain, low, high = cautious.log_loss_gain()
    assert 0 < low < gain < high


def test_the_binned_slope_is_that_of_a_direct_fit():
    rows = sample(rows_won_as(night_shift_model(MODEL), 600, seed=3))
    slope = rows.slope(np.ones(len(rows.y), bool))
    grid = np.arange(0.5, 2.5, 0.001)
    direct = grid[np.argmin([np.sum(np.logaddexp(0, b * rows.z) - b * rows.y * rows.z) for b in grid])]

    assert slope[0] == pytest.approx(direct, abs=0.005)
    assert np.quantile(slope[1:], 0.025) < slope[0] < np.quantile(slope[1:], 0.975)


def test_the_rating_edge_and_the_correction_match_the_live_model():
    rows = rows_won_as(MODEL, 5, seed=4)
    plain, with_edge = sample(rows), Sample(rows, MODEL, str, {r["match_id"]: 1.0 for r in rows})
    early = plain.t < 600

    assert (with_edge.z[early] > plain.z[early]).all()
    assert with_edge.z[~early] == pytest.approx(plain.z[~early])
    assert plain.corrected() == pytest.approx([logit(p) for p in night_shift_model(MODEL).predict_rows(rows)], abs=1e-6)


def test_only_files_that_can_hold_a_match_are_read():
    files = [
        {"kind": "base", "key": "a", "min_match_id": 1_000_000, "max_match_id": 1_400_000},
        {"kind": "base", "key": "b", "min_match_id": 1_400_001, "max_match_id": 1_999_999},
        {"kind": "delta", "key": "c", "rows_by_partition": {"1": 5}},
        {"kind": "residual", "key": "d", "rows_by_partition": {"2": 5}},
    ]
    manifest = {"public_url": "https://x", "tables": {"match_player": {"files": files}}}

    assert files_with(manifest, [1_500_000]) == [
        ("base", "https://x/b", [1_500_000]),
        ("delta", "https://x/c", [1_500_000]),
    ]


def test_the_table_reads_the_favourite_on_either_side():
    rows = sample(rows_won_as(MODEL, 50, seed=5))
    z = np.where(np.arange(len(rows.y)) % 2 == 0, 1.0, -1.0)  # 73.1% for one side or the other
    rows.y = (z > 0).astype(float)

    count, shown, won = reliability(rows, z)[2]
    assert (count, won) == (len(z), 1.0) and shown == pytest.approx(0.731, abs=1e-3)


def test_an_interval_is_written_with_its_sign():
    assert with_interval(np.array([0.4, *np.linspace(-1, 1, 101)]), "+") == "+0.40 [-0.95, +0.95]"
