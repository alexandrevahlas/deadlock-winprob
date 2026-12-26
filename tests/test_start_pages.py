"""What the overlay, the panel and the start page show when another match begins, in a real browser."""

from functools import cache

from dial_fixtures import NAMES
from pages import LOOK, needs_browser, play
from test_dial_page import WALKER
from test_panel_page import GAME, NOW_S, SPLIT, STATES, SWINGS, WARNING, rejuv, scene, status, swing, tick

pytestmark = needs_browser
RESET, LATE = {"type": "reset"}, {"type": "late", "late": True}
WAITING = status({"state": "waiting"})
FIRST, QUEUED = swing("walker", 0.322, 0.562, WALKER), swing("shrine", 0.50, 0.35, {"shrines_1": 1})
NEXT = swing("next", 0.787, 0.378, lead=True)
URN = {"type": "urn", "team": 0, "t_s": NOW_S, "returned_s": None, "souls": None}
NOTE = {"type": "note", "kind": "card right", "text": "", "game_s": NOW_S}
NOTES_OPEN = "document.getElementById('note-text').closest('details').open = true"
SYNC = {"type": "sync", "offset_s": 20, "suggested_delay_s": 0}
FIGHT = {
    "type": "event",
    "t_s": 590,
    "items": [{"team": 0, "what": "kill", "count": 1}],
    "p_before": 0.8,
    "p_after": 0.9,
}
MATCH = {
    "type": "match",
    "match_id": 158000001,
    "state": "live",
    "opening": None,
    "ratings_note": "",
    "error": "",
    "warnings": [],
    "viewer": True,
}

ID = "document.getElementById('match').value = '158000001'"
YES = "window.confirm = () => true"
ASK = {"type": "ask", "ask": "live", "text": "Leave it?"}
OPEN = {"cmd": "open", "match_id": 158000001, "night_shift": True, "confirmed": []}
STOP = {"cmd": "stop", "confirmed": []}


def click(button):
    return f"document.getElementById('{button}').click()"


def start_scene(*steps):
    return {
        **scene(MATCH, page="start.html", steps=[{"at": 1 + i, **step} for i, step in enumerate(steps)]),
        "look": "({page: document.body.innerText, title: document.title})",
    }


SCENES = {
    "cards": scene(FIRST, QUEUED, page="overlay.html", steps=[{"at": 2}, {"at": 3, "messages": [RESET]}, {"at": 12}, {"at": 30}]),
    "cards of one match": scene(FIRST, QUEUED, page="overlay.html", steps=[{"at": 2}, {"at": 12}]),
    "next card": scene(FIRST, QUEUED, page="overlay.html", steps=[{"at": 2}, {"at": 3, "messages": [RESET, NEXT]}, {"at": 4}, {"at": 13}]),
    "line": scene(tick(NOW_S, 0.9), rejuv(NOW_S, SPLIT, [1, 2]), page="overlay.html", display="odds", overlay_rejuv=True, steps=[
        {"at": 1}, {"at": 2, "messages": [RESET]}, {"at": 3, "messages": [tick(10, 0.38)]},
    ]),
    "late line": scene(tick(NOW_S, 0.9), page="overlay.html", display="odds", steps=[
        {"at": 1, "messages": [LATE]}, {"at": 2, "messages": [RESET]}, {"at": 3, "messages": [tick(10, 0.38)]},
    ]),
    "panel": scene(
        *GAME, *SWINGS, status(**STATES), rejuv(NOW_S, SPLIT, [1, 2]), URN, FIGHT, SYNC, NOTE, WARNING, tick(NOW_S, 0.562, pregame=True), steps=[
            {"at": 1, "run": NOTES_OPEN}, {"at": 2, "messages": [RESET, WAITING], "run": "canvasFonts = {}"}, {"at": 3, "messages": [tick(10, 0.38), status()]},
        ]),
    "start": start_scene(
        {}, {"messages": [{**MATCH, "state": "lost", "error": "live feed lost: no answer", "warnings": ["Not counted.", "Not saved."]}]},
        {"messages": [{**MATCH, "match_id": 158000002, "viewer": False}]},
    ),
    "enter": start_scene({"run": ID, "enter": "match"}, {"enter": "night-shift"}),
    "clicks": start_scene({"run": ID + ";" + click("open")}, {"run": YES}, {"messages": [ASK]}, {"run": click("stop")}, {"messages": [ASK]}),
    "a no": start_scene({"run": ID + ";" + click("open")}, {"run": "window.confirm = () => false"}, {"messages": [ASK]}),
    "connection": start_scene({"run": "window.first = overlaySocket; first.onclose()"}, {"at": 5}, {"at": 6, "run": "document.title = String(overlaySocket !== first)"}),
}  # fmt: skip


@cache
def played() -> dict[str, list[dict]]:
    return dict(zip(SCENES, play(list(SCENES.values()))))


def test_the_card_on_air_leaves_with_its_match_and_the_one_behind_it_never_shows():
    on_air, *after = [seen["card"] for seen in played()["cards"]]
    _, second = played()["cards of one match"]

    assert "WALKER" in on_air["text"] and "SHRINE" in second["card"]["text"]
    assert after == [None, None, None]


def test_the_first_card_of_the_next_match_shows_at_once():
    _, _, shown, later = played()["next card"]

    assert "lead" in shown["card"]["text"].lower() and later["card"] is None


def test_the_odds_line_and_the_rejuv_countdown_wait_for_the_next_match():
    before, reset, started = played()["line"]

    assert "90%" in before["page"] and before["rejuv"]
    assert "%" not in reset["page"] and reset["rejuv"] is None
    assert "38%" in started["page"] and started["rejuv"] is None


def test_the_odds_line_of_the_next_match_shows_even_if_the_last_one_was_late():
    late, reset, started = [seen["page"] for seen in played()["late line"]]

    assert "%" not in late + reset and "38%" in started


def test_the_panel_shows_nothing_of_the_match_before():
    before, reset, started = played()["panel"]

    assert (
        before["swings"]
        and before["warnings"]["text"]
        and before["sync"]
        and "carrying since" in before["page"]
        and "Night Shift odds on" in before["page"]
    )
    assert reset["swings"] == [] and reset["feed"]["text"] == "Waiting for the game" and reset["dial"]["share"] == 0.5
    assert [p["text"] if p else "" for p in reset["pct"]] == ["", ""] and "56%" not in reset["fonts"]
    assert (reset["warnings"]["text"], reset["sync"], reset["feed_clock"]) == ("", "", "0:00")
    for text in ("no Mid Boss yet", "no urn picked up yet", "Night Shift odds off"):
        assert text in reset["page"]
    assert "9:50" in before["page"] and "9:50" not in reset["page"]
    assert before["note_saved"]["text"] == "saved: card right at 35:25" and not reset["note_saved"]["text"]
    assert NAMES[0] in reset["page"]  # the teams stay until others are picked
    assert started["pct"][0]["text"] == "38%" and started["feed"] is None


def test_the_start_page_says_why_a_match_was_lost_and_what_was_not_saved():
    live, lost, following = [seen["page"] for seen in played()["start"]]

    assert "158000001" in live and "LIVE" in live and "not running" not in live
    assert all(text in lost for text in ("158000001", "live feed lost: no answer", "Not counted.", "Not saved."))
    assert "158000002" in following and "Not saved." not in following and "The viewer is not running" in following


def test_enter_in_a_field_opens_no_match():
    assert [seen["sent"] for seen in played()["enter"]] == [[], []]


def test_the_buttons_open_and_stop_and_a_yes_is_sent_back_with_the_same_command():
    *_, last = played()["clicks"]

    assert last["sent"] == [OPEN, {**OPEN, "confirmed": ["live"]}, STOP, {**STOP, "confirmed": ["live"]}]


def test_a_no_sends_nothing():
    assert played()["a no"][-1]["sent"] == [OPEN]


def test_the_start_page_connects_again():
    assert played()["connection"][-1]["title"] == "true"
