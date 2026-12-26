"""The live odds on stream, as one line or as a small dial: what they show, and where, in a real browser."""

from functools import cache
from itertools import product

import pytest

from dial_fixtures import NAMES, settings
from pages import needs_browser, play
from test_dial_page import LONG, MINIMAP_TOP, ONE_WORD
from test_panel_page import NOW_S, tick
from test_start_look import MARKED, ON

pytestmark = needs_browser

# Measured on the Night Shift broadcast, shifts 66 and 68, at 1920x1080.
PRIZE_POOL_BOTTOM = 168
KILLS_TOP = 215
FIRST_HERO_LEFT = 340
ALERTS_BOTTOM = 240  # a new subscriber, top right
EMBLEMS = ["hidden_king_emblem.png", "archmother_emblem.png"]
LOGOS = ["leviathan.webp", "buff_enjoyers.png"]

LOOK = """(() => {
    const odds = document.getElementById("odds"), all = (name) => [...odds.querySelectorAll(name)];
    const box = (e) => { const r = e.getBoundingClientRect(); return {left: r.left, top: r.top, right: r.right, bottom: r.bottom}; };
    const ink = (e) => { const range = document.createRange(); range.selectNodeContents(e); return box(range); };
    if (!odds.checkVisibility()) return {shown: false};
    const same = window.kept === odds.querySelector("img");
    window.kept = odds.querySelector("img");
    return {
        shown: true, same, box: box(odds), title: all(".title").map((e) => ({text: e.innerText, box: box(e)}))[0], text: odds.innerText.replace(/\\s+/g, " ").trim(),
        names: all(".name").map((e) => ({text: e.innerText, box: box(e), ink: ink(e), size: parseFloat(getComputedStyle(e).fontSize), color: getComputedStyle(e).color})),
        pct: all(".pct").map((e) => ({text: e.textContent, ink: ink(e), size: parseFloat(getComputedStyle(e).fontSize)})),
        logos: all(".logo").map((e) => ({box: box(e), files: [...e.querySelectorAll("img.ready")].map((i) => i.src.split("/").pop())})),
        dial: all(".dial").map((e) => parseFloat(getComputedStyle(e).getPropertyValue("--after")) / 180), share: getComputedStyle(odds).getPropertyValue("--share"),
        card: document.getElementById("card").classList.contains("shown"),
    };
})()"""


def scene(*messages, steps=({"at": 1},), missing=(), **changes):
    return {
        "page": "overlay.html",
        "look": LOOK,
        "settings": settings(**changes),
        "messages": messages,
        "steps": list(steps),
        "missing": list(missing),
    }


NOW = tick(NOW_S, 0.59)
KINDS = {
    "logos": lambda display: scene(NOW, display=display),
    "no logos": lambda display: scene(NOW, display=display, team_names=["Amber", "Sapphire"], team_logos=["", ""]),
    "one logo": lambda display: scene(NOW, display=display, team_logos=["", LOGOS[1]]),
    "logo does not load": lambda display: scene(NOW, display=display, missing=[LOGOS[0]]),
    "no pictures at all": lambda display: scene(NOW, display=display, team_logos=["", ""], icons={}),
    "long names": lambda display: scene(NOW, display=display, team_names=list(LONG)),
    "one-word names": lambda display: scene(NOW, display=display, team_names=list(ONE_WORD)),
    "seconds": lambda display: scene(
        NOW,
        display=display,
        steps=[
            {"at": 1},
            {"at": 2, "messages": [tick(NOW_S + 1, 0.04)]},
            {"at": 3, "messages": [tick(NOW_S + 2, 0.997)]},
        ],
    ),
    "other teams": lambda display: scene(
        NOW,
        display=display,
        steps=[
            {"at": 1},
            {"at": 2, "messages": [settings(display=display, team_names=list(NAMES[::-1]), team_logos=LOGOS[::-1])]},
        ],
    ),
    "test card": lambda display: scene(ON, NOW, display=display),
    "recorded match": lambda display: scene(
        {**NOW, **MARKED}, display=display, steps=[{"at": 1}, {"at": 2, "messages": [tick(NOW_S + 1, 0.6)]}]
    ),
}
SCENES = {(kind, display): make(display) for (kind, make), display in product(KINDS.items(), ["odds", "dial"])}
SCENES["switched"] = scene(
    NOW,
    display="odds",
    steps=[
        {"at": 1},
        {"at": 2, "messages": [settings(display="dial")]},
        {"at": 3, "messages": [settings(display="odds")]},
        {"at": 4, "messages": [settings()]},
    ],
)
SCENES["left"] = scene(NOW, display="dial", card_side="left", card_edge_px=30, card_bottom_px=595)

both = pytest.mark.parametrize("display", ["odds", "dial"])
NAMED = ["logos", "no logos", "one logo", "no pictures at all", "long names", "one-word names"]


@cache
def played():
    return dict(zip(SCENES, play(list(SCENES.values()))))


def inside(inner, outer, slack=0.5):
    return (
        outer["left"] - slack <= inner["left"]
        and inner["right"] <= outer["right"] + slack
        and outer["top"] - slack <= inner["top"]
        and inner["bottom"] <= outer["bottom"] + slack
    )


def apart(a, b):
    """A line of text is a few pixels higher than its letters."""
    return (
        a["right"] <= b["left"] or b["right"] <= a["left"] or a["bottom"] <= b["top"] + 3 or b["bottom"] <= a["top"] + 3
    )


@both
def test_both_teams_have_their_logo_name_and_percent_each_on_its_side(display):
    [seen] = played()["logos", display]

    assert [name["text"].upper() for name in seen["names"]] == [name.upper() for name in NAMES]
    assert [pct["text"] for pct in seen["pct"]] == ["59%", "41%"]
    assert sorted((logo["box"]["left"], logo["files"]) for logo in seen["logos"]) == [
        (logo["box"]["left"], [file]) for logo, file in zip(seen["logos"], LOGOS)
    ]
    for amber, sapphire in (seen["names"], seen["pct"]):
        assert (amber.get("box") or amber["ink"])["right"] <= (sapphire.get("box") or sapphire["ink"])["left"]


@both
def test_it_says_what_the_percents_are(display):
    assert played()["logos", display][0]["title"]["text"].upper() == "WIN PROBABILITY"


@both
@pytest.mark.parametrize(
    ("kind", "files"),
    [("no logos", EMBLEMS), ("one logo", [EMBLEMS[0], LOGOS[1]]), ("logo does not load", [EMBLEMS[0], LOGOS[1]])],
)
def test_a_team_without_a_logo_has_the_emblem_of_its_side(display, kind, files):
    [seen] = played()[kind, display]

    assert [logo["files"] for logo in seen["logos"]] == [[file] for file in files]


@both
@pytest.mark.parametrize("kind", NAMED)
def test_everything_fits_in_it_and_nothing_overlaps(display, kind):
    [seen] = played()[kind, display]
    parts = (
        [name["ink"] for name in seen["names"]]
        + [pct["ink"] for pct in seen["pct"]]
        + [logo["box"] for logo in seen["logos"]]
    )

    capitals = [
        text["ink"] | {"top": text["ink"]["top"] + 0.3 * text["size"]} for text in seen["names"] + seen["pct"]
    ]  # where the letters begin
    title = seen["title"]["box"]
    assert all(
        part["top"] >= title["bottom"] or part["right"] <= title["left"] or part["left"] >= title["right"]
        for part in capitals
    )
    assert all(inside(name["ink"], name["box"], slack=2) for name in seen["names"])
    assert all(inside(part, seen["box"]) for part in parts)
    assert all(apart(a, b) for i, a in enumerate(parts) for b in parts[:i])


def test_the_line_is_between_the_prize_pool_and_the_kills():
    [seen] = played()["logos", "odds"]

    assert PRIZE_POOL_BOTTOM <= seen["title"]["box"]["top"] < seen["box"]["top"] and seen["box"]["bottom"] < KILLS_TOP
    assert 0 < seen["box"]["left"] and seen["box"]["right"] <= FIRST_HERO_LEFT


def test_the_small_dial_is_between_the_alerts_and_the_minimap():
    [seen] = played()["logos", "dial"]

    assert ALERTS_BOTTOM < seen["box"]["top"] and seen["box"]["bottom"] < MINIMAP_TOP


def test_the_small_dial_moves_with_the_place_of_the_cards():
    [seen] = played()["left"]

    assert seen["box"]["left"] == 30 + 90 and seen["box"]["bottom"] == 1080 - 595


@both
def test_every_second_changes_the_odds_and_loads_no_logo_again(display):
    first, second, third = played()["seconds", display]

    assert [[pct["text"] for pct in seen["pct"]] for seen in (first, second, third)] == [
        ["59%", "41%"],
        ["4%", "96%"],
        ["99%", "1%"],
    ]
    assert [float(seen["share"].rstrip("%")) for seen in (first, second, third)] == pytest.approx([59, 4, 99.7])
    assert second["same"] and third["same"]
    if display == "dial":
        assert [seen["dial"][0] for seen in (first, second, third)] == pytest.approx([0.59, 0.04, 0.997])


@both
def test_other_teams_show_at_once(display):
    _, seen = played()["other teams", display]

    assert [name["text"].upper() for name in seen["names"]] == [name.upper() for name in NAMES[::-1]]
    assert [logo["files"] for logo in seen["logos"]] == [[file] for file in LOGOS[::-1]]


def test_the_caster_can_switch_between_the_two_and_the_cards():
    line, dial, line_again, cards = played()["switched"]

    assert (line["dial"], line_again["dial"]) == ([], []) and dial["dial"] == [pytest.approx(0.59)]
    assert line["box"] == line_again["box"] != dial["box"]
    assert not cards["shown"]


@both
def test_the_live_odds_leave_the_test_card_alone(display):
    assert not played()["test card", display][0]["shown"]


@both
def test_the_odds_of_a_recorded_match_say_test_and_real_ones_do_not(display):
    recorded, real = played()["recorded match", display]

    assert "TEST" in recorded["text"] and "TEST" not in real["text"]
