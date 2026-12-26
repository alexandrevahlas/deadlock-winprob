"""Rejuvenator information on runner rows: shown on stream, never a model input."""

from live_fixtures import boss_killed, rejuv, stream
from swing_fixtures import fitted_model

from deadlock_winprob import live_runner

MODEL = fitted_model()
REVIVE, WINDOW_END = 5, 6


def last_info(changes: dict) -> dict:
    rows = [r for r in live_runner.run(stream(changes, until=400.0), MODEL) if "t_s" in r]
    return rows[-1]["mid_bosses"][0]


def test_the_buff_window_ends_180_s_after_the_first_pickup():
    info = last_info(
        {
            150.0: [boss_killed(150.0, 4, None, killer=101)],
            157.0: [rejuv(157.0, 101, 2, 2)],
            160.0: [rejuv(160.0, 102, 2, 2)],
        }
    )

    assert info == {
        "killed_s": 150,
        "killed_by": 0,
        "pickups": [2, 0],
        "claimed_by": 0,
        "revives_used": 0,
        "window_end_s": 337,
        "buffs": [{"window_end_s": 337, "revives_left": 2}, None],
    }


def test_revives_of_the_claiming_team_are_counted_and_an_early_end_shortens_the_window():
    info = last_info(
        {
            150.0: [boss_killed(150.0, 4, None, killer=101)],
            157.0: [rejuv(157.0, 101, 2, 2)],
            200.0: [rejuv(200.0, 103, 2, 2, status=REVIVE)],
            210.0: [rejuv(210.0, 108, 3, 2, status=REVIVE)],
            250.0: [rejuv(250.0, 104, 2, 2, status=WINDOW_END)],
        }
    )

    assert info["revives_used"] == 1
    assert info["window_end_s"] == 250


def test_rows_without_a_mid_boss_have_an_empty_list():
    rows = [r for r in live_runner.run(stream(until=5.0), MODEL) if "t_s" in r]

    assert {len(r["mid_bosses"]) for r in rows} == {0}
