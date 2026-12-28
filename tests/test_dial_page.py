"""The card as a viewer sees it: the overlay page in a real Chrome at 1920x1080, on a clock the test moves."""

import base64
import io
import json
import math
import os
import re
import shutil
import subprocess
from functools import cache
from pathlib import Path

import matplotlib.image
import pytest
from dial_fixtures import START_S, message, mid_boss, mirrored, settings

from deadlock_winprob.delivery import load_stream_settings

TESTS = Path(__file__).parent
FRONTEND = TESTS.parent / "frontend"
NODE = shutil.which("node")
MINIMAP_TOP = 635  # the rim of the minimap in the Night Shift broadcast, measured on shift 66
SPECTATING_BOTTOM = 112
FINAL_S = 2.5
AT = [0.1, 0.7, FINAL_S, 7.9]
COUNTING = [0.9, 1.2, 1.5, 1.6, 1.7, 1.8, 1.9, 2.1, FINAL_S]
GLIDING = [0.02, 0.1, 0.2, 0.4, 1.0, 7.9, 8.2, 8.4, 8.6]
AMBER, SAPPHIRE, WHITE = "amber", "sapphire", "white"


def find_chrome() -> str | None:
    playwright = Path.home() / "Library/Caches/ms-playwright"
    places = [os.environ.get("CHROME"), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
    places += [r"C:\Program Files\Google\Chrome\Application\chrome.exe"]
    places += [shutil.which(name) for name in ("google-chrome", "chromium", "chromium-browser")]
    places += [str(p) for p in sorted(playwright.glob("chromium_headless_shell-*/*/chrome-headless-shell"))]
    return next((p for p in places if p and Path(p).exists()), None)


CHROME = find_chrome()
pytestmark = pytest.mark.skipif(NODE is None or CHROME is None, reason="needs node and Chrome (set CHROME to its path)")

LONG = ("Wandering Night Watchmen", "Interdimensional Rejects")  # 24 characters
ONE_WORD = ("Counterintelligenceguild", "Interdimensionalrejects1")  # 24 too
WALKER = {"walkers_0": 1}
WIDE = '<svg xmlns="http://www.w3.org/2000/svg" width="200" height="100"><rect x="110" y="10" width="80" height="80"/></svg>'
RIFT = {"appeared_s": START_S - 30, "secured_s": START_S + 2, "secured_by": 0, "souls": [2800, 0]}


def recap(before: float, after: float, pickups: list[int], last: int, **more) -> dict:
    return message(
        before, after, trigger="Rejuv push", team=last, mid_bosses=[mid_boss(pickups, claimed_by=last)], **more
    )


def scene(
    *messages: dict,
    at: list[float] = AT,
    frame_ms: float | None = None,
    missing: tuple[str, ...] = (),
    shot: bool = False,
    files: dict | None = None,
    blank: bool = False,
    undecoded: bool = False,
    undecodable: bool = False,
    **changes,
) -> dict:
    scene = {"settings": settings(**changes), "messages": messages, "at": at, "missing": missing, "shot": shot}
    return {
        **scene,
        "frame_ms": frame_ms,
        "files": files or {},
        "blank": blank,
        "undecoded": undecoded,
        "undecodable": undecodable,
    }


def then(late: dict, at: float, looks: list[float]) -> list[dict]:
    """A card that comes at this second, and when to look."""
    return [{"at": at}, *({"at": look, "messages": [] if k else [late]} for k, look in enumerate(looks))]


GUARDIAN = message(0.40, 0.55, {"barrack_bosses_0": 1})
PATRON = message(0.80, 0.95, {"patrons_0": 1}, trigger="Patron", team=0)
OTHER_PATRON = message(0.95, 0.80, {"patrons_1": 1}, trigger="Patron", team=1)
SCENES = {
    "lead": scene(message(0.787, 0.378, lead=True), shot=True),
    "lead amber": scene(message(0.213, 0.622, lead=True), shot=True),
    "94 to 99": scene(message(0.94, 0.99, {"patrons_0": 1}), shot=True),
    "94 to 99 sapphire": scene(message(0.06, 0.01, {"patrons_1": 1}), shot=True),
    "walker": scene(message(0.322, 0.562, WALKER), shot=True),
    "walker sapphire": scene(message(mirrored(0.322), mirrored(0.562), {"walkers_1": 1})),
    "guardian": scene(message(0.40, 0.55, {"barrack_bosses_0": 1})),
    "two shrines amber": scene(message(0.60, 0.80, {"shrines_0": 2})),
    "two shrines sapphire": scene(message(0.40, 0.20, {"shrines_1": 2})),
    "shrines of both, amber": scene(message(0.40, 0.70, {"shrines_0": 1, "shrines_1": 1})),
    "shrines of both, sapphire": scene(message(0.60, 0.30, {"shrines_0": 2, "shrines_1": 1})),
    "patron amber": scene(message(0.80, 0.95, {"patrons_0": 1})),
    "patron sapphire": scene(message(0.20, 0.05, {"patrons_1": 1})),
    "patron and shrines": scene(message(0.20, 0.05, {"patrons_1": 1, "shrines_1": 2})),
    "mid boss": scene(
        message(
            0.445,
            0.337,
            {"mid_boss_claims_1": 1},
            trigger="Mid Boss",
            team=1,
            kills=(0, 0),
            mid_bosses=[mid_boss([0, 3], 1, 1, START_S)],
        )
    ),
    "stolen": scene(
        message(
            0.445,
            0.337,
            {"mid_boss_claims_1": 1},
            trigger="Mid Boss",
            team=1,
            mid_bosses=[mid_boss([1, 2], 0, 1, START_S)],
        )
    ),
    "recap": scene(recap(0.572, 0.901, [3, 0], 0)),
    "recap, the other team gained": scene(recap(0.527, 0.70, [0, 3], 1)),
    "split recap": scene(recap(0.231, 0.672, [2, 1], 1), shot=True),
    "flat recap": scene(recap(0.52, 0.55, [3, 0], 0), shot=True),
    "rift": scene(message(0.50, 0.58, trigger="Rift", team=0, rifts=[RIFT])),
    "lead with a rift": scene(message(0.26, 0.58, lead=True, rifts=[RIFT]), shot=True),
    "comeback with a rift, long names": scene(
        message(0.11, 0.49, trigger="Comeback", team=0, rifts=[RIFT], names=LONG), team_names=list(LONG)
    ),
    "end of lanes": scene(message(0.50, 0.802, trigger="End of lanes", team=0), shot=True),
    "same printed percent": scene({**message(0.602, 0.604, WALKER), "flat": False}, shot=True),
    "no logos": scene(message(0.787, 0.378, lead=True), team_logos=["", ""]),
    "no logos, amber": scene(message(0.213, 0.622, lead=True), team_logos=["", ""]),
    "wins the fight": scene(message(0.25, 0.12, trigger="Wins the fight", team=1)),
    "holds the base": scene(message(0.06, 0.20, trigger="Holds the base", team=0), shot=True),
    "comeback": scene(message(0.11, 0.49, trigger="Comeback", team=0)),
    "one logo": scene(message(0.787, 0.378, lead=True), team_logos=["leviathan.webp", ""]),
    "long names": scene(message(0.787, 0.378, lead=True, names=LONG), team_names=list(LONG)),
    "long names, no logos": scene(
        message(0.787, 0.378, lead=True, names=LONG), team_names=list(LONG), team_logos=["", ""]
    ),
    "pictures drawn as nothing": scene(message(0.50, 0.58, trigger="Rift", team=0, rifts=[RIFT]), blank=True),
    "pictures not ready": scene(message(0.322, 0.562, WALKER), undecoded=True),
    "decoding fails": scene(message(0.322, 0.562, WALKER), undecodable=True),
    "one-word names": scene(message(0.322, 0.562, WALKER, names=ONE_WORD), team_names=list(ONE_WORD)),
    "one-word names, no logos": scene(
        message(0.787, 0.378, lead=True, names=ONE_WORD), team_names=list(ONE_WORD), team_logos=["", ""]
    ),
    "long name with the buff": scene(recap(0.572, 0.901, [0, 3], 1, names=LONG), team_names=list(LONG)),
    "no picture": scene(message(0.322, 0.562, WALKER), icons={}),
    "picture does not load": scene(
        message(0.322, 0.562, WALKER), missing=(load_stream_settings().icons["Walker Down"],)
    ),
    "logo does not load": scene(message(0.787, 0.378, lead=True), missing=("buff_enjoyers.png",)),
    "wide logo": scene(
        message(0.787, 0.378, lead=True), team_logos=["leviathan.webp", "wide.svg"], files={"wide.svg": WIDE}
    ),
    "large logo": scene(
        message(0.787, 0.378, lead=True),
        team_logos=["leviathan.webp", "large.svg"],
        files={
            "large.svg": WIDE.replace('width="200" height="100"', 'width="4000" height="2000" viewBox="0 0 200 100"', 1)
        },
    ),
    "widest letters": scene(
        message(0.787, 0.378, lead=True, names=("M" * 24, "W" * 24)), team_names=["M" * 24, "W" * 24]
    ),
    "no kills": scene(message(0.322, 0.562, WALKER, kills=(0, 0))),
    "unknown totals": scene(message(0.322, 0.562, WALKER, totals=False)),
    "left": scene(message(0.322, 0.562, WALKER), card_side="left", card_edge_px=40, card_bottom_px=300),
    "counting": scene(message(0.787, 0.378, lead=True), at=COUNTING),
    "counting to amber": scene(message(0.055, 0.995, WALKER), at=COUNTING),
    "slow computer": scene(message(0.787, 0.378, lead=True), at=[*COUNTING, 3.2], frame_ms=350),
    "frozen computer": scene(message(0.787, 0.378, lead=True), at=[1.6, 5.0], frame_ms=3000),
    "not drawn at first": scene(message(0.787, 0.378, lead=True), at=[7.0, 7.9], frame_ms=7000),
    "gliding": scene(message(0.322, 0.562, WALKER), at=GLIDING),
    "gliding on the left": scene(message(0.322, 0.562, WALKER), at=GLIDING, card_side="left", card_edge_px=40),
    "two at once": scene(
        message(0.322, 0.562, WALKER),
        {**message(0.50, 0.35, {"shrines_1": 1}), "id": "second"},
        at=[3, 7.9, 8.2, 11.5, 17.5],
    ),
    "odds line": scene(message(0.322, 0.562, WALKER), display="odds"),
    "patron during a card": scene(message(0.322, 0.562, WALKER), GUARDIAN)
    | {"steps": then(PATRON, 3, [3.02, 3.1, 3.3, 3.45, 3.52, 3.7, 4.5, 11.4, 11.8, 12.5, 19.9, 20.6])},
    "patron as a card glides in": scene(message(0.322, 0.562, WALKER))
    | {"steps": then(PATRON, 0.2, [0.217, 0.3, 0.5, 0.68, 0.72, 1.7])},
    "patron as a card leaves": scene(message(0.322, 0.562, WALKER), GUARDIAN)
    | {"steps": then(PATRON, 8.2, [8.22, 8.4, 8.6, 9.5, 16.4, 18])},
    "card after the odds line": scene(message(0.322, 0.562, WALKER))
    | {
        "steps": [
            {"at": 1},
            {"at": 2, "messages": [settings(display="odds")]},
            {"at": 3, "messages": [settings()]},
            *then(PATRON, 3, [3.1, 10.9, 11.7])[1:],
        ]
    },
    "patron during a patron": scene(PATRON, GUARDIAN) | {"steps": then(OTHER_PATRON, 3, [3.1, 7.9, 11.5, 18])},
}


@cache
def browser_run() -> subprocess.CompletedProcess:
    scenes = json.dumps(list(SCENES.values()))
    return subprocess.run(
        [NODE, TESTS / "browser.mjs", CHROME, FRONTEND], input=scenes, capture_output=True, text=True, timeout=300
    )


@cache
def played() -> dict[str, list[dict]]:
    run = browser_run()
    assert run.returncode == 0, run.stderr
    return dict(zip(SCENES, json.loads(run.stdout)))


def view(name: str, at: float = FINAL_S) -> dict:
    return played()[name][SCENES[name]["at"].index(at)]


CARDS = [
    name
    for name in SCENES
    if name
    not in (
        "two at once",
        "odds line",
        "pictures not ready",
        "wide logo",
        "large logo",
        "widest letters",
        "counting",
        "counting to amber",
        "slow computer",
        "frozen computer",
        "not drawn at first",
        "gliding",
        "gliding on the left",
    )
    and "steps" not in SCENES[name]
]


def hue(color) -> str:
    """The name of a colour, from "rgb(…)" or the first three numbers of a pixel."""
    r, g, b = (float(n) / 255 for n in re.findall(r"[\d.]+", color)[:3]) if isinstance(color, str) else color[:3]
    if min(r, g, b) > 0.8:
        return WHITE
    return AMBER if r > b else SAPPHIRE


# The title, the event and its time


@pytest.mark.parametrize("name", CARDS)
def test_every_card_is_titled_win_probability_from_the_first_frame_to_the_last(name):
    for seen in played()[name]:
        assert seen["shown"]
        assert seen["title"]["text"].lower() == "win probability"
        assert seen["title"]["box"]["top"] < seen["event"]["box"]["top"] < seen["band"]["top"]


@pytest.mark.parametrize(
    ("name", "what"),
    [
        ("walker", "Walker Down"), ("two shrines amber", "2 Shrines Down"), ("shrines of both, amber", "Shrine Down"),
        ("shrines of both, sapphire", "Shrine Down"), ("patron and shrines", "Patron Down"), ("stolen", "Mid Boss Stolen"), ("recap", "Rejuvenator Buff Recap"),
        ("rift", "Unstable Rift"), ("end of lanes", "End of Lanes"), ("lead", "Takes the Lead"),
    ],
)  # fmt: skip
def test_the_event_stands_under_the_title(name, what):
    assert view(name)["what"]["text"] == what


@pytest.mark.parametrize(
    ("name", "team", "color"),
    [("lead", "Buff Enjoyers", SAPPHIRE), ("lead amber", "Leviathan", AMBER), ("long names", LONG[1], SAPPHIRE)],
)
def test_a_lead_card_has_the_teams_name_in_its_colour_on_a_line_above(name, team, color):
    seen = view(name)

    assert (seen["lead"]["text"], hue(seen["lead"]["color"])) == (team, color)
    assert seen["lead"]["box"]["bottom"] <= seen["what"]["box"]["top"] + 1
    assert view("walker")["lead"] is None


# Both %, the band and what moved


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("lead", ["38%", "62%"]),
        ("lead amber", ["62%", "38%"]),
        ("94 to 99", ["99%", "1%"]),
        ("94 to 99 sapphire", ["1%", "99%"]),
        ("end of lanes", ["80%", "20%"]),
    ],
)
def test_both_percents_are_white_and_final_from_2_5_seconds_to_the_end(name, expected):
    for at in (FINAL_S, 7.9):
        assert [p["text"] for p in view(name, at)["pct"]] == expected
        assert [hue(p["color"]) for p in view(name, at)["pct"]] == [WHITE, WHITE]
    assert all(p["text"] for p in view(name, 0.1)["pct"])


@pytest.mark.parametrize("name", [name for name, played_scene in SCENES.items() if played_scene["shot"]])
def test_the_picture_at_2_5_seconds_is_the_one_that_stays(name):
    assert view(name, FINAL_S)["png"] == view(name, 7.9)["png"] != view(name, 0.1)["png"]


def band_at(name: str, share: float, at: float = FINAL_S):
    """The pixel in the middle of the band, at this share of the way from the left end to the right."""
    seen = view(name, at)
    picture = matplotlib.image.imread(io.BytesIO(base64.b64decode(seen["png"])))
    band, centre = seen["band"], seen["centre"]
    radius = (band["right"] - band["left"] + centre["right"] - centre["left"]) / 4
    x = (band["left"] + band["right"]) / 2 - radius * math.cos(math.pi * share)
    return picture[round(band["bottom"] - radius * math.sin(math.pi * share)), round(x)]


@pytest.mark.parametrize(
    ("name", "before", "after"),
    [("lead", 0.787, 0.378), ("lead amber", 0.213, 0.622), ("walker", 0.322, 0.562), ("split recap", 0.231, 0.672)],
)
def test_the_band_is_true_to_scale_with_a_white_marker_and_the_moved_part_lighter(name, before, after):
    low, high = sorted((before, after))
    light = lambda share: sum(band_at(name, share)[:3])

    assert hue(band_at(name, after)) == WHITE
    assert [hue(band_at(name, s)) for s in (0.05, after - 0.04)] == [AMBER, AMBER]
    assert [hue(band_at(name, s)) for s in (after + 0.04, 0.95)] == [SAPPHIRE, SAPPHIRE]
    moved = [low + 0.04, (low + high) / 2, high - 0.04]
    still = [low - 0.04, 0.05] if after > before else [high + 0.04, 0.95]
    assert min(light(s) for s in moved) > max(light(s) for s in still) + 0.15
    assert max(light(s) for s in moved) - min(light(s) for s in moved) < 0.15  # one tone, no stripes


@pytest.mark.parametrize("name", ["lead", "walker", "end of lanes"])
def test_the_band_is_round_and_the_plate_shows_outside_it(name):
    seen, band = view(name), view(name)["band"]
    picture = matplotlib.image.imread(io.BytesIO(base64.b64decode(seen["png"])))
    for x in (band["left"] + 4, band["right"] - 4):
        assert max(picture[round(band["top"] + 4), round(x)][:3]) < 0.4


@pytest.mark.parametrize("name", ["end of lanes", "flat recap", "same printed percent"])
def test_no_lighter_part_without_a_change_to_tell(name):
    after = {"end of lanes": 0.802, "flat recap": 0.55, "same printed percent": 0.604}[name]
    tones = [sum(band_at(name, s)[:3]) for s in (0.1, 0.3, after - 0.04)]

    assert max(tones) - min(tones) < 0.2


def shares(name: str) -> list[float]:
    return [seen["share"] for seen in played()[name]]


@pytest.mark.parametrize(
    ("name", "before", "after"),
    [("counting", 0.787, 0.378), ("counting to amber", 0.055, 0.995), ("slow computer", 0.787, 0.378)],
)
def test_both_percents_count_with_the_dial_from_the_old_odds_to_the_new(name, before, after):
    direction = 1 if after > before else -1
    dial = [direction * share for share in shares(name)]

    assert shares(name)[0] == pytest.approx(before) and shares(name)[-1] == pytest.approx(after)
    assert dial == sorted(dial) and len(set(dial)) >= 4  # one way, through values in between
    for seen in played()[name]:
        ours, theirs = (int(p["text"].rstrip("%")) for p in seen["pct"])
        assert ours + theirs == 100 and abs(ours - 100 * seen["share"]) <= 1, seen["pct"]


def test_the_larger_percent_changes_sides_while_it_counts():
    sizes = [[p["box"]["bottom"] - p["box"]["top"] for p in seen["pct"]] for seen in played()["counting"]]
    ours, theirs = zip(*sizes, strict=True)

    assert (sizes[0], sizes[-1]) == (
        [pytest.approx(90, abs=0.1), pytest.approx(66, abs=0.1)],
        [pytest.approx(66, abs=0.1), pytest.approx(90, abs=0.1)],
    )
    assert list(ours) == sorted(ours, reverse=True) and list(theirs) == sorted(theirs)


def test_a_computer_that_draws_a_frame_every_3_seconds_still_ends_on_the_new_percent():
    assert [p["text"] for p in played()["frozen computer"][-1]["pct"]] == ["38%", "62%"]
    assert shares("frozen computer")[-1] == pytest.approx(0.378)


def test_a_card_that_came_while_obs_did_not_draw_the_page_shows_the_new_percent_at_once():
    assert [[p["text"] for p in seen["pct"]] for seen in played()["not drawn at first"]] == [["38%", "62%"]] * 2


@pytest.mark.parametrize("name", CARDS)
def test_no_card_shows_a_bare_change_or_the_words_team_fight(name):
    words = " ".join(t["text"] for t in view(name)["texts"])

    assert "Team Fight" not in words and "Soul Lead" not in words
    assert not re.search(r"(^| )[+-]\d+( |$|%)", words), words
    assert "→" not in words and "up from" not in words


# Who had the buff


@pytest.mark.parametrize(
    ("name", "text", "colors"),
    [
        ("recap", "Leviathan had the buff", {"Leviathan": AMBER}),
        ("recap, the other team gained", "Buff Enjoyers had the buff", {"Buff Enjoyers": SAPPHIRE}),
        ("split recap", "Rejuvenators 2-1", {"2": AMBER, "1": SAPPHIRE}),
        ("rift", "Leviathan took the rift", {"Leviathan": AMBER}),
        ("long name with the buff", f"{LONG[1]} had the buff", {LONG[1]: SAPPHIRE}),
    ],
)
def test_the_buff_line_says_who_had_it_in_words(name, text, colors):
    seen = view(name)

    assert (seen["credit"]["text"], hue(seen["credit"]["color"])) == (text, WHITE)
    assert {p["text"]: hue(p["color"]) for p in seen["credit_parts"]} == colors


def test_the_sign_stands_right_after_a_number_that_lost_a_digit():
    width = lambda name: view(name)["pct"][0]["ink"]["right"] - view(name)["pct"][0]["ink"]["left"]

    assert [view(name)["pct"][0]["text"] for name in ("patron sapphire", "two shrines sapphire")] == ["5%", "20%"]
    assert width("patron sapphire") < 0.75 * width("two shrines sapphire")


@pytest.mark.parametrize("name", CARDS)
def test_the_sign_follows_the_digits_from_the_first_frame(name):
    for seen in played()[name]:
        for digits, sign in zip(seen["digits"], seen["signs"], strict=True):
            assert digits["text"] and 0 <= sign["ink"]["left"] - digits["ink"]["right"] < 5, digits["text"]


# The centre

ICONS = load_stream_settings().icons


@pytest.mark.parametrize(
    ("name", "icon"),
    [
        ("walker", "Walker Down"), ("walker sapphire", "Walker Down"), ("guardian", "Base Guardian Down"), ("end of lanes", "End of Lanes"),
        ("mid boss", "Mid Boss Down"), ("stolen", "Mid Boss Stolen"), ("rift", "Unstable Rift"), ("recap", "Rejuvenator Buff Recap"),
        ("two shrines amber", "Archmother Shrine Down"), ("two shrines sapphire", "Hidden King Shrine Down"),
        ("shrines of both, amber", "Archmother Shrine Down"), ("shrines of both, sapphire", "Hidden King Shrine Down"),
        ("patron amber", "Archmother Down"), ("patron sapphire", "Hidden King Down"),
        ("patron and shrines", "Hidden King Down"),
    ],
)  # fmt: skip
def test_the_centre_is_the_picture_of_what_the_header_names(name, icon):
    assert view(name)["picture"]["file"] == ICONS[icon]


@pytest.mark.parametrize(("name", "logo"), [("lead", "buff_enjoyers.png"), ("lead amber", "leviathan.webp")])
def test_the_centre_of_a_lead_card_is_the_logo_of_the_team_that_leads(name, logo):
    assert view(name)["picture"]["file"] == logo


@pytest.mark.parametrize("name", [n for n in CARDS if n not in ("no picture", "picture does not load")])
def test_every_picture_is_centred_large_and_inside_the_gold_line(name):
    drawing, centre = view(name)["picture"], view(name)["centre"]
    middle, height = (centre["left"] + centre["right"]) / 2, centre["bottom"] - centre["top"]

    assert abs((drawing["left"] + drawing["right"]) / 2 - middle) <= 2
    assert min(drawing["bottom"], centre["bottom"]) - max(drawing["top"], centre["top"]) >= 0.5 * height
    if drawing["right"] - drawing["left"] < 1.9 * height:  # not a photo, which the round centre cuts
        above = max(centre["top"], drawing["top"])
        assert drawing["top"] >= centre["top"] - 2 and drawing["bottom"] <= centre["bottom"] + 2, above


@pytest.mark.parametrize(
    ("name", "side"),
    [
        ("no logos", "Archmother"),
        ("no logos, amber", "Hidden King"),
        ("one logo", "Archmother"),
        ("long names, no logos", "Archmother"),
        ("logo does not load", "Archmother"),
    ],
)
def test_a_team_without_a_logo_has_the_emblem_of_its_side_in_the_centre(name, side):
    assert view(name)["picture"]["file"] == ICONS[side]


@pytest.mark.parametrize("name", CARDS)
def test_no_card_shows_the_time(name):
    for seen in played()[name]:
        assert (seen["time"], seen["centre_time"]) == (None, None)


@pytest.mark.parametrize("name", ["no picture", "picture does not load"])
def test_a_missing_picture_leaves_the_centre_empty(name):
    assert view(name)["picture"] is None and view(name)["what"]["text"] == "Walker Down"


@pytest.mark.parametrize(
    ("name", "what", "team", "logo"),
    [
        ("wins the fight", "Wins the Fight", "Buff Enjoyers", "buff_enjoyers.png"),
        ("holds the base", "Holds the Base", "Leviathan", "leviathan.webp"),
        ("comeback", "Comeback", "Leviathan", "leviathan.webp"),
    ],
)
def test_a_big_fight_a_defense_and_a_comeback_look_like_a_lead_card(name, what, team, logo):
    seen = view(name)

    assert (seen["lead"]["text"], seen["what"]["text"], seen["picture"]["file"]) == (team, what, logo)


@pytest.mark.parametrize("name", CARDS)
def test_a_logo_never_grows_out_of_its_place(name):
    for seen in played()[name]:
        holders = [logo["box"] for logo in seen["logos"] if logo]
        for image, holder in zip(seen["logo_images"], holders, strict=True):
            assert image["right"] - image["left"] <= 50 and image["bottom"] - image["top"] <= 50
            assert abs(image["left"] + image["right"] - holder["left"] - holder["right"]) <= 12


@pytest.mark.parametrize("name", ["wide logo", "large logo"])
def test_a_logo_twice_as_wide_as_high_is_not_taken_for_a_picture_cropped_for_the_centre(name):
    drawing, centre = view(name)["picture"], view(name)["centre"]

    # Its drawing is the right half of the file: 200x100 with a square of 80 from x = 110.
    assert drawing["right"] - drawing["left"] == pytest.approx(57.4 * 80 / 200, abs=1.5)
    assert (drawing["left"] + drawing["right"]) / 2 == pytest.approx((centre["left"] + centre["right"]) / 2, abs=1.5)


def test_a_logo_shows_nothing_outside_its_place():
    drawing, holder = view("wide logo")["logo_images"][1], view("wide logo")["logos"][1]["box"]

    assert drawing["right"] - drawing["left"] > 50  # the empty part of its file is hidden
    assert view("wide logo")["logo_overflow"] == ["hidden", "hidden"]
    assert drawing["left"] + 0.75 * (drawing["right"] - drawing["left"]) == pytest.approx(
        (holder["left"] + holder["right"]) / 2, abs=1
    )


def test_the_widest_name_is_not_cut_on_the_line_above_a_lead():
    line = view("widest letters")["lead"]

    assert line["box"]["left"] <= line["ink"]["left"] and line["ink"]["right"] <= line["box"]["right"]


def test_a_picture_shows_only_once_it_is_in_its_place():
    for seen in played()["pictures not ready"]:
        assert (seen["shown"], seen["picture"], seen["logo_images"]) == (True, None, [])


def test_a_picture_whose_decoding_fails_is_shown_all_the_same():
    seen = view("decoding fails")

    assert seen["picture"] is not None and seen["picture"] == view("walker")["picture"]
    assert len(seen["logo_images"]) == 2


def test_a_logo_that_does_not_load_leaves_the_name_alone():
    seen = view("logo does not load")

    assert seen["logos"][0] and seen["logos"][1] is None
    assert [n["text"] for n in seen["names"]] == ["Leviathan", "Buff Enjoyers"]


# The rows


def test_the_two_rows_have_their_label_in_the_middle_and_each_teams_number_on_its_side():
    seen = view("lead")

    assert [[c["text"].lower() for c in r] for r in seen["rows"]] == [["2", "kills", "4"], ["+9.6k", "souls", "+10.4k"]]
    middle = (seen["card"]["left"] + seen["card"]["right"]) / 2
    for left, label, right in seen["rows"]:
        assert abs((label["ink"]["left"] + label["ink"]["right"]) / 2 - middle) <= 2
        assert left["ink"]["right"] < label["ink"]["left"] and label["ink"]["right"] < right["ink"]["left"]


@pytest.mark.parametrize(
    ("name", "labels"),
    [("no kills", ["souls"]), ("mid boss", ["souls"]), ("unknown totals", []), ("end of lanes", ["kills", "souls"])],
)
def test_a_row_with_nothing_to_say_is_left_out(name, labels):
    assert [r[1]["text"].lower() for r in view(name)["rows"]] == labels


# Layout


@pytest.mark.parametrize("name", CARDS)
def test_nothing_is_under_14_px_cut_or_outside_the_card(name):
    seen = view(name)
    for text in seen["texts"]:
        assert text["size"] >= 14, text
        ink, card = text["ink"], seen["card"]
        assert (
            card["left"] + 6 <= ink["left"]
            and ink["right"] <= card["right"] - 6
            and ink["bottom"] <= card["bottom"] - 6
        ), text
        assert "…" not in text["text"]
    if seen["names"][0]["box"]["top"] < seen["names"][1]["box"]["bottom"]:
        assert seen["names"][0]["ink"]["right"] < seen["names"][1]["ink"]["left"]


@pytest.mark.parametrize("name", CARDS)
def test_each_teams_name_is_whole_inside_its_own_box(name):
    for shown in view(name)["names"]:
        ink, box = shown["ink"], shown["box"]
        assert box["left"] - 1 <= ink["left"] and ink["right"] <= box["right"] + 1, shown
        assert box["top"] - 4 <= ink["top"] and ink["bottom"] <= box["bottom"] + 4, (
            shown
        )  # a line's own room is 27 px, on lines of 20


@pytest.mark.parametrize("name", CARDS)
def test_nothing_jumps_while_the_card_is_on(name):
    def places(seen: dict) -> list[float]:
        """Where everything is on the card, which itself only moves sideways."""
        boxes = [
            seen["band"],
            seen["centre"],
            *(cell["box"] for r in seen["rows"] for cell in r),
            *(n["box"] for n in seen["names"]),
        ]
        across = [box[side] - seen["card"]["left"] for box in boxes for side in ("left", "right")]
        return [
            seen["card"]["top"],
            seen["card"]["bottom"],
            *across,
            *(box[side] for box in boxes for side in ("top", "bottom")),
        ]

    first, *others = [places(seen) for seen in played()[name]]
    assert all(other == pytest.approx(first, abs=0.1) for other in others)


@pytest.mark.parametrize("name", [n for n in CARDS if n != "left"])
def test_every_card_ends_at_620_and_clears_the_minimap_and_spectating(name):
    card = view(name)["card"]

    assert (round(card["bottom"]), round(card["right"])) == (620, 1908)
    assert card["bottom"] < MINIMAP_TOP and card["top"] > SPECTATING_BOTTOM


def test_the_card_can_go_to_the_left_at_another_height():
    card = view("left")["card"]

    assert (round(card["left"]), round(card["bottom"])) == (40, 780)


# On and off


@pytest.mark.parametrize(("name", "side"), [("gliding", 1), ("gliding on the left", -1)])
def test_the_card_glides_in_from_its_edge_of_the_screen_and_leaves_the_same_way(name, side):
    lefts = [side * seen["card"]["left"] for seen in played()[name]]
    coming, (there, stays), leaving = lefts[:4], lefts[4:6], lefts[6:]
    first, last = played()[name][0]["card"], played()[name][-1]["card"]
    outside = (lambda card: card["left"] > 1850) if side > 0 else (lambda card: card["right"] < 70)

    assert coming == sorted(coming, reverse=True) and coming[0] - coming[1] < 220  # no jump on the first frames
    assert there == stays and stays < leaving[0] < leaving[1] <= leaving[2]
    assert outside(first) and (last["left"] >= 1920 or last["right"] <= 0)


def test_two_cards_that_arrive_together_are_shown_one_after_the_other():
    first, still, between, second, after = played()["two at once"]

    assert (first["what"]["text"], still["what"]["text"], second["what"]["text"]) == (
        "Walker Down",
        "Walker Down",
        "Shrine Down",
    )
    assert not between["shown"] and not after["shown"]


def events(name: str) -> list[str | None]:
    return [seen["what"]["text"] if seen["shown"] else None for seen in played()[name]]


def test_a_patron_makes_the_card_on_screen_glide_out_first_and_the_waiting_card_comes_after_it():
    there, *leaving, arriving, _, _ = [seen["card"]["left"] for seen in played()["patron during a card"][:9]][:8]

    assert events("patron during a card") == [
        "Walker Down",
        *[None] * 4,
        *["Patron Down"] * 4,
        None,
        "Base Guardian Down",
        "Base Guardian Down",
        None,
    ]
    assert there - 1 <= leaving[0] < leaving[1] < leaving[2] < leaving[3] and leaving[0] - there < 40  # no jump, no cut
    assert leaving[3] > 1800 and arriving > 1800  # the one is out before the other comes in


def test_a_card_still_on_its_way_in_turns_back_for_a_patron_without_a_jump():
    before, *leaving = [seen["card"]["left"] for seen in played()["patron as a card glides in"][:5]]

    assert events("patron as a card glides in") == ["Walker Down", None, None, None, None, "Patron Down", "Patron Down"]
    assert abs(leaving[0] - before) < 40 and leaving == sorted(leaving)


def test_a_patron_is_next_when_a_card_is_leaving_and_waits_for_another_patron():
    assert events("patron as a card leaves") == [None, None, None, *["Patron Down"] * 3, "Base Guardian Down"]
    assert events("patron during a patron") == [
        "Patron Down",
        "Patron Down",
        "Patron Down",
        "Patron Down",
        "Base Guardian Down",
    ]
    assert [played()["patron during a patron"][k]["pct"][0]["text"] for k in (2, 3)] == ["95%", "80%"]


def test_after_the_odds_line_the_next_card_comes_at_once():
    assert events("card after the odds line") == ["Walker Down", None, None, "Patron Down", "Patron Down", None]


def test_no_card_shows_while_the_odds_line_is_on():
    assert not any(seen["shown"] for seen in played()["odds line"])
