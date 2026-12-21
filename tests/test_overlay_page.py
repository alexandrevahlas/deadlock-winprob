"""The overlay page's own logic, run with node: whole percentages, fitting names, what is left on screen."""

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


def play(*messages: dict, **settings) -> dict:
    """What the overlay shows after the settings and these messages."""
    script = json.dumps([StreamSettings(**settings).public(), *messages])
    run = subprocess.run([NODE, TESTS / "overlay_page.js", OVERLAY], input=script, capture_output=True, text=True, check=True)
    return json.loads(run.stdout)


def tick(p_team0: float, t_s: int = 600) -> dict:
    return {"type": "tick", "t_s": t_s, "p_team0": p_team0, "odds": odds_line(p_team0)}


def swing(before: float, after: float, header: str = "Team Fight") -> dict:
    card = {"header": header, "header_team": None, "icon": "Team Fight", "stats": []}
    return {"type": "swing", "t_s": 600, "before": before, "after": after, "trigger": None, "card": card}


REJUV = {"type": "rejuv", "t_s": 590, "claimed_by": 1, "window_end_s": 770}


@pytest.mark.parametrize(
    ("p", "expected"),
    [(0.725, [72, 28]), (0.125, [12, 88]), (0.5, [50, 50]), (0.995, [100, 0]), (0.004, [0, 100]), (0, [0, 100]), (1, [100, 0])],
)
def test_the_two_sides_of_a_card_add_up_to_100(p, expected):
    shown = play(swing(before=p, after=p))

    assert shown["card"]
    assert [int(text.rstrip("%")) for text in shown["pct"]] == expected
    before0, after0, before1, after1 = (int(n) for n in re.findall(r"(\d+)%", shown["change"][0]))
    assert [before0, before1] == [after0, after1] == expected


@pytest.mark.parametrize("p", [0.725, 0.125, 0.5, 0.004, 0.333, 0.667])
def test_the_odds_line_reads_the_same_as_on_the_panel(p):
    shown = play(tick(p), display="odds")

    assert shown["odds"]
    assert re.findall(r"\d+%", shown["odds_text"]) == re.findall(r"\d+%", odds_line(p))


def test_a_long_header_shrinks_until_it_really_fits():
    # The stand-in page draws characters 0.63em wide in a 408px box. 36 of them come to 408.24px at
    # 18px, which whole-pixel widths read as a fit.
    long = play(swing(before=0.4, after=0.6, header="x" * 36))
    short = play(swing(before=0.4, after=0.6))

    assert 390 < long["title_width"][0] <= 408
    assert short["title_size"] == [26]


def test_the_odds_line_and_the_rejuv_countdown_clear_when_the_game_ends():
    before = play(tick(0.9), REJUV, display="odds", overlay_rejuv=True)
    after = play(tick(0.9), REJUV, {"type": "end", "winner": 0}, display="odds", overlay_rejuv=True)

    assert (before["odds"], before["rejuv"]) == (True, True)
    assert (after["odds"], after["rejuv"]) == (False, False)


def test_a_card_on_air_when_the_game_ends_stays_for_its_time():
    assert play(swing(before=0.8, after=0.95), {"type": "end", "winner": 0})["card"]
