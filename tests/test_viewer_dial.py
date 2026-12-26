"""The match viewer in a real browser: the dial shows only what the spoiler delay let through, and each swing its own."""

import json
from functools import cache

import pytest

from deadlock_winprob.cards import TEAM_CAUSES
from deadlock_winprob.delivery import load_stream_settings
from dial_fixtures import message
from pages import FRONTEND, LOOK, needs_browser, play
from test_dial_page import WALKER

pytestmark = needs_browser
SAMPLE = FRONTEND.parent / "samples" / "157337251.jsonl"
ICONS = load_stream_settings().icons
HOME = {
    "type": "home",
    "spectates_left": 6,
    "saved": [],
    "teams": {"Leviathan": "leviathan.webp", "Buff Enjoyers": "buff_enjoyers.png"},
    "icons": ICONS,
    "threshold_pts": 6,
}
NOW_S = 2125  # 35:25


def tick(t_s: int, p_team0: float) -> dict:
    return {"type": "tick", "t_s": t_s, "p_team0": p_team0, "odds": ""}


def session(
    *messages: dict, delay_s: int = 0, teams: tuple[str, str] = ("Leviathan", "Buff Enjoyers"), **header
) -> dict:
    match = {
        "type": "match",
        "match_id": 157337251,
        "mode": "Ranked",
        "opened_at": 1,
        "teams": list(teams),
        "ratings": False,
        "ratings_note": "",
        "state": "live",
        "error": None,
    }
    return {"type": "session", "delay_s": delay_s, "header": {**match, **header}, "messages": messages}


def more(*messages: dict) -> dict:
    return {"type": "messages", "messages": messages}


def feed(state: str, **seconds: int) -> dict:
    return {"type": "feed", "state": state, **seconds}


def scene(*messages: dict, steps: list[dict] | None = None, size: tuple[int, int] = (1440, 1000), **changes) -> dict:
    return {
        "page": "index.html",
        "folder": "viewer",
        "look": LOOK,
        "size": size,
        "settings": HOME,
        "messages": messages,
        "steps": steps or [{"at": 1}],
        **changes,
    }


NOT_SENT = "Valve is not sending this match yet, or it is over, trying again by itself"
GAME = [tick(t, 0.5) for t in range(600, NOW_S)] + [tick(NOW_S, 0.562)]
SWINGS = [
    {**message(0.50, 0.50, trigger="End of lanes", team=0), "id": "lanes"},
    {**message(0.322, 0.562, WALKER), "id": "walker"},
    {**message(0.787, 0.378, lead=True), "id": "lead"},
    {**message(0.62, 0.38), "id": "fight", "held": "no objective"},
]
OLD_CARD = {**SWINGS[1], "id": "old", "card": {**SWINGS[1]["card"], "icon": "Shrine Down"}}
OLD_REJUV = {
    "type": "rejuv",
    "t_s": NOW_S - 10,
    "killed_s": NOW_S - 12,
    "killed_by": 1,
    "pickups": [0, 3],
    "claimed_by": 1,
    "revives_used": 0,
    "window_end_s": NOW_S + 170,
}
SPLIT = [{"revives_left": 0, "window_end_s": NOW_S - 20}, {"revives_left": 1, "window_end_s": NOW_S + 130}]
BOTH = [{"revives_left": 1, "window_end_s": NOW_S + 60}, {"revives_left": 2, "window_end_s": NOW_S + 70}]
SCENES = {
    "live": scene(session(*GAME, *SWINGS)),
    "sides": scene(session(*GAME, *SWINGS, teams=("", ""))),
    "delayed": scene(
        session(delay_s=120),
        steps=[{"at": 1}, {"at": 2, "messages": [more(tick(700, 0.3))]}, {"at": 3, "messages": [more(tick(701, 0.7))]}],
    ),
    "not sent yet": scene(
        session(),
        steps=[
            {"at": 1},
            {"at": 2, "messages": [more(feed("waiting", why=NOT_SENT))]},
            {"at": 3, "messages": [more(feed("live"), tick(700, 0.3))]},
        ],
    ),
    "not sent yet, delayed": scene(
        {**session(delay_s=120), "feed": feed("waiting", why=NOT_SENT)},
        steps=[{"at": 1}, {"at": 2, "messages": [more(feed("waiting"))]}],
    ),
    "won": scene(session(*GAME, {"type": "end", "winner": 1})),
    "old": scene(session(*GAME, OLD_REJUV, OLD_CARD)),
    "phone": scene(session(*GAME, *SWINGS), size=(390, 844)),
    "split": scene(session(*GAME, {**OLD_REJUV, "pickups": [1, 2], "buffs": SPLIT})),
    "both": scene(session(*GAME, {**OLD_REJUV, "pickups": [1, 2], "buffs": BOTH})),
    "home comes last": scene(
        session(*GAME, *SWINGS),
        steps=[{"at": 1}, {"at": 2, "messages": [HOME]}],
        settings={"type": "delay", "delay_s": 0},
    ),
    "long name": scene(
        session(*GAME, {"type": "end", "winner": 1}, teams=("Leviathan", "WWWWWWWWWWWW WWWWWWWWWWW")), size=(390, 844)
    ),
    "late": scene(
        session(*GAME),
        steps=[
            {"at": 1},
            {"at": 2, "messages": [more(feed("late", silent_s=34, behind_s=34))]},
            {"at": 3, "messages": [more(tick(NOW_S + 1, 0.55), feed("late", silent_s=0, behind_s=36))]},
            {"at": 4, "messages": [more(feed("live"))]},
            {"at": 5, "messages": [more(feed("paused", silent_s=0))]},
            {"at": 6, "messages": [more(feed("late", silent_s=11, behind_s=11), {"type": "end", "winner": 1})]},
        ],
    ),
    "opened late": scene(
        {**session(*GAME), "feed": {"state": "late", "silent_s": 34, "behind_s": 34}},
        steps=[{"at": 1}, {"at": 2, "messages": [session(*GAME)]}],
    ),
    "missing": scene(session(*GAME, *SWINGS), missing=[ICONS["Walker Down"]]),
}


@cache
def played() -> dict[str, list[dict]]:
    return dict(zip(SCENES, play(list(SCENES.values()))))


def view(name: str, step: int = 0) -> dict:
    return played()[name][step]


def test_the_dial_shows_the_last_second_with_its_clock_and_both_percents():
    seen = view("live")
    assert seen["dial"]["share"] == pytest.approx(0.562, abs=1e-3)
    assert seen["dial"]["low"] == seen["dial"]["high"]  # nothing moved: no lighter part
    assert seen["clock"]["text"] == "35:25" and seen["tab"]["text"].lower() == "live, 35:25"
    assert [p["text"] for p in seen["pct"]] == ["56%", "44%"]
    assert seen["needles"] == 0


def test_nothing_of_the_game_shows_before_the_spoiler_delay_lets_it_through():
    before, first, second = played()["delayed"]
    assert before["dial"] is None and before["pct"] == [None, None] and before["swings"] == []
    assert "spoiler delay is 120 seconds" in before["problem"]["text"]
    assert "35:25" not in before["page"]
    assert (first["dial"]["share"], first["clock"]["text"]) == (pytest.approx(0.3, abs=1e-3), "11:40")
    assert (second["dial"]["share"], second["clock"]["text"]) == (pytest.approx(0.7, abs=1e-3), "11:41")


def test_the_page_says_that_valve_is_not_sending_the_match_yet():
    connecting, waiting, started = played()["not sent yet"]
    assert connecting["problem"]["text"].startswith("Waiting for the broadcast")
    assert waiting["problem"]["text"] == NOT_SENT
    assert started["problem"] is None and started["clock"]["text"] == "11:40"


def test_it_says_so_with_a_spoiler_delay_too_until_the_match_starts():
    waiting, started = played()["not sent yet, delayed"]
    assert waiting["problem"]["text"] == NOT_SENT
    assert "spoiler delay is 120 seconds" in started["problem"]["text"]


def test_the_empty_swings_list_names_the_threshold_of_the_config():
    assert "move the odds by 6 points or more" in view("won")["page"]


def test_a_match_that_ended_says_who_won_on_the_frame():
    assert view("won")["tab"]["text"].lower() == "buff enjoyers won at 35:25"


def test_each_swing_has_its_own_dial_with_the_picture_of_the_stream_card():
    fight, lead, walker, lanes = view("live")["swings"]
    assert [s["title"] for s in (fight, walker, lanes)] == ["Team Fight", "Walker Down", "End of Lanes"]
    assert (walker["dial"]["low"], walker["dial"]["high"]) == (
        pytest.approx(0.322, abs=1e-3),
        pytest.approx(0.562, abs=1e-3),
    )
    assert walker["dial"]["share"] == pytest.approx(0.562, abs=1e-3)
    assert walker["dial"]["picture"] == ICONS["Walker Down"] and lanes["dial"]["picture"] == ICONS["End of Lanes"]
    assert lead["dial"]["picture"] == "buff_enjoyers.png"
    assert fight["dial"]["picture"] is None


def test_a_swing_says_who_gained_from_what_to_what():
    fight, lead, walker, lanes = view("live")["swings"]
    assert walker["odds"] == "Leviathan 32% to 56%"
    assert fight["odds"] == "Buff Enjoyers 38% to 62%"
    assert lead["title"] == "Buff Enjoyers takes the lead in win probability"
    assert lanes["odds"] == "Leviathan 50%, Buff Enjoyers 50%"
    assert view("sides")["swings"][1]["title"] == "Sapphire takes the lead in win probability"
    assert (
        view("sides")["swings"][1]["dial"]["picture"] == ICONS["Archmother"]
    )  # no team picked, so the emblem of the side


def test_a_swing_keeps_its_causes_and_its_kills_and_souls():
    walker = view("live")["swings"][2]
    assert walker["causes"].startswith("Walker +")
    for stat in SWINGS[1]["card"]["stats"]:
        assert " ".join([stat["label"], *stat["text"]]) in walker["text"]


def test_a_match_saved_by_an_older_version_still_opens():
    seen = view("old")
    assert [(s["title"], s["dial"]["picture"]) for s in seen["swings"]] == [("Walker Down", None)]
    assert "Rejuvenators picked up: Leviathan 0, Buff Enjoyers 3" in seen["notes"]["text"]


def test_the_notes_follow_the_buff_of_each_team():
    assert (
        "Leviathan 1, Buff Enjoyers 2. The buff lasts until 37:35 for Buff Enjoyers." in view("split")["notes"]["text"]
    )
    assert (
        "The buff lasts until 36:25 for Leviathan and until 36:35 for Buff Enjoyers." in view("both")["notes"]["text"]
    )
    assert "The buff lasts until 38:15 for Buff Enjoyers." in view("old")["notes"]["text"]


def test_a_match_opened_before_the_list_of_pictures_gets_them_when_it_comes():
    before, after = played()["home comes last"]
    assert before["swings"][2]["dial"]["picture"] is None
    assert after["swings"][2]["dial"]["picture"] == ICONS["Walker Down"]


@pytest.mark.parametrize("name", ["live", "won", "phone", "long name"])
def test_the_dial_its_title_and_its_clock_are_in_the_middle_and_the_title_is_said_once(name):
    seen = view(name)
    boxes = [seen["tab"]["box"], seen["dial"]["box"], seen["clock"]["box"]]
    assert [(b["left"] + b["right"]) / 2 for b in boxes] == pytest.approx([seen["width"][1] / 2] * 3, abs=1)
    assert seen["tab"]["box"]["left"] >= 0 and seen["tab"]["box"]["bottom"] <= seen["dial"]["box"]["top"]
    assert seen["page"].lower().count(seen["tab"]["text"].lower()) == 1


def test_a_picture_that_does_not_load_leaves_the_dial_and_the_text():
    walker = view("missing")["swings"][2]
    assert walker["dial"]["picture"] is None and walker["odds"] == "Leviathan 32% to 56%"


@pytest.mark.parametrize("name", ["live", "phone", "long name"])
def test_the_page_fits_its_width_with_no_tiny_text(name):
    page, window = view(name)["width"]
    assert page <= window
    assert view(name)["small"] == []


@pytest.mark.parametrize("size", [(1360, 900), (900, 900), (390, 844)])
def test_the_name_of_every_hero_of_the_sample_is_whole(size):
    messages = [json.loads(line) for line in SAMPLE.read_text().splitlines()]
    roster = [m for m in messages if m["type"] == "roster"][-1]
    look = "({cut: [...document.querySelectorAll('.roster b')].map((b) => [b.textContent, b.scrollWidth > b.clientWidth])})"
    [[seen]] = play([scene(session(*GAME, roster), size=size, look=look)])

    assert sorted(name for name, _ in seen["cut"]) == sorted(p["hero"] for p in roster["players"])
    assert [name for name, cut in seen["cut"] if cut] == []


def test_the_tracked_sample_shows_a_picture_for_every_objective():
    header, *messages = [json.loads(line) for line in SAMPLE.read_text().splitlines()]
    swings = [m for m in messages if m["type"] == "swing" and m["card"]["cause"] not in TEAM_CAUSES]
    assert swings
    assert {m["card"]["icon"] for m in swings} - {"Team Fight"} <= set(ICONS)
    assert {m["card"]["cause"] for m in messages if m["type"] == "swing" and m["on_air"]} >= set(TEAM_CAUSES) - {
        "Holds the base"
    }  # none in this match


def test_the_viewer_never_says_live_over_an_old_percent():
    live, silent, catching_up, again, paused, won = played()["late"]

    assert live["tab"]["text"] == "LIVE, 35:25" and live["trend"].endswith("over the last minute")
    assert silent["tab"]["text"] == "LATE, 35:25" and silent["trend"] == "No new data for 34 s"
    assert catching_up["tab"]["text"] == "LATE, 35:26" and catching_up["trend"] == "Catching up, 36 s behind"
    assert silent["pct"][0]["opacity"] <= 0.5 and catching_up["pct"][1]["opacity"] <= 0.5
    assert (
        again["tab"]["text"] == "LIVE, 35:26"
        and again["trend"].endswith("over the last minute")
        and again["pct"][0]["opacity"] == 1
    )
    assert paused["tab"]["text"] == "PAUSED, 35:26" and paused["pct"][0]["opacity"] == 1
    assert (
        won["tab"]["text"] == "BUFF ENJOYERS WON AT 35:26"
        and won["trend"].endswith("over the last minute")
        and won["pct"][0]["opacity"] == 1
    )


def test_nothing_moves_when_the_feed_is_late_or_comes_back():
    seen = played()["late"][:5]

    assert [view["problem"] for view in seen] == [None] * 5
    assert [view["dial"]["box"] for view in seen] == [seen[0]["dial"]["box"]] * 5


def test_a_viewer_opened_during_a_stall_says_so_and_the_next_match_starts_fresh():
    late, next_match = played()["opened late"]

    assert late["tab"]["text"] == "LATE, 35:25" and late["trend"] == "No new data for 34 s"
    assert next_match["tab"]["text"] == "LIVE, 35:25" and next_match["trend"].endswith("over the last minute")
