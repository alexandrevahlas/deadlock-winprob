"""When both teams pick up Rejuvenators, each has its own revives and its own end. For the panel, the
overlay's strip and the viewer only: never a model input."""

import os
from pathlib import Path

import pytest
from live_fixtures import boss_killed, rejuv, stream
from swing_fixtures import fitted_model
from test_delivery import LOOSE

from deadlock_winprob import live_runner
from deadlock_winprob.delivery import pipeline
from deadlock_winprob.live_events import read_recording

MODEL = fitted_model()
REVIVE, WINDOW_END = 5, 6
AMBER, SAPPHIRE = 2, 3
RECORDINGS = Path(__file__).parent.parent / "recordings"

SPLIT = {
    150.0: [boss_killed(150.0, 4, None, killer=107)],
    157.0: [rejuv(157.0, 107, SAPPHIRE, SAPPHIRE)],
    158.0: [rejuv(158.0, 108, SAPPHIRE, SAPPHIRE), rejuv(158.0, 101, AMBER, SAPPHIRE)],
    163.0: [rejuv(163.0, 109, SAPPHIRE, SAPPHIRE, status=REVIVE)],
    169.0: [rejuv(169.0, 102, AMBER, SAPPHIRE, status=REVIVE), rejuv(169.0, 102, AMBER, SAPPHIRE, status=WINDOW_END)],
}


def rows(changes: dict, until: float = 400.0) -> list[dict]:
    return [r for r in live_runner.run(stream(changes, until=until), MODEL) if "t_s" in r]


def buffs(changes: dict) -> list[dict | None]:
    return rows(changes)[-1]["mid_bosses"][0]["buffs"]


def test_each_team_has_its_own_revives_and_its_own_end():
    # As in 157245594 at 27:09: Amber's one was used at 27:28, Sapphire still had one.
    assert buffs(SPLIT) == [{"revives_left": 0, "window_end_s": 169}, {"revives_left": 1, "window_end_s": 337}]


def test_a_team_without_a_rejuvenator_has_no_buff():
    alone = {150.0: SPLIT[150.0], 157.0: SPLIT[157.0], 160.0: [rejuv(160.0, 108, SAPPHIRE, SAPPHIRE)]}

    assert buffs(alone) == [None, {"revives_left": 2, "window_end_s": 337}]
    assert buffs({150.0: SPLIT[150.0]}) == [None, None]


def test_a_teams_180_s_start_at_its_own_first_pickup():
    late = {150.0: SPLIT[150.0], 157.0: SPLIT[157.0], 170.0: [rejuv(170.0, 101, AMBER, SAPPHIRE)]}

    assert [b["window_end_s"] for b in buffs(late)] == [350, 337]


def test_the_panel_is_told_each_time_a_team_uses_one():
    told = [m for m in pipeline(stream(SPLIT, until=200.0), MODEL, LOOSE) if m["type"] == "rejuv"]

    assert [m["t_s"] for m in told] == [157, 158, 163, 169]
    assert told[-1]["buffs"] == [{"revives_left": 0, "window_end_s": 169}, {"revives_left": 1, "window_end_s": 337}]


def test_what_the_swings_and_the_model_read_stays_the_same():
    last = rows(SPLIT)[-1]
    boss = {k: v for k, v in last["mid_bosses"][0].items() if k != "buffs"}

    # The recap and the claim follow the last team that picked one up, as before.
    assert boss == {
        "killed_s": 150,
        "killed_by": 1,
        "pickups": [1, 2],
        "claimed_by": 0,
        "revives_used": 1,
        "window_end_s": 169,
    }
    assert not [name for name in last["features"] if "buff" in name or "revive" in name]
    assert [last["features"][f"mid_boss_claims_{team}"] for team in (0, 1)] == [1, 0]


@pytest.mark.skipif(
    not os.environ.get("REPLAY_RECORDINGS"), reason="set REPLAY_RECORDINGS=1 to replay the recorded matches"
)
def test_the_recorded_split_that_the_panel_called_over():
    """157245594: Sapphire's second one was never used, and the game ended at 29:22 with it."""
    told = [
        m for m in pipeline(read_recording(RECORDINGS / "157245594.jsonl.gz"), MODEL, LOOSE) if m["type"] == "rejuv"
    ]

    assert told[-1]["pickups"] == [1, 2] and told[-1]["window_end_s"] == 27 * 60 + 28
    assert told[-1]["buffs"] == [
        {"revives_left": 0, "window_end_s": 27 * 60 + 28},
        {"revives_left": 1, "window_end_s": 30 * 60 + 16},
    ]
