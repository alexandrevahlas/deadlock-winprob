"""The type of match beside its id in the viewer. The feed knows best, then the public list, and what neither
says is left out: a ranked match must never be described as a private one."""

import threading

import pytest

from deadlock_winprob import watch
from deadlock_winprob.viewer_session import Session, load_session
from pages import needs_browser, play
from test_viewer import Api, files, follow, viewer_for, with_pages  # noqa: F401 -- files is a fixture
from test_viewer_dial import NOW_S, more, scene, session, tick
from test_viewer_page import call, needs_node
from viewer_feed import entity, match_feed

MATCH = 158000001
OPEN = {"cmd": "open", "match_id": MATCH}


def feed_with(*modes: tuple[float, int | None]):
    """The usual feed, with the match mode in its game rules from each of the given seconds."""
    left = list(modes)
    for event in match_feed():
        while left and event.name == "tick_end" and event.received >= left[0][0]:
            at, mode = left.pop(0)
            yield entity("game_rules_proxy", "update", at, 60, match_mode=mode)
        yield event


def modes_sent(seen: list[dict]) -> list[dict]:
    return [m for m in seen if m["type"] == "mode"]


def test_a_recording_takes_the_mode_of_its_feed(files, tmp_path):  # noqa: F811
    recording = tmp_path / f"{MATCH}.jsonl.gz"
    list(watch.recorded(feed_with((0, 4)), recording, threading.Event()))
    viewer = viewer_for(files, Api())

    async def follow_it(page):
        viewer.open(MATCH, recording=recording, speed=1000)
        await page.until(lambda: page.shown and page.shown[-1]["type"] == "end")
        assert modes_sent(page.shown) == [{"type": "mode", "mode": "Ranked"}]

    with_pages(viewer, follow_it)


# The feed


@pytest.mark.parametrize("number, mode", [(1, "Unranked"), (2, "Private lobby"), (4, "Ranked")])
def test_the_mode_of_the_feed_reaches_the_page_once_and_before_the_first_second(files, number, mode):  # noqa: F811
    _, seen = follow(viewer_for(files, Api(), lambda url: feed_with((0, number), (5, number), (9, 0))), OPEN)

    assert modes_sent(seen) == [{"type": "mode", "mode": mode}]
    kinds = [m["type"] for m in seen]
    assert kinds.index("mode") < kinds.index("tick")


def test_a_mode_that_is_not_set_yet_is_not_sent(files):  # noqa: F811
    _, seen = follow(viewer_for(files, Api(), lambda url: feed_with((0, None), (1, 0), (5, 2))), OPEN)

    assert modes_sent(seen) == [{"type": "mode", "mode": "Private lobby"}]


@pytest.mark.parametrize("feed", [match_feed, lambda: feed_with((0, 9))])
def test_a_feed_without_the_mode_or_with_one_that_has_no_name_sends_none(files, feed):  # noqa: F811
    _, seen = follow(viewer_for(files, Api(), lambda url: feed()), OPEN)

    assert modes_sent(seen) == [] and seen[-1]["type"] == "end"


def test_the_mode_waits_for_the_spoiler_delay_and_stays_with_a_saved_match(tmp_path):
    header = {"type": "match", "match_id": 5, "mode": None, "opened_at": 1.0, "state": "live", "teams": ["", ""]}
    told = {"type": "mode", "mode": "Private lobby"}
    kept = Session(header, tmp_path, delay_s=30)
    kept.publish(told, now=100)
    kept.publish({"type": "tick", "t_s": 1, "p_team0": 0.5}, now=100)

    assert kept.release(now=129) == []
    assert kept.release(now=131)[0] == told
    kept.close()
    assert load_session(tmp_path / "5.jsonl").shown[0] == told


# The words


@needs_node
@pytest.mark.parametrize(
    "known, words",
    [
        ({"mode": "Ranked"}, "Match 7, Ranked"),
        ({"mode": "Unranked"}, "Match 7, Unranked"),
        ({"mode": None}, "Match 7"),  # not in the list, or the list could not be read
        ({"mode": "Unknown mode"}, "Match 7"),  # in the list, which gives no mode
        ({"mode": None, "fed": "Ranked"}, "Match 7, Ranked"),  # a ranked match below the top 200
        ({"mode": None, "fed": "Private lobby"}, "Match 7, Private lobby"),
        ({"mode": "Unknown mode", "fed": "Unranked"}, "Match 7, Unranked"),
        ({"mode": "Unranked", "fed": "Ranked"}, "Match 7, Ranked"),
    ],
)
def test_the_type_of_the_match_is_beside_its_id_when_it_is_known(known, words):
    assert call(("matchText", {"match_id": 7, **known})) == [words]


@needs_browser
def test_the_followed_match_on_the_page():
    fed = {"type": "mode", "mode": "Private lobby"}
    scenes = [
        scene(session(tick(NOW_S, 0.5), mode=None), steps=[{"at": 1}, {"at": 2, "messages": [more(fed)]}]),
        scene(session(fed, tick(NOW_S, 0.5), mode=None, state="saved")),
    ]
    (unknown, told), (reopened,) = ([step["page"] for step in steps] for steps in play(scenes))

    assert "Match 157337251" in unknown and "Match 157337251," not in unknown
    assert "Match 157337251, Private lobby" in told and "Match 157337251, Private lobby" in reopened
    for page in (unknown, told, reopened):
        assert "public list" not in page and "calibrated" not in page
        assert "Joined at 35:25." in page
