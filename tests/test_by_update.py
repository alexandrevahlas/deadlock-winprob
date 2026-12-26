from datetime import datetime

from model_fixtures import synthetic_rows

from deadlock_winprob.model import train
from deadlock_winprob.train_model import by_update

NOV_26, NOV_30 = datetime(2026, 11, 26, 17, 21, 48), datetime(2026, 11, 30, 15, 23, 43)


def test_each_update_is_scored_by_a_model_that_never_saw_it():
    train_rows = [{**r, "game_update": NOV_26 if r["match_id"] <= 150 else NOV_30} for r in synthetic_rows(300, seed=1)]
    test_rows = [{**r, "game_update": NOV_30} for r in synthetic_rows(100, seed=2, first_match_id=1000)]
    picked = train(train_rows, "logistic")

    table = by_update(train_rows, test_rows, picked)

    assert [u["update"] for u in table] == [
        f"{NOV_26} (train, left out)",
        f"{NOV_30} (train, left out)",
        f"{NOV_30} (test, picked)",
    ]
    assert [u["matches"] for u in table] == [150, 150, 100]
    for u in table:
        assert 0 < u["log loss"] < 0.7 and 0 <= u["ECE"] < 0.2
