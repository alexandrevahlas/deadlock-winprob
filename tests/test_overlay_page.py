"""The overlay page's own logic, run with node: whole percentages and what is left on screen;
and how the panel names the teams."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from deadlock_winprob.cards import odds_line
from deadlock_winprob.delivery import StreamSettings

TESTS = Path(__file__).parent
OVERLAY = TESTS.parent / "frontend" / "overlay.html"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")


LIVE_ODDS = ["odds", "dial"]


def play(*messages: dict, **settings) -> dict:
    """What the overlay shows after the settings and these messages."""
    script = json.dumps([StreamSettings(**settings).public(), *messages])
    run = subprocess.run(
        [NODE, TESTS / "overlay_page.js", OVERLAY], input=script, capture_output=True, text=True, check=True
    )
    return json.loads(run.stdout)


def tick(p_team0: float, t_s: int = 600) -> dict:
    return {"type": "tick", "t_s": t_s, "p_team0": p_team0, "odds": odds_line(p_team0)}


def swing(before: float, after: float) -> dict:
    card = {
        "header": "Walker Down",
        "header_team": None,
        "icon": "Walker Down",
        "cause": "Walker",
        "team": 0,
        "credit": None,
        "rows": [],
    }
    return {"type": "swing", "t_s": 600, "before": before, "after": after, "trigger": None, "card": card}


REJUV = {
    "type": "rejuv",
    "t_s": 590,
    "claimed_by": 1,
    "window_end_s": 770,
    "buffs": [None, {"window_end_s": 770, "revives_left": 3}],
}


@pytest.mark.parametrize(
    ("p", "expected"),
    [
        (0.725, [72, 28]),
        (0.125, [12, 88]),
        (0.5, [50, 50]),
        (0.995, [99, 1]),
        (0.996, [99, 1]),
        (0.004, [1, 99]),
        (0, [1, 99]),
        (1, [99, 1]),
    ],
)
def test_the_two_sides_of_a_card_add_up_to_100_and_never_reach_it(p, expected):
    shown = play(swing(before=p, after=p))

    assert shown["card"]
    assert [int(text.rstrip("%")) for text in shown["pct"]] == expected


@pytest.mark.parametrize("display", LIVE_ODDS)
@pytest.mark.parametrize("p", [0.725, 0.125, 0.5, 0.004, 0.333, 0.667, 0.996, 0, 1])
def test_the_live_odds_read_the_same_as_on_the_panel(p, display):
    shown = play(tick(p), display=display)

    assert shown["odds"]
    assert re.findall(r"\d+%", shown["odds_text"]) == re.findall(r"\d+%", odds_line(p))


@pytest.mark.parametrize("display", LIVE_ODDS)
def test_the_live_odds_and_the_rejuv_countdown_clear_when_the_game_ends(display):
    before = play(tick(0.9), REJUV, display=display, overlay_rejuv=True)
    after = play(tick(0.9), REJUV, {"type": "end", "winner": 0}, display=display, overlay_rejuv=True)

    assert (before["odds"], before["rejuv"]) == (True, True)
    assert (after["odds"], after["rejuv"]) == (False, False)


@pytest.mark.parametrize("display", LIVE_ODDS)
def test_the_live_odds_and_the_rejuv_countdown_clear_when_the_program_stops(display):
    """Nothing says that they are out of date, and a program started again knows nothing about them."""
    close, settings = {"type": "close"}, {"display": display, "overlay_rejuv": True}
    stopped = play(tick(0.9), REJUV, close, **settings)
    started_again = play(tick(0.9), REJUV, close, StreamSettings(**settings).public(), **settings)
    next_second = play(tick(0.9), REJUV, close, tick(0.8, t_s=601), **settings)

    assert (stopped["odds"], stopped["rejuv"]) == (False, False)
    assert (started_again["odds"], started_again["rejuv"]) == (False, False)
    assert next_second["odds"] and "80%" in next_second["odds_text"]


LATE, LIVE = {"type": "late", "late": True}, {"type": "late", "late": False}


@pytest.mark.parametrize("display", LIVE_ODDS)
def test_the_live_odds_and_the_rejuv_countdown_leave_while_they_are_late_and_come_back_by_themselves(display):
    settings = {"display": display, "overlay_rejuv": True}
    late = play(tick(0.9), REJUV, LATE, **settings)
    catching_up = play(tick(0.9), REJUV, LATE, tick(0.8, t_s=601), REJUV, **settings)
    back = play(tick(0.9), REJUV, LATE, tick(0.7, t_s=602), LIVE, **settings)

    assert (late["odds"], late["rejuv"]) == (False, False)
    assert (catching_up["odds"], catching_up["rejuv"]) == (False, False)
    assert (back["odds"], back["rejuv"]) == (True, True) and "70%" in back["odds_text"]


def test_an_overlay_opened_during_a_stall_shows_no_old_percent():
    assert not play(LATE, tick(0.9), display="odds")["odds"]


def test_a_card_on_screen_finishes_when_the_feed_is_late():
    assert play(swing(before=0.8, after=0.95), LATE)["card"]


def test_a_program_started_again_during_a_stall_shows_the_line_with_its_first_second():
    assert play(tick(0.9), LATE, {"type": "close"}, tick(0.8, t_s=601), display="odds")["odds"]


def test_a_card_on_air_when_the_game_ends_stays_for_its_time():
    assert play(swing(before=0.8, after=0.95), {"type": "end", "winner": 0})["card"]


def test_the_panel_calls_the_teams_by_name_and_keeps_a_logo_space_for_each():
    panel = (OVERLAY.parent / "panel.html").read_text().split("<script>")[0]

    assert "Team0" not in panel and "Team1" not in panel
    assert panel.count('class="logo" data-team="0"') == panel.count('class="logo" data-team="1"') == 2
