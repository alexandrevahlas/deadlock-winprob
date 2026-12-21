"""The overlay page's own logic, run with node: whole percentages, fitting names, what is left on screen;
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
    [(0.725, [72, 28]), (0.125, [12, 88]), (0.5, [50, 50]), (0.995, [99, 1]), (0.996, [99, 1]), (0.004, [1, 99]), (0, [1, 99]), (1, [99, 1])],
)
def test_the_two_sides_of_a_card_add_up_to_100_and_never_reach_it(p, expected):
    shown = play(swing(before=p, after=p))

    assert shown["card"]
    assert [int(text.rstrip("%")) for text in shown["pct"]] == expected
    before0, after0, before1, after1 = (int(n) for n in re.findall(r"(\d+)%", shown["change"][0]))
    assert [before0, before1] == [after0, after1] == expected


@pytest.mark.parametrize("p", [0.725, 0.125, 0.5, 0.004, 0.333, 0.667, 0.996, 0, 1])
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


def test_a_flat_recap_shows_the_percent_without_the_change():
    flat = play({**swing(before=0.90, after=0.79), "trigger": "Rejuv push", "flat": True})
    moved = play({**swing(before=0.52, after=0.58), "trigger": "Rejuv push", "flat": False})

    assert flat["card"] and flat["pct"] == ["79%", "21%"] and flat["change"] == []
    assert moved["change"] == ["52% → 58%48% → 42%"]


@pytest.mark.parametrize(
    ("logos", "places"),
    [(["", ""], []), (["a.png", ""], ["/assets/a.png", None]), (["", "b.png"], [None, "/assets/b.png"]), (["a.png", "b.png"], ["/assets/a.png", "/assets/b.png"])],
)
def test_one_logo_keeps_a_place_on_both_sides_and_none_keeps_no_place(logos, places):
    assert play(swing(before=0.4, after=0.6), team_logos=logos)["logo_files"] == places


def test_an_image_whose_file_is_missing_leaves_an_empty_place():
    shown = play(swing(before=0.4, after=0.6), team_logos=["a.png", "missing.png"], icons={"Team Fight": "missing.svg"})

    assert shown["hidden"] == ["/assets/missing.png", "/assets/missing.svg"]


def test_the_odds_line_and_the_rejuv_countdown_clear_when_the_game_ends():
    before = play(tick(0.9), REJUV, display="odds", overlay_rejuv=True)
    after = play(tick(0.9), REJUV, {"type": "end", "winner": 0}, display="odds", overlay_rejuv=True)

    assert (before["odds"], before["rejuv"]) == (True, True)
    assert (after["odds"], after["rejuv"]) == (False, False)


def test_the_odds_line_and_the_rejuv_countdown_clear_when_the_program_stops():
    """Nothing says that they are out of date, and a program started again knows nothing about them."""
    close, settings = {"type": "close"}, {"display": "odds", "overlay_rejuv": True}
    stopped = play(tick(0.9), REJUV, close, **settings)
    started_again = play(tick(0.9), REJUV, close, StreamSettings(**settings).public(), **settings)
    next_second = play(tick(0.9), REJUV, close, tick(0.8, t_s=601), **settings)

    assert (stopped["odds"], stopped["rejuv"]) == (False, False)
    assert (started_again["odds"], started_again["rejuv"]) == (False, False)
    assert next_second["odds"] and "80%" in next_second["odds_text"]


def test_a_card_on_air_when_the_game_ends_stays_for_its_time():
    assert play(swing(before=0.8, after=0.95), {"type": "end", "winner": 0})["card"]


def test_the_panel_calls_the_teams_by_name_and_keeps_a_logo_space_for_each():
    panel = (OVERLAY.parent / "panel.html").read_text().split("<script>")[0]

    assert "Team0" not in panel and "Team1" not in panel
    assert panel.count('class="logo" data-team="0"') == panel.count('class="logo" data-team="1"') == 2
