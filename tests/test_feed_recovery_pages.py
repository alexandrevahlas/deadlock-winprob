"""What the panel and the start page say while a feed is lost and after it came back, in a real browser."""

from functools import cache

import pytest

from pages import needs_browser, play
from test_panel_page import GAME, NOW_S, rejuv, scene, status, tick
from test_start_pages import MATCH, RESET, click, start_scene

pytestmark = needs_browser
REASONS = (
    "No connection to Valve",
    "The live server is not answering",
    "Docker is not running",
    "Valve no longer has this match, it may be over",
)
WHY = [f"{reason}, trying again by itself" for reason in REASONS]
NOT_SENT = "Valve is not sending this match yet, or it is over, trying again by itself"
UNSURE = "The % waits until the dead heroes respawn"
LOST = {**MATCH, "why": "", "state": "lost", "error": "The feed did not come back. No connection to Valve."}


def late(silent_s, why=None):
    return status(
        {
            "state": "late",
            "silent_s": silent_s,
            "behind_s": silent_s,
            "on_stream": True,
            **({"why": why} if why else {}),
        }
    )


def gap(from_s, to_s):
    return {"type": "gap", "from_s": from_s, "to_s": to_s}


SCENES = {
    "reasons": scene(*GAME, status(), steps=[
        {"at": 1, "messages": [late(12)]},
        *[{"at": 2 + i, "messages": [late(34, why)]} for i, why in enumerate(WHY)],
        {"at": 7, "messages": [status()]},
    ]),
    "not sent yet": scene(steps=[{"at": 1, "messages": [status({"state": "waiting", "why": NOT_SENT})]}, {"at": 2, "messages": [status({"state": "waiting"})]}]),
    "unsure": scene(*GAME, status({"state": "late", "silent_s": 0, "behind_s": 0, "on_stream": True, "why": UNSURE})),
    "hole": scene(*GAME, status(), steps=[
        {"at": 1, "messages": [gap(NOW_S, NOW_S), gap(NOW_S, NOW_S + 1), tick(NOW_S + 1, 0.5)]},
        {"at": 2, "messages": [gap(1702, 1762), tick(1762, 0.5)]},
        {"at": 3, "messages": [gap(2000, 2065), tick(2065, 0.5)]},
        {"at": 4, "messages": [gap(2065, 2067), tick(2067, 0.5)]},
        {"at": 5, "messages": [RESET]},
    ]),
    "hole told to a panel opened late": scene(*GAME, gap(NOW_S, NOW_S + 60), tick(NOW_S + 60, 0.5), status()),
    "rejuvenator from before the hole": scene(*GAME, rejuv(NOW_S, [None, None], [0, 3])),
    "start": start_scene(
        {}, {"messages": [{**MATCH, "why": WHY[0]}]}, {"messages": [{**MATCH, "why": ""}]}, {"messages": [LOST]},
        {"run": click("again")}, {"messages": [{**MATCH, "why": ""}]},
    ),
    "over": start_scene(
        {"messages": [{**MATCH, "why": "", "state": "ended"}]}, {"messages": [{**MATCH, "why": "", "match_id": None, "state": "none"}]},
    ),
}  # fmt: skip


@cache
def played() -> dict[str, list[dict]]:
    return dict(zip(SCENES, play(list(SCENES.values()))))


def test_the_panel_says_why_the_feed_is_lost_and_that_it_tries_by_itself():
    silent, *lost, back = [seen["feed"] for seen in played()["reasons"]]

    assert "trying again" not in silent["text"]
    for seen, why in zip(lost, WHY, strict=True):
        assert why in seen["text"] and "34 s" in seen["text"]
    assert back is None


def test_the_panel_says_that_valve_is_not_sending_the_match_yet():
    assert [seen["feed"]["text"] for seen in played()["not sent yet"]][-2:] == [NOT_SENT, "Waiting for the game"]


def test_the_panel_says_what_the_percentage_waits_for():
    assert played()["unsure"][0]["feed"]["text"] == UNSURE  # and no word of the 0 s it is behind


def test_the_panel_says_which_minutes_were_missed():
    nothing, one, two, three, following = [seen["page"] for seen in played()["hole"]]

    assert "was missed" not in nothing  # a new connection that skipped no second
    assert "28:22 to 29:22 was missed: a Mid Boss or a Rejuvenator then is not counted." in one
    assert "33:20 to 34:25 was missed, and 1 part before it: a Mid Boss or a Rejuvenator then is not counted." in two
    assert "34:25 to 34:27 was missed, and 2 parts before it: a Mid Boss or a Rejuvenator then is not counted." in three
    assert two.count("was missed") == three.count("was missed") == 1  # one sentence, however many cuts
    assert "was missed" not in following


def test_a_panel_opened_after_the_cut_says_it_too():
    assert (
        "was missed: a Mid Boss or a Rejuvenator then is not counted."
        in played()["hole told to a panel opened late"][0]["page"]
    )


def test_the_panel_gives_no_time_for_a_rejuvenator_from_before_the_hole():
    page = played()["rejuvenator from before the hole"][0]["page"]

    assert "Rejuvenator picked up, time left not known" in page and "no Rejuvenator picked up yet" not in page


def test_the_start_page_says_why_and_offers_to_try_again_only_once_the_match_is_lost():
    live, trying, back, lost, clicked, again = [seen["page"] for seen in played()["start"]]

    assert WHY[0] in trying and "trying again" not in live + back + lost
    assert "The feed did not come back. No connection to Valve." in lost
    assert ["Try again" in page for page in (live, trying, back, lost, again)] == [False, False, False, True, False]


def test_the_button_asks_for_the_same_match():
    assert played()["start"][-1]["sent"] == [{"cmd": "again", "confirmed": []}]


@pytest.mark.parametrize("moment", [0, 1])
def test_a_match_that_is_over_has_no_such_button(moment):
    assert "Try again" not in played()["over"][moment]["page"]
