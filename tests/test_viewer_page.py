"""The viewer page's own logic, run with node: percentages, clock, what an event is called."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from deadlock_winprob.swings import BUILDING_CAUSES

TESTS = Path(__file__).parent
PAGE = TESTS.parent / "frontend" / "viewer"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")


def call(*calls: tuple) -> list:
    run = subprocess.run([NODE, TESTS / "viewer_page.mjs", PAGE / "chart.js"], input=json.dumps(calls), capture_output=True, text=True, check=True)
    return json.loads(run.stdout)


@needs_node
def test_both_sides_add_up_to_100_and_never_reach_it():
    assert call(("percents", 0.724), ("percents", 0.5), ("percents", 0.999), ("percents", 0)) == [[72, 28], [50, 50], [99, 1], [1, 99]]
    assert call(("percents", 0.125), ("percents", 0.375)) == [[12, 88], [38, 62]]  # as the dial and the server do


@needs_node
def test_every_kind_of_event_is_named_in_words():
    events = [{"what": "kill", "count": 1}, {"what": "kill", "count": 3}, {"what": "Mid Boss kill", "count": 1}, {"what": "Mid Boss claim", "count": 1}]
    assert call(*(("eventAction", e) for e in events)) == ["got a kill", "got 3 kills", "killed the Mid Boss", "claimed the Rejuvenator"]
    one = call(*(("eventAction", {"what": cause, "count": 1}) for cause in BUILDING_CAUSES.values()))
    assert one == ["destroyed a Guardian", "destroyed a Walker", "destroyed a Base Guardian", "destroyed a Shrine", "brought the Patron down a phase"]
    assert call(("eventAction", {"what": "Base Guardians", "count": 2}), ("clock", 2537)) == ["destroyed 2 Base Guardians", "42:17"]


@needs_node
def test_a_delay_with_nothing_to_show_says_so_without_telling_if_the_match_is_on():
    text = "Nothing to show yet: the spoiler delay is 600 seconds, or the broadcast has not started."
    assert call(("delayedText", 600)) == [text]
    script = (PAGE / "app.js").read_text()
    waiting = script[script.index("function waitingText") : script.index("function drawMatch")]
    assert waiting.index('delay > 0 && ["connecting", "live"].includes(state)') < waiting.index("Waiting for the broadcast")
    assert 'delay > 0 ? "" : "Connecting"' in script


@needs_node
def test_the_change_over_the_last_minute_never_spans_the_night_shift_odds_coming_on():
    ticks = [{"t": t, "p": 0.6 if t < 300 else 0.8, "nightShift": t >= 300} for t in range(200, 340)]
    assert call(("minuteAgo", ticks), ("minuteAgo", ticks[:90])) == [None, ticks[29]]
    assert call(("minuteAgo", [*ticks, {"t": 360, "p": 0.8, "nightShift": True}])) == [ticks[100]]


@needs_node
def test_the_page_says_why_the_night_shift_odds_are_off():
    ruled_out, on, waiting = call(*(("nightShiftNote", state) for state in ({"on": False, "notPrivate": True}, {"on": True, "notPrivate": False}, {"on": False})))
    assert ruled_out == "Night Shift odds stay off: this match is not a private lobby."
    assert on.startswith("Night Shift odds are on")
    assert waiting.startswith("Night Shift odds are waiting")


@needs_node
def test_the_less_calibrated_note_goes_only_while_the_night_shift_odds_are_on():
    matches = [{"mode": None, "nightShift": True}, {"mode": None, "nightShift": False}, {"mode": None, "nightShift": None}, {"mode": "Unranked", "nightShift": None}, {"mode": "Ranked", "nightShift": None}]
    assert call(*(("lessCalibrated", m) for m in matches)) == [False, True, True, True, False]


@needs_node
@pytest.mark.parametrize("script", ["app.js", "chart.js"])
def test_the_scripts_parse(script):
    subprocess.run([NODE, "--check", PAGE / script], check=True, capture_output=True)


def test_text_from_the_feed_is_never_read_as_html():
    for script in ("app.js", "chart.js"):
        assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", (PAGE / script).read_text())


def test_an_empty_spoiler_delay_cannot_be_sent_as_zero():
    # Number("") is 0, which would show everything held back.
    field = re.search(r'<input id="delay"[^>]*>', (PAGE / "index.html").read_text()).group()
    assert " required" in field and 'min="0"' in field


def test_a_delay_typed_without_pressing_set_is_sent_before_the_match_is_opened():
    script = (PAGE / "app.js").read_text()
    follow = script[script.index('$("open-form").addEventListener') : script.index("const sendDelay")]
    assert follow.index("reportValidity()") < follow.index("sendDelay();") < follow.index('send("open"')


def test_the_pages_use_the_night_shift_flag_of_each_second():
    app, panel = (PAGE / "app.js").read_text(), (PAGE.parent / "panel.html").read_text()
    assert "p: m.p_team0, nightShift: m.pregame === true })" in app
    assert "const before = minuteAgo(ticks);" in app
    assert "match.ratings = m.applied;" in app and "match.notPrivate = m.public === true;" in app
    assert "if (header.ratings) notes.push(nightShiftNote({ on: ratings, notPrivate: match.notPrivate }));" in app
    assert "lessCalibrated({ mode: header.mode, nightShift: ratings })" in app and "const { header, ratings, rejuv } = match;" in app
    assert 'message.pregame ? "Night Shift odds on" : "Night Shift odds off"' in panel
