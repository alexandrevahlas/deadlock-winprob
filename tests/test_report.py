from deadlock_winprob.model import train
from deadlock_winprob.metrics import TIME_BUCKETS
from deadlock_winprob.train_model import MAX_PER_TEAM, checks, worth_table
from model_fixtures import synthetic_rows

ROWS = synthetic_rows(300, seed=1)
EVENT_COUNTS = {"Guardian": "guardians", "Walker": "walkers", "Shrine": "shrines"}


def test_worth_table_never_shows_a_negative_effect_or_an_impossible_building():
    worth = worth_table(train(ROWS, "logistic"), [r for r in ROWS])

    assert {w["t_s"] for w in worth} == {540, 1200, 1800}
    for w in worth:
        assert w["delta"] is None or w["delta"] >= 0
        if w["event"] in EVENT_COUNTS:
            name = EVENT_COUNTS[w["event"]]
            assert w["all_taken"] == (w["start"][name] + 1 > MAX_PER_TEAM[name])
            if w["all_taken"]:
                assert w["delta"] is None


def _report(picked_ece: float, raw_ece: float, calibration: str | None) -> dict:
    test = {bucket: {"picked": {"ECE": (0.01, 0.0, 0.02)}} for bucket in TIME_BUCKETS}
    test["all"] = {"picked": {"ECE": (picked_ece, 0.0, 0.05)}, "logistic": {"ECE": (raw_ece, 0.0, 0.05)}}
    validation = {"lightgbm_gain": (0.0, -0.001, 0.001), "picked": "logistic", "calibration": calibration}
    return {"validation": validation, "test": test}


def test_checks_stop_when_calibration_makes_test_worse():
    assert "- STOP: platt calibration on test ECE 0.0157, uncalibrated 0.0101." in checks(
        _report(0.0157, 0.0101, "platt"), []
    )
    assert "- OK: platt calibration on test ECE 0.0090, uncalibrated 0.0101." in checks(
        _report(0.0090, 0.0101, "platt"), []
    )
    assert not any("calibration" in line for line in checks(_report(0.0101, 0.0101, None), []))
