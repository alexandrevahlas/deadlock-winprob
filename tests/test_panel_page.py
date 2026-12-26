"""The caster panel in a real browser: the live dial, what each swing says, a late feed, a lost server."""

import base64
import io
import math
import re
from functools import cache

import matplotlib.image
import pytest

from dial_fixtures import START_S, message, mid_boss, settings
from pages import LOOK, needs_browser, play
from test_dial_page import AMBER, SAPPHIRE, WALKER, WHITE, hue

pytestmark = needs_browser
SIZE = [1600, 1000]
NOW_S = 2125  # 35:25


def tick(t_s: int, p_team0: float, **more) -> dict:
    return {"type": "tick", "t_s": t_s, "p_team0": p_team0, "odds": "", **more}


def status(feed: dict | None = None, overlays: int = 1, **cards: dict) -> dict:
    """The server's status, in the shape of test_card_states.py."""
    return {"type": "status", "feed": feed or {"state": "live"}, "cards": cards, "overlays": overlays}


def late(silent_s: int, behind_s: int, on_stream: bool = True) -> dict:
    return status({"state": "late", "silent_s": silent_s, "behind_s": behind_s, "on_stream": on_stream})


def swing(name: str, *args, held: str | None = None, **more) -> dict:
    return {**message(*args, **more), "id": name, "held": held, "on_air": held is None}


def rejuv(t_s: int, buffs: list[dict | None], pickups: list[int], claimed_by: int = 1) -> dict:
    return {"type": "rejuv", "t_s": t_s, **mid_boss(pickups, claimed_by=claimed_by), "buffs": buffs}


def scene(
    *messages: dict,
    steps: list[dict] | None = None,
    shot: bool = False,
    missing: tuple[str, ...] = (),
    page: str = "panel.html",
    **changes,
) -> dict:
    return {
        "page": page, "look": LOOK, "size": SIZE, "settings": settings(**changes), "messages": messages,
        "steps": steps or [{"at": 2}], "shot": shot, "missing": missing,
    }  # fmt: skip


GAME = [tick(t, 0.5 + 0.1 * math.sin(t / 90)) for t in range(600, NOW_S)] + [tick(NOW_S, 0.562)]
STATES = {
    "walker": {"state": "waiting", "age_s": 10, "fresh_s": 50},
    "old": {"state": "waiting", "age_s": 425, "fresh_s": 0},
    "second": {"state": "waiting", "age_s": 25, "fresh_s": 0},
    "queued": {"state": "queued", "in_s": 15},
    "on_air": {"state": "on air"},
    "aired": {"state": "aired", "game_s": NOW_S},
    "closed": {"state": "not shown", "why": "no overlay"},
    "odds": {"state": "not shown", "why": "odds line"},
    "dial": {"state": "not shown", "why": "small dial"},
    "dropped": {"state": "dropped"},
    "laning": {"state": "held", "why": "laning"},
    "cooldown": {"state": "held", "why": "cooldown"},
    "covered": {"state": "held", "why": "in Rejuv push"},
    "rift": {"state": "held", "why": "in Rift"},
    "small": {"state": "held", "why": "small change"},
    "over": {"state": "not sent"},
    "fight": {"state": "held", "why": "no objective"},
}
HELD = {name: state["why"] for name, state in STATES.items() if state["state"] == "held"}
SWINGS = [
    swing(name, 0.322, 0.562, {} if name == "fight" else WALKER, held=HELD.get(name)) for name in reversed(STATES)
]
PRESS = "document.querySelectorAll('#swings > li')[{}].querySelector('.buttons button:last-child').click()"
KEEP = "window.kept = document.querySelector('#swings .buttons button:last-child')"
WARNING = {"type": "warning", "text": "The recording stopped: No space left on device. The match goes on."}
SAVE = "document.getElementById('note-text').closest('details').open = true; document.getElementById('note-text').value = 'a steal'; document.getElementById('save-note').click()"
LOST = "overlaySocket.onclose()"
BACK = "overlaySocket.onopen()"
SPLIT = [{"revives_left": 0, "window_end_s": NOW_S - 20}, {"revives_left": 1, "window_end_s": NOW_S + 130}]
BOTH = [{"revives_left": 1, "window_end_s": NOW_S + 60}, {"revives_left": 2, "window_end_s": NOW_S + 70}]

WIDTHS = (640, 1000, 1101, 1280, 1920)


def seconds(first: int, last: int, p_team0: float = 0.8) -> list[dict]:
    return [tick(t, p_team0) for t in range(first, last + 1)]


def gap(from_s: int, to_s: int) -> dict:
    return {"type": "gap", "from_s": from_s, "to_s": to_s}


URN = {"type": "urn", "team": 0, "t_s": 1250, "returned_s": 1300, "souls": 2814}
CARRIED = {**URN, "returned_s": None, "souls": 0}
FROM_THE_START = seconds(12, 600)  # the first second can come a little late

SCENES = {
    "live": scene(*GAME, shot=True),
    "certain": scene(tick(NOW_S, 0.999), shot=True),
    "before the game": scene(status({"state": "waiting"})),
    "states": scene(*GAME, *SWINGS, status(**STATES), mode="manual"),
    "send fresh": scene(*GAME, *SWINGS, status(**STATES), steps=[{"at": 1, "run": PRESS.format(0)}]),
    "send old": scene(*GAME, *SWINGS, status(**STATES), steps=[
        {"at": 1, "run": PRESS.format(1)},
        {"at": 2, "messages": [status(**{**STATES, "old": {"state": "waiting", "age_s": 426, "fresh_s": 0}})]},
        {"at": 3, "run": PRESS.format(1)},
    ]),
    "button stays": scene(*GAME, *SWINGS, status(**STATES), steps=[
        {"at": 1, "run": KEEP},
        {"at": 2, "messages": [tick(NOW_S + 1, 0.55), status(**{**STATES, "walker": {"state": "waiting", "age_s": 11, "fresh_s": 49}})]},
        {"at": 3, "messages": [status(**{**STATES, "walker": {"state": "waiting", "age_s": 60, "fresh_s": 0}})]},
    ]),
    "late": scene(*GAME, status(), steps=[
        {"at": 1}, {"at": 2, "messages": [late(silent_s=34, behind_s=34)]}, {"at": 3, "messages": [tick(NOW_S + 1, 0.55), late(silent_s=0, behind_s=36)]}, {"at": 4, "messages": [status()]},
    ]),
    "late, hidden by the delay": scene(*GAME, steps=[
        {"at": 1, "messages": [late(silent_s=34, behind_s=34, on_stream=False)]}, {"at": 2, "messages": [late(silent_s=0, behind_s=36, on_stream=False)]},
    ]),
    "sync refused": scene(*GAME, steps=[
        {"at": 1, "messages": [{"type": "sync", "error": "the feed is 36 s behind, so the delay would be wrong"}]},
        {"at": 2, "messages": [{"type": "sync", "offset_s": -30, "suggested_delay_s": 30}]},
    ]),
    "paused": scene(*GAME, status({"state": "paused", "silent_s": 0})),
    "paused and silent": scene(*GAME, status({"state": "paused", "silent_s": 25})),
    "lost": scene(*GAME, *SWINGS, status(**STATES), steps=[
        {"at": 0.5}, {"at": 0.9, "run": LOST}, {"at": 2.2}, {"at": 2.4, "run": BACK}, {"at": 2.6, "messages": [settings(), *GAME, *SWINGS, status(**STATES)]},
    ]),
    "ended": scene(*GAME, {"type": "end", "winner": 0}, status({"state": "ended"})),
    "ended with an error": scene(*GAME, {"type": "end", "error": "live feed lost: gave up after 5 attempts"}, status({"state": "ended"})),
    "no teams": scene(*GAME, team_names=["Amber", "Sapphire"], team_logos=["", ""], steps=[
        {"at": 1}, {"at": 2, "run": "document.getElementById('teams').open = false", "messages": [settings(team_names=["Amber", "Sapphire"], team_logos=["", ""])]},
    ]),
    "one team": scene(*GAME, team_names=["Leviathan", "Sapphire"], team_logos=["leviathan.webp", ""]),
    "kinds": scene(
        *GAME,
        swing("lead", 0.787, 0.378, lead=True), swing("recap", 0.52, 0.55, trigger="Rejuv push", team=0, mid_bosses=[mid_boss([3, 0])]),
        swing("lanes", 0.50, 0.802, trigger="End of lanes", team=0), swing("shrine", 0.40, 0.20, {"shrines_1": 2}), swing("boss", 0.445, 0.337, {"mid_boss_claims_1": 1}, trigger="Mid Boss", team=1, mid_bosses=[mid_boss([0, 3], 1, 1, START_S)]),
        status(),
        shot=True,
    ),
    "picture does not load": scene(*GAME, SWINGS[-1], status(), missing=("walker_portrait.png",)),
    "one team's buff": scene(*GAME, rejuv(NOW_S, [None, {"revives_left": 2, "window_end_s": NOW_S + 130}], [0, 3])),
    "split": scene(*GAME, rejuv(NOW_S, SPLIT, [1, 2], claimed_by=0)),
    "both": scene(*GAME, rejuv(NOW_S, BOTH, [1, 2])),
    "both over": scene(*GAME, rejuv(NOW_S - 100, SPLIT, [1, 2]), tick(NOW_S + 131, 0.5)),
    "warning": scene(*GAME, WARNING, status(), steps=[{"at": 1}, {"at": 2, "messages": [{"type": "end", "winner": 0}]}]),
    "note not saved": scene(*GAME, steps=[
        {"at": 1, "run": SAVE}, {"at": 2, "messages": [{"type": "note", "kind": "text", "error": "No space left on device"}]},
        {"at": 3, "messages": [{"type": "note", "kind": "text", "text": "a steal", "game_s": NOW_S}]},
    ]),
    "odds line and back": scene(
        swing("walker", 0.322, 0.562, WALKER), swing("shrine", 0.50, 0.35, {"shrines_1": 1}), page="overlay.html", steps=[
        {"at": 3}, {"at": 4, "messages": [settings(display="odds")]}, {"at": 5, "messages": [settings()]}, {"at": 9}, {"at": 12},
        {"at": 13, "messages": [swing("rift", 0.322, 0.562, WALKER)]},
    ]),
    "connection lost": scene(
        swing("walker", 0.322, 0.562, WALKER), swing("shrine", 0.50, 0.35, {"shrines_1": 1}), page="overlay.html", steps=[
            {"at": 2}, {"at": 3, "run": LOST}, {"at": 4.5, "messages": [settings()]}, {"at": 5, "messages": [swing("lead", 0.787, 0.378, lead=True)]}, {"at": 14},
        ]),
    "next match": scene(
        *GAME, *SWINGS, status(**STATES), rejuv(NOW_S, SPLIT, [1, 2]), {"type": "urn", "team": 0, "t_s": NOW_S, "returned_s": None, "souls": None},
        {"type": "sync", "offset_s": 20, "suggested_delay_s": 0}, WARNING, {"type": "end", "error": "live feed lost"}, status({"state": "ended"}), steps=[
            {"at": 1}, {"at": 2, "run": LOST}, {"at": 3, "run": BACK + "; canvasFonts = {}", "messages": [settings(), status({"state": "waiting"})]},
            {"at": 4, "messages": [tick(10, 0.38), status()]}, {"at": 5, "messages": [{"type": "end", "winner": 1}, status({"state": "ended"})]},
        ]),
    "other side ahead": scene(tick(600, 0.4), tick(NOW_S, 0.38)),
    **{f"names at {width}": {**scene(*GAME, team_names=["Leviathan", "The Buff Enjoyers Club"]), "size": [width, 900]} for width in WIDTHS},
    **{f"overlay places at {width}": {**scene(*GAME, status(overlays=0)), "size": [width, 900]} for width in WIDTHS},
    "overlay places": scene(*GAME, steps=[{"at": 1, "messages": [status(overlays=n)]} for n in (0, 1, 2)]),
    "watched from the start": scene(*FROM_THE_START, status()),
    "joined late": scene(*seconds(1006, 1400), status()),
    "joined late, then seen": scene(*seconds(1006, 1300), rejuv(1300, BOTH, [1, 2]), URN, status()),
    "a hole in the feed": scene(*seconds(0, 600), gap(600, 1200), *seconds(1200, 1800), status(), shot=True),
    "the last thing was a hole": scene(*seconds(0, 1200), gap(1200, 1500), status(), shot=True, steps=[
        {"at": 2, "run": "document.getElementById('missed').hidden = true"},  # its line moves the chart by part of a pixel
    ]),
    "no hole yet": scene(*seconds(0, 1200), status(), shot=True),
    "two holes": scene(*seconds(0, 600), gap(600, 700), *seconds(700, 800), gap(800, 1200), *seconds(1200, 1800), status()),
    "seen before the hole": scene(*seconds(0, 700), rejuv(700, BOTH, [1, 2]), URN, gap(700, 760), *seconds(760, 800), status()),
    "no hole": scene(*seconds(0, 1800), status(), shot=True),
    "a hole of no time": scene(*seconds(0, 900), gap(900, 900), *seconds(901, 1800), status(), shot=True),
    "joined at 2:06": scene(*seconds(126, 700), status()),
    "a hole before 1:00": scene(*seconds(0, 20), gap(20, 50), *seconds(50, 700), status()),
    "a hole before 10:00": scene(*seconds(0, 200), gap(200, 300), *seconds(300, 700), status()),
    "urn out of time": scene(*seconds(1000, 1300), {**URN, "team": None, "souls": 0}, status()),
    "carried into a hole": scene(*seconds(1000, 1250), CARRIED, steps=[
        {"at": 1}, {"at": 2, "messages": [gap(1250, 1320), *seconds(1320, 1330)]}, {"at": 3, "messages": [{**URN, "returned_s": 1331}]},
    ]),
    "next match after a hole": scene(*seconds(1006, 1100), gap(1100, 1200), *seconds(1200, 1300), status(), steps=[
        {"at": 1}, {"at": 2, "run": LOST}, {"at": 3, "run": BACK, "messages": [settings(), *FROM_THE_START, status()]},
    ]),
    "next match in the same program": scene(*seconds(1006, 1100), gap(1100, 1200), *seconds(1200, 1300), status(), steps=[
        {"at": 1}, {"at": 2, "messages": [{"type": "reset"}]}, {"at": 3, "messages": [*FROM_THE_START, status()]},
    ]),
    "the end takes the buttons": scene(*GAME, SWINGS[-1], status(walker=STATES["walker"]), mode="manual", steps=[
        {"at": 1}, {"at": 2, "messages": [{"type": "end", "winner": 0}, status({"state": "ended"}, walker=STATES["walker"])]},
        {"at": 3, "messages": [status({"state": "ended"}, walker={"state": "not sent"})]},
    ]),
    "strip, one team": scene(tick(NOW_S, 0.5), rejuv(NOW_S, [None, BOTH[1]], [0, 3]), page="overlay.html", overlay_rejuv=True),
    "strip, both": scene(tick(NOW_S, 0.5), rejuv(NOW_S, BOTH, [1, 2]), page="overlay.html", overlay_rejuv=True),
    "strip, split": scene(tick(NOW_S, 0.5), rejuv(NOW_S, SPLIT, [1, 2], claimed_by=0), page="overlay.html", overlay_rejuv=True),
}  # fmt: skip
PANELS = [name for name in SCENES if SCENES[name]["page"] == "panel.html"]


@cache
def played() -> dict[str, list[dict]]:
    return dict(zip(SCENES, play(list(SCENES.values()))))


def view(name: str, step: int = 0) -> dict:
    return played()[name][step]


def pixel_at(name: str, seen: dict, dial: dict, radius: float, degrees: float) -> list[float]:
    """The colour on a dial, at a part of its radius and an angle from its left end."""
    image = matplotlib.image.imread(io.BytesIO(base64.b64decode(seen["png"])))
    box = dial["box"]
    r = (box["right"] - box["left"]) / 2
    x = box["left"] + r - radius * r * math.cos(math.radians(degrees))
    y = box["top"] + r - radius * r * math.sin(math.radians(degrees))
    return list(image[int(y), int(x)][:3])


BAND = 0.8  # the middle of the coloured band, as a part of the radius


# The dial at the top


def test_the_dial_at_the_top_shows_the_live_percent_of_both_teams_in_white():
    seen = view("live")

    assert [p["text"] for p in seen["pct"]] == ["56%", "44%"]
    assert [hue(p["color"]) for p in seen["pct"]] == [WHITE, WHITE]
    assert min(p["size"] for p in seen["pct"]) >= 80
    assert seen["dial"]["share"] == pytest.approx(0.562)
    assert seen["clock"]["text"] == "35:25"
    assert (
        seen["pct"][0]["box"]["right"] < seen["dial"]["box"]["left"]
        and seen["dial"]["box"]["right"] < seen["pct"][1]["box"]["left"]
    )


@pytest.mark.parametrize(("name", "share"), [("live", 0.562), ("certain", 0.999)])
def test_the_band_is_true_to_scale_with_a_white_marker_where_the_colours_meet(name, share):
    seen = view(name)
    at = lambda degrees: hue(pixel_at(name, seen, seen["dial"], BAND, degrees))  # noqa: E731

    assert at(180 * share) == WHITE or share > 0.99
    assert at(180 * share - 6) == AMBER and at(5) == AMBER
    if share < 0.99:
        assert at(180 * share + 6) == SAPPHIRE and at(175) == SAPPHIRE


@pytest.mark.parametrize("name", PANELS)
def test_the_dial_its_title_and_its_clock_are_in_the_middle_and_the_teams_mirror_each_other(name):
    for seen in played()[name]:
        middle = seen["width"][1] / 2
        boxes = [seen["tab"]["box"], seen["dial"]["box"], *([seen["clock"]["box"]] if seen["clock"] else [])]
        assert [(b["left"] + b["right"]) / 2 for b in boxes] == pytest.approx([middle] * len(boxes), abs=1)
        if len(seen["logos"]) == 2:
            assert seen["logos"][0]["left"] == pytest.approx(seen["width"][1] - seen["logos"][1]["right"], abs=1)


@pytest.mark.parametrize("width", WIDTHS)
def test_both_percents_are_at_the_same_height_when_one_name_takes_two_lines(width):
    seen = view(f"names at {width}")

    assert seen["pct"][0]["box"]["top"] == seen["pct"][1]["box"]["top"]
    assert seen["logos"][0]["top"] == seen["logos"][1]["top"]


def test_the_dial_stands_on_a_gold_line():
    seen = view("live")
    box = seen["dial"]["box"]
    image = matplotlib.image.imread(io.BytesIO(base64.b64decode(seen["png"])))
    r, g, b = image[int(box["bottom"]) - 1, int(box["left"]) + 40][:3]

    assert r > 0.6 and r > g > b + 0.2


@pytest.mark.parametrize("name", PANELS)
def test_the_panel_says_live_paused_late_lost_or_over_and_always_that_its_numbers_are_not_delayed(name):
    for seen in played()[name]:
        feed = seen["feed"]["text"] if seen["feed"] else ""
        words = {
            "No new data": "late",
            "Catching up": "late",
            "Game paused": "paused",
            "Game over": "over",
            "live feed lost": "lost",
        }
        word = next((word for text, word in words.items() if feed.startswith(text)), "live")
        assert seen["tab"]["text"].lower() == f"{word}, no stream delay"
        assert seen["needles"] == 0


def test_before_the_game_the_dial_shows_no_percent():
    seen = view("before the game")

    assert not re.search(r"\d%", seen["page"].replace("100%", "").replace("75%", ""))
    assert "waiting for the game" in seen["page"].lower()


@pytest.mark.parametrize("name", PANELS)
def test_nothing_is_wider_than_the_page_and_no_text_is_under_12_px(name):
    for seen in played()[name]:
        assert seen["width"][0] <= seen["width"][1]
        assert seen["small"] == []


# What each swing says


@pytest.mark.parametrize(
    ("name", "says"),
    [
        ("walker", "Fresh for 50 s"), ("old", "Waiting, 7 min old"), ("second", "Waiting, 25 s old"), ("queued", "Goes out in 15 s"),
        ("on_air", "On air"), ("aired", "Aired at 35:25"), ("closed", "Not shown: no overlay page was open"),
        ("odds", "Not shown: the overlay had the odds line"), ("dial", "Not shown: the overlay had the small dial"), ("dropped", "Dropped"), ("laning", "Held: before the end of lanes"),
        ("cooldown", "Held: too soon after another card"), ("covered", "Held: during the buff"), ("rift", "Held: covered by the rift card"),
        ("small", "Held: small change"),
        ("fight", "Panel only: no objective for Leviathan"), ("over", "Not sent: the game is over"),
    ],
)  # fmt: skip
def test_each_swing_says_what_really_happened_to_it(name, says):
    seen = view("states")["swings"]

    assert seen[list(STATES).index(name)]["state"] == says
    assert [s["state"].lower() for s in seen].count("on air") == 1


def test_a_panel_opened_late_or_reloaded_shows_the_same():
    before, after = view("lost", 0)["swings"], view("lost", 4)["swings"]

    assert [(s["title"], s["state"]) for s in before] == [(s["title"], s["state"]) for s in after]
    assert len(after) == len(SWINGS)


def test_only_a_waiting_card_has_buttons_and_the_fresh_one_has_the_big_one():
    seen = view("states")["swings"]

    assert [len(s["buttons"]) for s in seen] == [2, 2, 2] + [0] * (len(STATES) - 3)
    assert [s["fresh"] for s in seen] == [True] + [False] * (len(STATES) - 1)
    assert (
        [b["text"] for b in seen[0]["buttons"]] == [b["text"] for b in seen[1]["buttons"]] == ["Drop", "Send to stream"]
    )
    heights = [s["buttons"][1]["box"]["bottom"] - s["buttons"][1]["box"]["top"] for s in seen[:3]]
    assert heights[0] >= 36 and heights[0] > 1.25 * max(heights[1:])
    assert (
        seen[0]["dial"]["box"]["right"] - seen[0]["dial"]["box"]["left"]
        > seen[1]["dial"]["box"]["right"] - seen[1]["dial"]["box"]["left"]
    )


def test_a_fresh_card_is_sent_with_one_click():
    assert view("send fresh")["sent"] == [{"cmd": "send", "value": "walker"}]


def test_a_waiting_card_keeps_its_buttons_until_the_end_is_on_stream_then_says_why_they_went():
    waiting, ended, gone = [seen["swings"][0] for seen in played()["the end takes the buttons"]]

    assert len(waiting["buttons"]) == len(ended["buttons"]) == 2
    assert gone["buttons"] == [] and gone["state"] == "Not sent: the game is over"


def test_an_old_card_asks_for_a_second_click():
    asked, still, sent = played()["send old"]

    assert asked["sent"] == still["sent"] == []
    assert (
        asked["swings"][1]["buttons"][1]["text"]
        == still["swings"][1]["buttons"][1]["text"]
        == "Old numbers, send anyway?"
    )
    assert sent["sent"] == [{"cmd": "send", "value": "old"}]


def test_a_countdown_never_replaces_the_button_under_the_pointer():
    first, second, third = (view("button stays", i)["swings"][0] for i in range(3))

    assert [first["state"], second["state"], third["state"]] == [
        "Fresh for 50 s",
        "Fresh for 49 s",
        "Waiting, 1 min old",
    ]
    assert first["buttons"][1]["box"] == second["buttons"][1]["box"]
    assert [view("button stays", i)["kept"] for i in range(2)] == [True, True]  # the same button, not one made again


def test_a_card_behind_another_never_airs_once_the_overlay_had_the_odds_line():
    # The panel already said "Not shown" of it.
    first, odds, back, later, last, new = [seen["card"] for seen in played()["odds line and back"]]

    assert "WALKER DOWN" in first["text"].upper()
    assert [odds, back, later, last] == [None] * 4
    assert "WALKER DOWN" in new["text"].upper()


def test_an_overlay_that_lost_the_server_starts_again_with_no_card():
    # The server counts it as a new page: "walker" has aired and "shrine" is not shown.
    first, lost, back, new, later = [seen["card"] for seen in played()["connection lost"]]

    assert "WALKER DOWN" in first["text"].upper()
    assert (lost, back, later) == (None, None, None)
    assert "BUFF ENJOYERS TAKES THE LEAD" in new["text"].upper()


# The text and the small dial of a swing


def test_a_swing_shows_its_percent_before_and_after_and_its_causes():
    seen = view("states")["swings"][0]

    assert seen["title"].startswith("Walker Down") and "28:32" in seen["text"]
    assert seen["odds"] == "Leviathan 32% to 56%"
    assert re.fullmatch(r"[A-Z][A-Za-z ]+ [+-]\d+\.\d(, [A-Z][A-Za-z ]+ [+-]\d+\.\d){0,2}", seen["causes"])


def test_no_swing_has_a_lone_number_of_points():
    for name in ("states", "kinds"):
        for seen in view(name)["swings"]:
            assert not re.search(r"[+-]\d", seen["text"].replace(seen["causes"], ""))


def test_a_swing_that_changed_nothing_to_tell_shows_both_teams_and_no_before():
    lanes, recap = view("kinds")["swings"][2:4]

    assert lanes["odds"] == "Leviathan 80%, Buff Enjoyers 20%" and recap["odds"] == "Leviathan 55%, Buff Enjoyers 45%"
    assert lanes["dial"]["low"] == lanes["dial"]["high"] and recap["dial"]["low"] == recap["dial"]["high"]


def test_a_team_that_takes_the_lead_is_named_with_win_probability():
    seen = view("kinds")["swings"][4]

    assert seen["title"].startswith("Buff Enjoyers takes the lead in win probability")
    assert seen["odds"] == "Buff Enjoyers 21% to 62%"


def test_the_small_dials_have_the_pictures_of_the_stream_card():
    pictures = [s["dial"]["picture"] for s in view("kinds")["swings"]]

    assert pictures == [
        "mid_boss_portrait.png",
        "shrine_hidden_king.png",
        "guardian_portrait.png",
        "rejuvenator_gold.png",
        "buff_enjoyers.png",
    ]
    assert view("states")["swings"][-1]["dial"]["picture"] is None  # a fight with no objective has none
    assert view("picture does not load")["swings"][0]["dial"]["picture"] is None


def test_a_small_dial_is_the_big_one_with_the_part_that_moved_in_a_lighter_tone():
    seen = view("kinds")
    boss = seen["swings"][0]["dial"]
    at = lambda degrees: pixel_at("kinds", seen, boss, BAND, degrees)  # noqa: E731

    assert (boss["share"], boss["low"], boss["high"]) == pytest.approx((0.337, 0.337, 0.445))
    assert hue(at(180 * 0.337)) == WHITE and hue(at(30)) == AMBER and hue(at(120)) == SAPPHIRE
    assert hue(at(180 * 0.40)) == SAPPHIRE and sum(at(180 * 0.40)) > sum(at(120)) + 0.25
    small = [s["dial"]["box"]["right"] - s["dial"]["box"]["left"] for s in seen["swings"]]
    assert min(small) >= 100


# The feed


def test_a_late_feed_is_said_with_its_seconds_and_dims_the_percent_until_it_has_caught_up():
    before, silent, catching_up, after = played()["late"]

    assert before["feed"] is None and after["feed"] is None
    assert silent["feed"]["text"] == "No new data for 34 s"
    assert catching_up["feed"]["text"] == "Catching up, 36 s behind"
    for seen in (silent, catching_up):
        assert seen["pct"][0]["opacity"] <= 0.5 and seen["pct"][1]["opacity"] <= 0.5
        assert seen["feed"]["color"] == silent["feed"]["color"]
    assert before["pct"][0]["opacity"] == after["pct"][0]["opacity"] == 1


def test_the_panel_says_when_the_delay_hides_the_stall():
    silent, catching_up = played()["late, hidden by the delay"]

    assert silent["feed"]["text"] == "No new data for 34 s, the stream does not show it"
    assert catching_up["feed"]["text"] == "Catching up, 36 s behind, the stream does not show it"
    assert silent["pct"][0]["opacity"] <= 0.5  # the caster's own % is old all the same


def test_a_refused_sync_says_why_and_the_next_one_replaces_it():
    refused, done = played()["sync refused"]

    assert refused["sync"] == "Not synced: the feed is 36 s behind, so the delay would be wrong"
    assert done["sync"] and "Not synced" not in done["sync"]


def test_a_pause_is_said_as_a_pause():
    assert view("paused")["feed"]["text"] == "Game paused"
    assert view("paused")["pct"][0]["opacity"] == 1
    assert view("paused and silent")["feed"]["text"] == "Game paused, no new data for 25 s"


def test_disconnected_is_impossible_to_miss():
    before, lost, waiting, _, back = played()["lost"]

    assert before["offline"] is None and back["offline"] is None
    for seen in (lost, waiting):
        box = seen["offline"]["box"]
        assert seen["offline"]["text"].lower().startswith("disconnected") and seen["offline"]["size"] >= 28
        assert box["top"] >= 0 and box["bottom"] < 200 and box["right"] - box["left"] >= 0.9 * SIZE[0]
        assert seen["pct"][0]["opacity"] <= 0.5
    assert back["pct"][0]["opacity"] == 1


def test_a_warning_is_on_screen_without_opening_anything_and_stays():
    for seen in played()["warning"]:
        assert seen["warnings"]["text"] == WARNING["text"]
        assert seen["warnings"]["box"]["bottom"] <= seen["dial"]["box"]["top"]
    assert view("live")["warnings"]["text"] == ""


def test_a_note_that_is_not_saved_says_so_and_keeps_its_text():
    _, failed, saved = played()["note not saved"]

    assert failed["note_saved"]["text"] == "not saved: No space left on device" and failed["note"] == "a steal"
    assert saved["note_saved"]["text"] == "saved: text at 35:25" and saved["note"] == ""


def test_a_program_started_again_for_the_next_match_leaves_nothing_of_the_last_one():
    before, _, waiting, started, over = played()["next match"]

    assert before["pct"][0]["text"] == "56%" and "carrying since" in before["page"]
    assert [p["text"] if p else "" for p in waiting["pct"]] == ["", ""] and waiting["clock"]["text"] == ""
    assert "56%" in before["fonts"] and "56%" not in waiting["fonts"]  # the end of the curve
    assert before["warnings"]["text"] and not waiting["warnings"]["text"]
    assert (before["feed_clock"], before["sync"]) == ("35:25", "feed is 20 s behind stream")
    assert (waiting["feed_clock"], waiting["sync"]) == ("0:00", "")
    assert before["dial"]["share"] == pytest.approx(0.562) and waiting["dial"]["share"] == 0.5
    assert waiting["swings"] == [] and waiting["feed"]["text"] == "Waiting for the game"
    for seen in (waiting, started):
        assert seen["rejuv"]["text"] == "no Mid Boss yet" and "no urn picked up yet" in seen["page"]
    assert started["pct"][0]["text"] == "38%" and started["clock"]["text"] == "0:10"
    assert over["feed"]["text"] == "Game over"


def test_the_end_of_the_game_and_a_lost_feed_are_said():
    assert "game over" in view("ended")["page"].lower()
    assert view("ended with an error")["feed"]["text"] == "live feed lost: gave up after 5 attempts"
    assert view("ended with an error")["pct"][0]["opacity"] <= 0.5 and view("ended")["pct"][0]["opacity"] == 1


# What the panel can know


def test_the_panel_says_in_how_many_places_the_overlay_is_open():
    none, one, two = [seen["overlays"]["text"] for seen in played()["overlay places"]]

    assert none == "The overlay is open in 0 places"
    assert one == "The overlay is open in 1 place"
    assert two == "The overlay is open in 2 places"


def test_the_panel_warns_in_red_when_no_overlay_is_open():
    """The cards go nowhere then."""
    none, one, two = played()["overlay places"]

    assert none["overlaysBack"] == "rgb(163, 40, 27)" and none["overlays"]["color"] == "rgb(255, 255, 255)"
    assert one["overlaysBack"] == two["overlaysBack"] == "rgba(0, 0, 0, 0)"
    assert one["overlays"]["color"] == two["overlays"]["color"] != "rgb(255, 255, 255)"


@pytest.mark.parametrize("name", ["watched from the start", "a hole before 1:00", "a hole of no time"])
def test_a_match_watched_from_the_start_can_say_that_there_was_no_mid_boss(name):
    page = view(name)["page"]

    assert "no Mid Boss yet" in page and "no urn picked up yet" in page and "seen since" not in page


@pytest.mark.parametrize(
    ("name", "since"), [("joined late", "16:46"), ("a hole in the feed", "20:00"), ("two holes", "20:00")]
)
def test_a_match_joined_late_or_with_a_hole_says_since_when_it_has_seen_none(name, since):
    """What fell in a hole is not known either, so it counts from the end of the last one."""
    page = view(name)["page"]

    assert f"no Mid Boss seen since {since}" in page and f"no urn seen since {since}" in page
    assert "no Mid Boss yet" not in page and "no urn picked up yet" not in page


@pytest.mark.parametrize(("name", "since"), [("joined at 2:06", "2:06"), ("a hole before 10:00", "5:00")])
def test_before_10_00_only_a_mid_boss_can_have_been_missed(name, since):
    page = view(name)["page"]

    assert f"no Mid Boss seen since {since}" in page and "no urn picked up yet" in page


def test_an_urn_carried_into_a_hole_is_not_said_to_be_carried_after_it():
    before, after, returned = [seen["page"] for seen in played()["carried into a hole"]]

    assert "Leviathan carrying since 20:50" in before
    assert "no urn seen since 22:00" in after and "carrying" not in after
    assert "Leviathan returned it at 22:11, +2814 souls" in returned


@pytest.mark.parametrize("name", ["joined late, then seen", "seen before the hole"])
def test_a_mid_boss_and_an_urn_that_were_seen_are_said_as_always(name):
    seen = view(name)

    assert "seen since" not in seen["page"]
    assert "revive left" in seen["rejuv"]["text"] and "Leviathan returned it at 21:40, +2814 souls" in seen["page"]


def test_an_urn_nobody_returned_is_said_to_have_run_out_of_time():
    page = view("urn out of time")["page"]

    assert "the urn ran out of time at 21:40, no souls" in page and "returned it" not in page


@pytest.mark.parametrize("name", ["next match after a hole", "next match in the same program"])
def test_the_next_match_does_not_keep_the_hole_of_the_last_one(name):
    before, _, after = played()[name]

    assert "no Mid Boss seen since 20:00" in before["page"]
    assert "no Mid Boss yet" in after["page"] and "seen since" not in after["page"]


def is_filled(name: str, minute: float) -> bool:
    """Is the chart coloured between "Even" and Leviathan's 80% at this minute? The match goes from 0:00 to 30:00."""
    seen = view(name)
    image, box = matplotlib.image.imread(io.BytesIO(base64.b64decode(seen["png"]))), seen["curve"]
    left, right, top, bottom = (
        box["left"] + 46,
        box["right"] - 52,
        box["top"] + 10,
        box["bottom"] - 26,
    )  # inside the labels
    above, under = (
        image[int(bottom - p * (bottom - top)), int(left + (right - left) * minute / 30), :3] for p in (0.9, 0.65)
    )
    return bool(abs(above - under).max() > 0.02)


def has_line(name: str, minute: float) -> bool:
    """Is there any of the curve itself, in Leviathan's colour, at this minute?"""
    seen = view(name)
    image, box = matplotlib.image.imread(io.BytesIO(base64.b64decode(seen["png"]))), seen["curve"]
    column = image[
        int(box["top"]) : int(box["bottom"]),
        int(box["left"] + 46 + (box["right"] - box["left"] - 98) * minute / 30),
        :3,
    ]
    return any(hue(pixel) == AMBER for pixel in column.tolist())


@pytest.mark.parametrize("drawn", [has_line, is_filled])
def test_the_curve_has_a_hole_where_the_feed_was_cut(drawn):
    minutes = (2, 9, 11, 14, 19, 21, 28)

    assert [drawn("a hole in the feed", minute) for minute in minutes] == [True, True, False, False, False, True, True]
    assert [drawn("no hole", minute) for minute in minutes] == [True] * 7


def chart(name: str):
    """The pixels of the curve and its labels."""
    seen = view(name)
    left, top, right, bottom = (int(seen["curve"][side]) for side in ("left", "top", "right", "bottom"))
    return matplotlib.image.imread(io.BytesIO(base64.b64decode(seen["png"])))[top:bottom, left:right]


def test_the_hole_has_a_shade_of_its_own_as_in_the_viewer():
    changed = (chart("a hole in the feed") != chart("no hole")).any(axis=2)
    width = changed.shape[1] - 98  # without the room for the labels

    above = changed[40]  # between the curve and the top
    assert above[46 + width * 11 // 30 : 46 + width * 19 // 30].all()
    assert not above[: 46 + width * 9 // 30].any() and not above[46 + width * 21 // 30 :].any()


def test_a_hole_does_not_run_over_the_percent_before_the_next_second_comes():
    assert (chart("the last thing was a hole") == chart("no hole yet")).all()


def test_a_hole_of_no_time_does_not_change_the_curve():
    assert (chart("a hole of no time") == chart("no hole")).all()


# Teams, chart, Rejuvenators


def test_the_teams_part_opens_by_itself_while_no_team_is_set_and_stays_as_the_caster_leaves_it():
    first, closed = played()["no teams"]

    assert first["teams_open"] and not closed["teams_open"]
    assert not view("one team")["teams_open"] and not view("live")["teams_open"]


def test_the_chart_writes_its_labels_in_the_fonts_of_the_page():
    fonts = view("live")["fonts"]

    assert {"Even", "75%", "15:00", "56%"} <= set(fonts)
    assert all(re.search("Poppins|Barlow Condensed", font) for font in fonts.values())


def test_the_chart_says_the_percent_of_the_team_ahead():
    labels = set(view("other side ahead")["fonts"])

    assert "62%" in labels and "38%" not in labels


def test_the_buff_box_follows_each_team_with_a_rejuvenator():
    assert view("one team's buff")["rejuv"]["text"] == "Buff Enjoyers: buff 2:10 left, 2 revives left"
    assert view("split")["rejuv"]["text"] == "Leviathan: buff over Buff Enjoyers: buff 2:10 left, 1 revive left"
    assert (
        view("both")["rejuv"]["text"]
        == "Leviathan: buff 1:00 left, 1 revive left Buff Enjoyers: buff 1:10 left, 2 revives left"
    )
    assert view("both over")["rejuv"]["text"] == "Leviathan: buff over Buff Enjoyers: buff over"


def test_the_overlays_rejuv_strip_shows_each_team_that_still_has_the_buff():
    assert view("strip, one team")["rejuv"]["text"].upper() == "BUFF ENJOYERS REJUV 1:10"
    assert view("strip, both")["rejuv"]["text"].upper() == "LEVIATHAN REJUV 1:00 BUFF ENJOYERS REJUV 1:10"
    assert view("strip, split")["rejuv"]["text"].upper() == "BUFF ENJOYERS REJUV 2:10"
