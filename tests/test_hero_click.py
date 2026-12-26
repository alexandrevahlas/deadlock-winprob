"""A click on a hero in the viewer: what the model says the hero adds to its team at 10, 20, 30 and 40
minutes of a level game, and what the twelve heroes give together."""

import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from deadlock_winprob.attribution import HERO_TIMES_S, draft_odds, hero_curves
from deadlock_winprob.model import load
from model_fixtures import even_state
from pages import needs_browser, play
from test_viewer import Api, files, viewer_for, with_pages  # noqa: F401 -- files is a fixture
from test_viewer_dial import NOW_S, feed, more, scene, session, tick
from test_viewer_page import call, needs_node

ROOT = Path(__file__).parents[1]
MODEL = load(ROOT / "models" / "model.json")
HEROES = MODEL.fitted["heroes"]
DRAFT = (HEROES[:6], HEROES[6:12])


def level_game(t_s: int, team0: list[int], team1: list[int]) -> dict:
    """Both teams equal in everything but their heroes."""
    picked = {
        f"hero{slot + 1}_{team}": hero for team, heroes in enumerate((team0, team1)) for slot, hero in enumerate(heroes)
    }
    return {**even_state(t_s), **picked}


# The numbers


@pytest.mark.parametrize("hero", HEROES)
def test_the_points_of_a_hero_are_what_the_model_adds_for_it_in_a_level_game(hero):
    points = dict(hero_curves(MODEL, {}))[str(hero)]

    assert points == pytest.approx([100 * (MODEL.predict(level_game(t_s, [hero], [])) - 0.5) for t_s in HERO_TIMES_S])


def test_the_total_is_what_the_model_says_of_the_twelve_heroes_in_a_level_game():
    amber = draft_odds(MODEL, *DRAFT)

    assert amber == pytest.approx([MODEL.predict(level_game(t_s, *DRAFT)) for t_s in HERO_TIMES_S])
    assert draft_odds(MODEL, *reversed(DRAFT)) == pytest.approx([1 - p for p in amber])


def test_the_page_and_the_model_report_give_the_same_points():
    table = (ROOT / "docs" / "model-report.md").read_text().split("### Hero strength by game time")[1].split("\n## ")[0]
    reported = sorted(
        line.split(" | ")[1:]
        for line in table.replace(" |\n", "\n").splitlines()
        if line.startswith("| ") and "min" not in line
    )

    assert reported == sorted([f"{p:+.1f}" for p in points] for _, points in hero_curves(MODEL, {}))


def test_the_viewer_does_not_load_the_training_libraries():
    loaded = "import sys, deadlock_winprob.viewer; print({'matplotlib', 'lightgbm'} & set(sys.modules))"

    assert (
        subprocess.run([sys.executable, "-c", loaded], capture_output=True, text=True, check=True).stdout.strip()
        == "set()"
    )


# The viewer


NAMES = {hero: f"Hero {hero}" for hero in HEROES}
TEAMS = [[NAMES[hero] for hero in team] for team in DRAFT]


@pytest.fixture
def real(files):  # noqa: F811
    """The viewer's files with the shipped model and a name for each of its heroes."""
    shutil.copy(ROOT / "models" / "model.json", files.model)
    files.heroes.write_text(json.dumps({**NAMES, 9999: "Newcomer"}))
    return files


def told(viewer, *asked: object) -> list[dict]:
    """What a page is told about the heroes it asks for, and that another page hears nothing."""
    answers = []

    async def ask(page, other):
        for teams in asked:
            await page.send("heroes", teams=teams)
        await page.send("home")  # answered after them
        await page.until(lambda: any(m["type"] == "home" for m in page.told))
        await other.read(0.1)
        answers.extend(m for m in page.told if m["type"] == "heroes")
        assert not any(m["type"] == "heroes" for m in other.told)

    with_pages(viewer, ask, pages=2)
    return answers


def test_a_page_is_told_the_points_of_its_twelve_heroes_and_the_total(real):
    (answer,) = told(viewer_for(real, Api()), TEAMS)

    curves = dict(hero_curves(MODEL, NAMES))
    assert answer["teams"] == TEAMS and answer["minutes"] == [10, 20, 30, 40]
    assert answer["points"] == {name: curves[name] for name in TEAMS[0] + TEAMS[1]}
    assert answer["together"] == draft_odds(MODEL, *DRAFT)


@pytest.mark.parametrize("name", ["Newcomer", "Hero 777777"])  # without a name in the list, the roster says its number
def test_a_hero_the_model_does_not_know_has_no_points_and_then_there_is_no_total(real, name):
    (answer,) = told(viewer_for(real, Api()), [TEAMS[0], [name, *TEAMS[1][1:]]])

    assert name not in answer["points"] and len(answer["points"]) == 11
    assert answer["together"] is None


def test_without_a_model_that_can_say_it_nothing_is_told(files):  # noqa: F811
    assert told(viewer_for(files, Api()), TEAMS) == []  # the fixture's model knows no heroes
    files.model.unlink()
    assert told(viewer_for(files, Api()), TEAMS) == []


def test_a_malformed_question_is_ignored(real):
    assert len(told(viewer_for(real, Api()), None, [["Hero 1"]], [1, 2], [[{}], []], TEAMS)) == 1


# The page


AMBER = ["Grey Talon", "Lash", "Warden", "Paradox", "Ivy", "Victor"]
SAPPHIRE = ["Pocket", "Venator", "Graves", "Viscous", "The Doorman", "Haze"]
PLAYERS = [{"team": team, "name": "", "hero": hero} for team, side in enumerate((AMBER, SAPPHIRE)) for hero in side]
POINTS = {hero: [1.0, 1.0, 1.0, 1.0] for hero in AMBER + SAPPHIRE} | {
    "Victor": [4.82, 4.14, 8.39, 8.48],
    "Pocket": [-7.55, -4.52, -0.01, 1.14],
}
ANSWER = {
    "type": "heroes",
    "teams": [AMBER, SAPPHIRE],
    "minutes": [10, 20, 30, 40],
    "points": POINTS,
    "together": [0.651, 0.616, 0.5, 0.42],
}
ROSTER = {"type": "roster", "players": PLAYERS}
GAME = session(tick(NOW_S, 0.5), ROSTER, teams=("", ""))
LOOK = """(() => {
  const box = (e) => { const r = e.getBoundingClientRect(); return { left: r.left, top: r.top, right: r.right, bottom: r.bottom }; };
  const hero = document.getElementById("hero"), open = !!hero && hero.checkVisibility();
  return {
    rows: open ? [...hero.querySelectorAll("tr")].map((r) => [...r.cells].map((c) => c.innerText.replace(/\\s+/g, " ").trim()).filter(Boolean)) : null,
    line: open ? [...hero.querySelectorAll("p")].map((p) => p.innerText) : null,
    bars: open ? [...hero.querySelectorAll(".track")].map((t) => { const [a, b] = [box(t), box(t.firstElementChild)], middle = (a.left + a.right) / 2; return [Math.round(b.left - middle), Math.round(b.right - middle)]; }) : null,
    dimmed: open ? [...hero.querySelectorAll("tr")].map((r) => getComputedStyle(r).opacity < 1) : null,
    box: open ? box(hero) : null, portraits: Object.fromEntries([...document.querySelectorAll(".roster li")].map((li) => [li.querySelector("b").textContent, box(li)])),
    clickable: [...document.querySelectorAll(".roster button:enabled b")].map((b) => b.textContent),
    expanded: [...document.querySelectorAll('.roster [aria-expanded="true"] b')].map((b) => b.textContent),
    cut: open ? [...hero.querySelectorAll("td, th")].filter((c) => c.scrollWidth > c.clientWidth).map((c) => c.innerText) : [],
    width: [document.documentElement.scrollWidth, innerWidth],
    small: open ? [...hero.querySelectorAll("*")].filter((e) => parseFloat(getComputedStyle(e).fontSize) < 12).length : 0,
  };
})()"""


def click(hero: str) -> str:
    return f"[...document.querySelectorAll('.roster button')].find((b) => b.textContent.includes('{hero}')).click()"


def pages(*steps: dict, start: dict = GAME, size: tuple[int, int] = (1440, 1000)) -> list[dict]:
    """What is on screen after each step. The page first draws what it starts with."""
    timed = [{"at": i, **step} for i, step in enumerate(({"at": 0.5}, *steps))]
    return play([{**scene(start, steps=timed, size=size), "look": LOOK}])[0][1:]


def asked(view: dict) -> list:
    return [m["teams"] for m in view["sent"] if m["cmd"] == "heroes"]


@needs_node
def test_points_are_whole_and_have_their_sign():
    assert call(*(("heroText", p) for p in (4.82, -7.55, 0, -0.4, 0.4, 10.449))) == ["+5", "-8", "0", "0", "0", "+10"]


@needs_node
def test_the_total_names_the_team_it_favours():
    names = ["Amber", "Buff Enjoyers"]
    favourites = call(*(("favourite", {"p": p, "names": names}) for p in (0.651, 0.42, 0.5, 0.504)))

    assert favourites == [["Amber", "65%"], ["Buff Enjoyers", "58%"], ["Even", ""], ["Even", ""]]


@needs_browser
def test_nothing_is_asked_or_clickable_before_the_twelve_heroes_are_shown():
    eleven = {**ROSTER, "players": PLAYERS[:11]}
    before, some, full, answered = pages(
        {},
        {"messages": [more(eleven)]},
        {"messages": [more(ROSTER)]},
        {"messages": [ANSWER, more(tick(NOW_S + 1, 0.5))]},
        start=session(tick(NOW_S, 0.5)),
    )

    assert asked(before) == asked(some) == [] and before["clickable"] == some["clickable"] == full["clickable"] == []
    assert asked(full) == asked(answered) == [[AMBER, SAPPHIRE]]  # once
    assert answered["clickable"] == AMBER + SAPPHIRE and answered["rows"] is None


@needs_browser
def test_a_click_shows_the_hero_its_four_numbers_the_total_and_one_line():
    victor, pocket = pages({"messages": [ANSWER], "run": click("Victor")}, {"run": click("Pocket")})

    total = ["Amber 65%", "Amber 62%", "Even", "Sapphire 58%"]
    times = ["10 min", "20 min", "30 min", "40 min"]
    assert victor["rows"] == [["Victor", "All 12 heroes"], *map(list, zip(times, ["+5", "+4", "+8", "+8"], total))]
    assert pocket["rows"] == [["Pocket", "All 12 heroes"], *map(list, zip(times, ["-8", "-5", "0", "+1"], total))]
    assert (
        victor["line"]
        == pocket["line"]
        == ["Points of win probability at equal souls and objectives, from ranked games"]
    )
    assert victor["expanded"] == ["Victor"] and pocket["expanded"] == ["Pocket"]
    assert victor["dimmed"] == [False, False, False, False, True]  # few games last 40 minutes
    assert victor["small"] == pocket["small"] == 0


@needs_browser
def test_bars_go_right_for_help_and_left_for_harm_on_one_scale_for_the_twelve_heroes():
    victor, pocket = pages({"messages": [ANSWER], "run": click("Victor")}, {"run": click("Pocket")})

    assert all(left == 0 and right > 0 for left, right in victor["bars"])
    assert pocket["bars"][0][0] < 0 == pocket["bars"][0][1]
    longest = victor["bars"][3][1]  # the largest of all
    assert math.isclose(-pocket["bars"][0][0], longest * 7.55 / 8.48, abs_tol=1)


@needs_browser
def test_a_hero_the_model_does_not_know_cannot_be_clicked_and_the_others_show_no_total():
    points = {hero: p for hero, p in POINTS.items() if hero != "Haze"}
    haze, victor = pages(
        {"messages": [{**ANSWER, "points": points, "together": None}], "run": click("Haze")}, {"run": click("Victor")}
    )

    assert haze["rows"] is None and haze["clickable"] == AMBER + SAPPHIRE[:-1]
    assert victor["rows"][:2] == [["Victor"], ["10 min", "+5"]]


@needs_browser
@pytest.mark.parametrize(
    "close",
    [
        click("Victor"),
        "document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))",
        "document.getElementById('trend').click()",
    ],
    ids=["the hero again", "Escape", "elsewhere"],
)
def test_the_numbers_close_and_open_again(close):
    views = pages({"messages": [ANSWER], "run": click("Victor")}, {"run": close}, {"run": click("Victor")})

    assert [view["rows"] is not None for view in views] == [True, False, True]
    assert views[1]["expanded"] == []


@needs_browser
def test_the_keyboard_opens_and_closes_the_numbers():
    name_it = (
        "[...document.querySelectorAll('.roster button')].find((b) => b.textContent.includes('Victor')).id = 'victor'"
    )
    opened, closed = pages({"messages": [ANSWER], "run": name_it, "enter": "victor"}, {"enter": "victor"})

    assert opened["expanded"] == ["Victor"] and opened["rows"] is not None
    assert closed["rows"] is None


@needs_browser
def test_the_numbers_stay_open_while_the_match_goes_on_and_close_with_it():
    opened, later, other = pages(
        {"messages": [ANSWER], "run": click("Victor")}, {"messages": [more(tick(NOW_S + 1, 0.6), feed("late", silent_s=11, behind_s=11))]},
        {"messages": [session(tick(NOW_S, 0.5), ROSTER, match_id=2)]},
    )  # fmt: skip

    assert later["rows"] == opened["rows"] is not None
    assert other["rows"] is None and other["clickable"] == []


@needs_browser
def test_the_numbers_close_when_a_team_gets_another_name():
    """They name both teams."""
    opened, renamed = pages(
        {"messages": [ANSWER], "run": click("Victor")}, {"messages": [{"type": "teams", "names": ["Leviathan", ""]}]}
    )

    assert opened["rows"] is not None and renamed["rows"] is None


@needs_browser
def test_an_answer_about_the_match_shown_before_is_ignored():
    late, right = pages({"messages": [{**ANSWER, "teams": [SAPPHIRE, AMBER]}]}, {"messages": [ANSWER]})

    assert late["clickable"] == [] and len(right["clickable"]) == 12


@needs_browser
@pytest.mark.parametrize("size", [(1440, 1000), (900, 1000), (390, 844)])
@pytest.mark.parametrize("hero", ["Grey Talon", "Haze"])
@pytest.mark.parametrize(
    "teams", [("", ""), ("Leviathan", "WWWWWWWWWWWW WWWWWWWWWWW")], ids=["short names", "long names"]
)
def test_the_numbers_hang_under_their_hero_inside_the_page(hero, size, teams):
    (view,) = pages(
        {"messages": [ANSWER], "run": click(hero)}, start=session(tick(NOW_S, 0.5), ROSTER, teams=teams), size=size
    )
    box, portrait = view["box"], view["portraits"][hero]

    assert box["left"] >= 0 and box["right"] <= size[0] and view["width"][0] <= size[0]
    assert box["left"] < (portrait["left"] + portrait["right"]) / 2 < box["right"]
    assert 0 <= box["top"] - portrait["bottom"] < 30
    assert view["cut"] == []  # a long name is shortened, never the % after it
