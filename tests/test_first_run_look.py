"""The problems on the start page before a match, each with one button, in a real browser."""

from functools import cache

import pytest

from dial_fixtures import settings
from pages import needs_browser, play
from test_panel_page import scene
from test_start_look import LIVE, WIDTHS, page
from test_start_pages import click
from test_viewer_dial import scene as viewer_scene

pytestmark = needs_browser


def needs(*lines):
    return {
        "type": "setup",
        "lines": [{"id": name, "text": text, "button": button, "link": link} for name, text, button, link in lines],
    }


DOCKER = ("docker", "Docker is not running", "Start Docker", "")
GET_DOCKER = (
    "docker",
    "Docker is not installed",
    "Get Docker Desktop",
    "https://www.docker.com/products/docker-desktop/",
)
FEED = ("feed", "The live feed is not installed", "Install", "")
BUSY = ("feed", "Installing the live feed, about 5 min: 2 min so far", "", "")
FAILED = ("feed", "The live feed was not installed: " + "https://a-long-address.example/" + "x" * 160, "Install", "")
RESULTS = ("results", "The past results are 5 days old", "Download", "")
UPDATE = ("update", "A new version is ready", "Update", "")
GONE = "window.kept = document.body; const old = overlaySocket; old.onclose()"  # then it connects again a second or two later
PAGES = ("start.html", "panel.html", "overlay.html", "index.html")
KEPT = "({kept: !!window.kept?.isConnected})"


def back(name, updated):
    """The program is stopped and started again with a page left open, twice, the second time maybe with newer files."""
    first, later = {"type": "pages", "version": "old"}, {"type": "pages", "version": "new" if updated else "old"}
    more = [settings()] if name in ("panel.html", "overlay.html") else []
    gone, again = {"run": GONE}, "overlaySocket.onopen?.()"
    steps = [
        {"at": 1, "messages": [first]},
        {"at": 2, **gone},
        {"at": 5, "run": again},
        {"at": 5.5, "messages": [first, *more]},
        {"at": 6, **gone},
        {"at": 9, "run": again},
        {"at": 9.5, "messages": [later]},
        {"at": 10},
    ]
    made = viewer_scene(steps=steps) if name == "index.html" else scene(page=name, steps=steps)
    return {**made, "look": KEPT}


SCENES = {
    **{f"at {width}": page([needs(DOCKER, FAILED, RESULTS, UPDATE)], size=(width, 900)) for width in WIDTHS},
    "all is well": page([needs()]),
    "pressed": page(
        [needs(FEED, RESULTS)], click("setup-feed"), [needs(BUSY, RESULTS)], click("setup-results"), [needs()]
    ),
    "no docker": page([needs(GET_DOCKER)]),
    "in a match": page([needs(DOCKER)], click("setup-docker"), match=LIVE),
    "a name that looks like a page": page([needs(("feed", "Not installed: <b>bold</b>", "Install", ""))]),
    **{f"{name}, {'updated' if new else 'only restarted'}": back(name, new) for name in PAGES for new in (True, False)},
}


@cache
def shown():
    return dict(zip(SCENES, play(list(SCENES.values()))))


def views(name):
    return shown()[name]


def test_nothing_shows_when_all_is_well():
    before = views("all is well")[0]

    assert "docker" not in before["page"].lower() and not [
        name for name in before["controls"] if name.startswith("setup-")
    ]


def test_each_problem_has_its_line_and_its_button():
    listed, pressed, busy, both, gone = views("pressed")

    assert "The live feed is not installed" in listed["page"] and listed["controls"]["setup-feed"]["text"] == "Install"
    assert pressed["sent"] == [{"cmd": "setup", "value": "feed"}]
    assert "2 min so far" in busy["page"] and "setup-feed" not in busy["controls"]
    assert both["sent"][-1] == {"cmd": "setup", "value": "results"}
    assert "live feed" not in gone["page"] and "setup-results" not in gone["controls"]


def test_docker_is_a_link_when_it_is_missing():
    seen = views("no docker")[0]

    assert (
        seen["controls"]["setup-docker"]["href"] == GET_DOCKER[3]
        and seen["controls"]["setup-docker"]["text"] == "Get Docker Desktop"
    )


def test_docker_can_be_started_during_a_match():
    assert views("in a match")[-1]["sent"] == [{"cmd": "setup", "value": "docker"}]


def test_a_reason_is_text_and_not_a_page():
    assert "<b>bold</b>" in views("a name that looks like a page")[0]["page"]


@pytest.mark.parametrize("name", PAGES)
def test_a_page_loads_its_new_files_once_the_program_is_back_after_an_update(name):
    """window.kept is lost with the old page. Without new files it stays. The overlay in OBS is never reloaded by hand."""
    kept = [seen["kept"] for seen in views(f"{name}, updated")]
    assert kept[3:6] == [True] * 3 and not kept[-1]  # not after the first restart, only once the version is another
    assert views(f"{name}, only restarted")[-1]["kept"]


@pytest.mark.parametrize("width", WIDTHS)
def test_the_lines_fit_at_every_width(width):
    seen = views(f"at {width}")[0]

    assert seen["width"][0] <= seen["width"][1] and seen["cut"] == [] and seen["small"] == []
