"""A lost feed comes back by itself: the whole program, over its real WebSockets, with a
live server that the test cuts, stops and starts.

What the pages hear, on top of test_start.py and test_late_feed.py:
- the panel's status has {"feed": {"state": "late", "why", ...}}, why being a sentence the page shows as it is: the
  reason and "trying again by itself" while the feed is lost, then UNSURE while the seconds of the match are
  unsure (test_after_a_cut.py). A late state without it is one that needs no word;
- the start page's match message has "why" too while the feed is lost, "" else;
- the start page sends {"cmd": "again"} to open the match that was lost once more.
"""

import asyncio
import gzip
import json
import threading
import time
import urllib.parse
from types import SimpleNamespace

import pytest
from live_fixtures import boss_killed, building, buildings, end, pawn, rejuv, stream, tick_end, ticks
from live_server import LiveServer
from test_after_a_cut import HERO, rejoined
from test_delivery import LOOSE, MODEL
from test_start import (  # noqa: F401
    CARD,
    FIRST,
    SECOND,
    WALKER_DOWN,
    Api,
    Desk,
    card,
    card_is,
    files,
    match_is,
    status,
    tick_at,
)
from test_viewer import free_port

from deadlock_winprob import (
    feed_clock,
    stream_server,
)
from deadlock_winprob import (
    live_events as live_module,
)
from deadlock_winprob import (
    viewer as viewer_module,
)
from deadlock_winprob import (
    watch as watch_module,
)
from deadlock_winprob.delivery import pipeline
from deadlock_winprob.live_events import read_recording
from deadlock_winprob.preflight import WatchError
from deadlock_winprob.start import MatchScreen, Start

GAME = stream({130.0: WALKER_DOWN}, until=200.0)[:-1]  # one card at 2:20, still live
TRYING = ", trying again by itself"
NO_SERVER, NO_VALVE, NO_DOCKER = "The live server is not answering", "No connection to Valve", "Docker is not running"
UNSURE = "The % waits until the dead heroes respawn"


@pytest.fixture
def live(monkeypatch):
    """The live server, with tries that follow each other quickly and a silence that is late at once."""
    server = LiveServer()
    server.use(monkeypatch)
    monkeypatch.setattr(live_module, "RECONNECT_WAIT_S", 0.2)
    monkeypatch.setattr(live_module, "SLOW_RECONNECT_WAIT_S", 0.2)
    for name, seconds in {"LATE_S": 0.4, "LIVE_S": 0.3, "USUAL_LAG_S": 0.2, "SILENT_S": 0.4}.items():
        monkeypatch.setattr(feed_clock, name, seconds)
    yield server
    server.stop()


class Counted(Api):
    """The deadlock-api, with an address in the shape of Valve's for each match."""

    def spectate(self, match_id):
        self.spectated += 1
        return f"http://dist1-ord1.steamcontent.com/tv/{match_id}_1"


def evening(files, live, play, start_server=lambda: None):
    """Run the program as `winprob start` does, with its own live client, and play(desk) against its pages.
    Gives the deadlock-api, which counts the spectates."""
    api = Counted()

    async def go():
        desk, ready = Desk(free_port(), free_port()), asyncio.Event()
        desk.program = Start(files, api, api.spectate, start_server=start_server)
        desk.program.config = LOOSE
        desk.running = asyncio.create_task(desk.program.serve(desk.port, desk.viewer_port, ready.set))
        try:
            await asyncio.wait_for(ready.wait(), 5)
            await asyncio.wait_for(play(desk), 30)
        finally:
            live.answers = True
            for page in desk.pages:
                await page.ws.close()
            desk.running.cancel()
            await asyncio.gather(desk.running, return_exceptions=True)

    asyncio.run(go())
    return api


async def opened(desk, live, events=GAME, **fields):
    """The three pages, with the match open and its events played."""
    live.next.append(events)
    pages = [await desk.page(name) for name in ("start", "panel", "overlay")]
    await desk.open(pages[0], FIRST, **fields)
    for page in pages[1:]:
        await page.until(tick_at(199))
    return pages


def feed_is(state, why=None):
    text = why if why in (None, UNSURE) else why + TRYING
    return lambda m: status(m) and m["feed"]["state"] == state and (text is None or m["feed"].get("why") == text)


def told(why):
    return lambda m: m["type"] == "match" and m["why"] == why + TRYING


def back(at=230.0, until=240.0, **snap):
    return rejoined(at=at, **snap) + ticks(at + 0.25, until)


async def lost_for_good(start, live, monkeypatch):
    """Cut the feed and give up on it as soon as the page says why. The next match has all its time again."""
    live.unavailable = "Demo not available: error sending request for url (x)"
    live.cut()
    await start.until(told(NO_VALVE))
    limit = live_module.GIVE_UP_AFTER_S
    monkeypatch.setattr(live_module, "GIVE_UP_AFTER_S", 0)
    lost = await start.until(match_is("lost"))
    monkeypatch.setattr(live_module, "GIVE_UP_AFTER_S", limit)
    live.unavailable = ""
    return lost


async def eventually(found):
    for _ in range(500):
        if found():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("not within 5 s")


# The match comes back


@pytest.mark.parametrize("lost", ["closed", "error"])
def test_a_lost_feed_comes_back_to_the_same_match_without_a_new_spectate(files, live, lost):
    async def play(desk):
        start, panel, overlay = await opened(desk, live)
        live.unavailable = (
            "Demo not available: error sending request for url (http://dist1-ord1.steamcontent.com/tv/1/sync)"
        )
        if lost == "error":
            live.send(live_module.RawEvent("error", "http client error", 0.0))
        live.cut()
        await panel.until(feed_is("late", NO_VALVE))
        await start.until(told(NO_VALVE))
        place = len(panel.seen)
        live.next.append(back())
        live.unavailable = ""
        await panel.until(feed_is("live"), after=place)
        for page in (panel, overlay):
            await page.until(tick_at(239))
        await asyncio.sleep(0.6)  # nothing new comes, so it is late again, for no reason that is known
        assert "why" not in panel.of("status")[-1]["feed"]
        assert start.of("match")[-1]["why"] == "" and start.of("match")[-1]["state"] == "live"
        for page in (start, panel, overlay):
            assert not page.of("reset") and not page.of("end")
        assert "lost" not in [m["state"] for m in start.of("match")]

    api = evening(files, live, play)

    asked = [urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["broadcast_url"][0] for url in live.urls]
    assert api.spectated == 1
    assert len(asked) >= 3 and set(asked) == {f"http://dist1-ord1.steamcontent.com/tv/{FIRST}_1"}
    names = [e.name for e in read_recording(files.recordings / f"{FIRST}.jsonl.gz")]
    assert (
        names.count("message") == 2 and live_module.TROUBLE not in names
    )  # one recording holds both parts, and only the match


def test_what_the_caster_chose_and_the_card_that_waits_are_the_same_after_a_cut(files, live):
    async def play(desk):
        first = await desk.page("panel")
        await first.send("mode", value="manual")
        await first.send("delay", value=0.5)
        start, panel, overlay = await opened(desk, live, teams=["Leviathan", "Cloud9"])
        await panel.until(card_is("waiting"))
        chosen, places = panel.of("settings")[-1], [len(page.seen) for page in (start, panel, overlay)]
        live.next.append(back())
        live.cut()
        await overlay.until(tick_at(239))
        for page, place in zip((start, panel, overlay), places):
            assert not [
                m["type"] for m in page.seen[place:] if m["type"] in ("reset", "settings", "end", "swing", "teams")
            ]
        late = await desk.page("panel")
        await late.until(status)
        assert (
            late.of("settings") == [chosen]
            and chosen["team_names"] == ["Leviathan", "Cloud9"]
            and chosen["delay_s"] == 0.5
        )
        assert panel.of("status")[-1]["cards"][CARD]["state"] == "waiting"
        await panel.send("send", value=CARD)
        assert (await overlay.until(card))["id"] == CARD

    evening(files, live, play)


def test_the_overlay_gets_no_card_for_what_happened_in_the_cut(files, live):
    async def play(desk):
        _, panel, overlay = await opened(desk, live, stream(until=200.0)[:-1])
        live.next.append(back(until=290.0, missing=(json.loads(WALKER_DOWN[0].data)["entity_index"],)))
        live.cut()
        await overlay.until(tick_at(289))
        assert panel.of("gap") == [{"type": "gap", "from_s": 200, "to_s": 230}]
        assert not panel.of("swing") and not overlay.of("swing")

    evening(files, live, play)


def test_the_card_on_screen_when_the_feed_goes_finishes(files, live, tmp_path):
    config = files.stream_config.read_text().replace("card_s = 8", "card_s = 5")
    files.stream_config = tmp_path / "stream.toml"
    files.stream_config.write_text(config)

    async def play(desk):
        _, panel, _ = await opened(desk, live)
        await panel.until(card_is("on air"))
        live.stop()
        await panel.until(feed_is("late"))
        assert panel.of("status")[-1]["cards"][CARD]["state"] == "on air"
        await panel.until(card_is("aired"))

    evening(files, live, play)


# The live server


def test_a_live_server_that_stopped_is_started_again_once(files, live):
    starts = []

    def start_server():
        starts.append(threading.current_thread())
        if len(starts) == 2:  # the first one opened the match
            live.next.append(back())
            live.start()

    async def play(desk):
        _, panel, _ = await opened(desk, live)
        live.stop()
        await panel.until(tick_at(239))

    evening(files, live, play, start_server)

    assert len(starts) == 2


def test_with_docker_closed_it_says_so_and_goes_on_trying(files, live, monkeypatch):
    monkeypatch.setattr(live_module, "RESTART_EVERY_S", 0.2)
    docker = {"open": True}

    def start_server():
        if not docker["open"]:
            raise WatchError("Docker is not running: start Docker Desktop, then try again.")

    async def play(desk):
        start, panel, _ = await opened(desk, live)
        docker["open"] = False
        live.stop()
        await panel.until(feed_is("late", NO_DOCKER))
        await start.until(told(NO_DOCKER))
        docker["open"] = True
        await panel.until(feed_is("late", NO_SERVER))
        live.next.append(back())
        live.start()
        await panel.until(tick_at(239))

    evening(files, live, play, start_server)


# Until the % can be trusted


@pytest.fixture
def never_silent(monkeypatch):
    """Only the dead hero makes the feed late, not a computer that is slow to send the match."""
    for name in ("LATE_S", "LIVE_S"):
        monkeypatch.setattr(feed_clock, name, 30)


def test_the_feed_is_late_until_the_hero_dead_after_the_cut_is_back(files, live, never_silent):
    async def play(desk):
        _, panel, _ = await opened(desk, live)
        place = len(panel.seen)
        live.next.append(back(health={HERO: 0}))
        live.cut()
        await panel.until(feed_is("late", UNSURE), after=place)
        await panel.until(tick_at(239), after=place)
        assert panel.of("status")[-1]["feed"]["state"] == "late"
        live.send(pawn(240.25, HERO, 2, health=800), *ticks(240.25, 242.0))
        await panel.until(feed_is("live"), after=panel.seen.index(await panel.until(tick_at(239))))

    evening(files, live, play)


@pytest.mark.parametrize("delay", [0, 1])
def test_the_line_stays_off_the_stream_for_exactly_the_unsure_seconds(files, live, never_silent, delay):
    """An overlay hears {"type": "late", "late"} before the first second it must not show."""

    async def play(desk):
        _, panel, overlay = await opened(desk, live)
        await panel.send("delay", value=delay)
        await overlay.until(tick_at(199))
        live.next.append(back(health={HERO: 0}))
        live.cut()
        await overlay.until(tick_at(239))
        live.send(pawn(240.25, HERO, 2, health=800), *ticks(240.25, 242.0))
        sure = overlay.seen.index(await overlay.until(tick_at(240)))
        await overlay.until(lambda m: m == {"type": "late", "late": False}, sure)  # after it, so no old % comes back
        shown, late = {}, False
        for message in overlay.seen:
            late = message["late"] if message["type"] == "late" else late
            if message["type"] == "tick":
                shown[message["t_s"]] = not late
        assert not any(shown[t] for t in range(230, 240)) and shown[199]

    evening(files, live, play)


@pytest.mark.parametrize("how", ["again", "by its id", "stopped, then by its id", "another match"])
def test_a_percentage_that_is_old_when_the_match_is_opened_again_does_not_look_live(files, live, monkeypatch, how):
    """What was the best second of the match still is, so what Valve had when it was lost is old. Another
    match has its own."""

    async def play(desk):
        start, panel, _ = await opened(desk, live)
        await lost_for_good(start, live, monkeypatch)
        await asyncio.sleep(4)
        monkeypatch.setattr(feed_clock, "LATE_S", 2)
        live.next.append(back(at=200.25, until=201.0))  # what Valve had when the feed was lost
        if how == "stopped, then by its id":
            await start.send("stop")
            await start.until(match_is("none"))
        after = len(panel.seen)
        if how == "again":
            await start.send("again")
        else:
            await start.send("open", match_id=SECOND if how == "another match" else FIRST)
        await panel.until(tick_at(200), after)
        await asyncio.sleep(0.1)
        states = {m["feed"]["state"] for m in panel.of("status", after)} - {"waiting", "ended"}
        assert states == ({"live"} if how == "another match" else {"late"})

    evening(files, live, play)


def test_an_overlay_opened_after_the_cut_gets_no_countdown_from_before_it(files, live):
    boss = {150.0: [boss_killed(150.0, 4, None, HERO)], 155.0: [rejuv(155.0, HERO, 2, 2)]}

    async def play(desk):
        _, panel, overlay = await opened(desk, live, stream(boss, until=200.0)[:-1])
        assert overlay.of("rejuv")[-1]["buffs"][0]
        live.next.append(back())
        live.cut()
        for page in (panel, overlay):
            await page.until(tick_at(239))
        later = await desk.page("overlay")
        await later.until(tick_at(239))
        for page in (panel, overlay, later):
            assert page.of("rejuv")[-1]["buffs"] == [None, None]

    evening(files, live, play)


def test_the_reason_of_the_match_before_does_not_reach_the_next_one(files, live):
    async def play(desk):
        start, panel, _ = await opened(desk, live)
        before = MatchScreen(desk.program, desk.program.match)
        live.next.append(GAME)
        await start.send("open", match_id=SECOND, confirmed=["live"])
        await panel.until(tick_at(199), await panel.switched())
        before.trouble(NO_VALVE + TRYING)
        assert "why" not in (await panel.until(feed_is("late"), await panel.switched()))["feed"]
        assert start.of("match")[-1]["why"] == ""

    evening(files, live, play)


# Leaving during the tries


@pytest.mark.parametrize("answers", [True, False], ids=["between two tries", "while the live server says nothing"])
@pytest.mark.parametrize("leave", ["another match", "stop", "close the program"])
def test_leaving_a_lost_match_works_at_once(files, live, monkeypatch, leave, answers):
    async def play(desk):
        start, panel, overlay = await opened(desk, live)
        monkeypatch.setattr(live_module, "RECONNECT_WAIT_S", 5 if answers else 0.05)
        live.answers = answers
        tries = len(live.urls)
        if answers:
            live.unavailable = "Demo not available: error sending request for url (x)"
        live.cut()
        await (panel.until(feed_is("late")) if answers else eventually(lambda: len(live.urls) > tries))
        began, places = time.monotonic(), [len(page.seen) for page in (panel, overlay)]
        live.unavailable, live.answers = "", True
        if leave == "close the program":
            desk.running.cancel()
            await asyncio.gather(desk.running, return_exceptions=True)
        elif leave == "stop":
            place = len(start.seen)
            await start.send("stop", confirmed=["live"])
            await start.until(match_is("none"), after=place)
        else:
            live.next.append(stream(until=20.0)[:-1])
            await desk.open(start, SECOND, confirmed=["live"])
            after = await panel.switched()
            await panel.until(feed_is("late"), after=panel.seen.index(await panel.until(tick_at(19), after)))
            assert "why" not in panel.of("status")[-1]["feed"]  # that was the match before
        recording = files.recordings / f"{FIRST}.jsonl.gz"
        await eventually(lambda: closed(recording))
        assert time.monotonic() - began < 10
        await asyncio.sleep(0.3)
        for page, place in zip((panel, overlay), places):
            assert not [
                m for m in page.seen[place:] if m["type"] in ("end", "swing") or (m["type"] == "tick" and m["t_s"] > 20)
            ]

    evening(files, live, play)


def closed(recording) -> bool:
    """A recording that was not closed has no gzip trailer."""
    try:
        with gzip.open(recording, "rb") as f:
            f.read()
    except EOFError:
        return False
    return True


# Over, or lost for good


@pytest.mark.parametrize("end_events", [
    [end()],
    [building("boss_tier3", 201.0, 1308, 3, 0, 1), *ticks(201.0, 210.0), building("boss_tier3", 210.25, 1308, 3, 0, 5000),
     *ticks(210.25, 215.0), building("boss_tier3", 215.25, 1308, 3, 0, 0), *ticks(215.25, 216.0)],
], ids=["Valve's end", "a Core that fell"])  # fmt: skip
def test_a_match_that_is_over_is_not_opened_again(files, live, end_events):
    async def play(desk):
        start, panel, _ = await opened(desk, live)
        live.send(*end_events)
        await start.until(match_is("ended"))
        await panel.until(lambda m: m["type"] == "end")
        live.cut()
        await asyncio.sleep(0.6)
        assert start.of("match")[-1]["state"] == "ended" and start.of("match")[-1]["error"] == ""
        assert ("winner" in panel.of("end")[0]) == (len(end_events) > 1)

    evening(files, live, play)

    assert len(live.urls) == 1


def test_an_end_that_fell_in_the_cut_is_the_end_without_a_winner_or_an_error(files, live):
    async def play(desk):
        start, panel, _ = await opened(desk, live)
        live.next.append([*back(), end()])
        live.cut()
        await start.until(match_is("ended"))
        await panel.until(lambda m: m["type"] == "end")
        assert panel.of("end") == [{"type": "end"}]
        assert start.of("match")[-1]["error"] == ""

    evening(files, live, play)


def test_try_again_opens_the_lost_match_with_the_same_choices_and_takes_no_spectate(files, live, monkeypatch):
    async def play(desk):
        start, panel, _ = await opened(desk, live, teams=["Leviathan", "Cloud9"], night_shift=False)
        await panel.send("delay", value=0.25)
        lost = await lost_for_good(start, live, monkeypatch)
        assert lost["why"] == ""  # it no longer tries
        assert lost["error"].startswith("The feed did not come back") and NO_VALVE in lost["error"]
        assert panel.of("end")[0]["error"] == lost["error"]
        live.next.append(back())
        await start.send("again")
        await start.send("again")  # a double click
        await panel.until(tick_at(239), after=await panel.switched())
        assert (start.of("match")[-1]["match_id"], start.of("match")[-1]["state"], start.of("match")[-1]["error"]) == (
            FIRST,
            "live",
            "",
        )
        assert (panel.of("settings")[-1]["team_names"], panel.of("settings")[-1]["delay_s"]) == (
            ["Leviathan", "Cloud9"],
            0.25,
        )
        assert desk.program.match.night_shift is False
        assert len(panel.of("reset")) == 1  # one match opened for the two clicks

    assert evening(files, live, play).spectated == 1


def test_try_again_with_a_dead_hero_keeps_the_line_off_until_they_are_back(files, live, never_silent, monkeypatch):
    async def play(desk):
        start, panel, overlay = await opened(desk, live)
        await lost_for_good(start, live, monkeypatch)
        live.next.append(back(at=700.0, until=710.0, health={HERO: 0}))
        await start.send("again")
        place, after = await overlay.switched(), await panel.switched()
        await panel.until(feed_is("late", UNSURE), after)
        await overlay.until(tick_at(709), place)
        live.send(pawn(710.25, HERO, 2, health=800), *ticks(710.25, 712.0))
        sure = overlay.seen.index(await overlay.until(tick_at(710), place))
        await overlay.until(lambda m: m == {"type": "late", "late": False}, sure)
        before = overlay.seen[place : overlay.seen.index(overlay.of("tick", place)[0])]
        assert {"type": "late", "late": True} in before and {"type": "late", "late": False} not in overlay.seen[
            place:sure
        ]
        await panel.until(feed_is("live"), after)

    assert evening(files, live, play).spectated == 1


@pytest.mark.parametrize("listed", [False, True], ids=["address of 2 hours ago", "also in the public list"])
def test_try_again_with_an_old_address_takes_no_spectate_and_asks_nothing(files, live, monkeypatch, listed):
    async def play(desk):
        start, panel, _ = await opened(desk, live)
        await lost_for_good(start, live, monkeypatch)
        address, at = desk.program.viewer.addresses[FIRST]
        desk.program.viewer.addresses[FIRST] = (address, at - 2 * 3600)
        files.spectate_log.write_text("".join(json.dumps(time.time()) + "\n" for _ in range(6)))  # none left this hour
        if listed:
            monkeypatch.setattr(
                viewer_module, "open_broadcasts", lambda get: {FIRST: "http://dist1-ord1.steamcontent.com/tv/listed"}
            )
        live.next.append(back())
        await start.send("again")
        await panel.until(tick_at(239), after=await panel.switched())
        assert not start.of("ask")
        assert ("listed" in live.urls[-1]) == listed

    assert evening(files, live, play).spectated == 1


@pytest.mark.parametrize("state", ["none", "live", "ended"])
def test_try_again_does_nothing_unless_a_match_is_lost(files, live, state):
    async def play(desk):
        if state == "none":
            start = await desk.page("start")
        else:
            start, *_ = await opened(desk, live, GAME if state == "live" else [*GAME, end()])
            await start.until(match_is(state))
        await start.send("again")
        await asyncio.sleep(0.3)
        assert start.of("match")[-1]["state"] == state

    evening(files, live, play)

    assert len(live.urls) == (0 if state == "none" else 1)


# The rest of the program


def test_a_match_without_a_cut_says_the_same_as_before(files, live, monkeypatch):
    monkeypatch.setattr(feed_clock, "LATE_S", 10)
    events = [*GAME, end()]

    async def play(desk):
        start, panel, overlay = await opened(desk, live, events)
        expected = list(pipeline(events, MODEL, LOOSE))
        for page in (panel, overlay):
            await page.until(lambda m: m["type"] == "end")
            assert [m for m in page.seen if m["type"] not in ("pages", "settings", "teams", "status")] == expected
        assert not [m for m in panel.of("status") if "why" in m["feed"]]
        assert {m["why"] for m in start.of("match")} == {""}

    evening(files, live, play)


NOT_SENT = "Valve is not sending this match yet, or it is over"
NEVER_SENT = "Valve will probably not send this match"
NOT_THERE = "Demo not available: HTTP status client error (404 Not Found) for url (http://dist1-ord1.steamcontent.com/tv/1/sync)"


def test_a_match_opened_before_valve_sends_it_says_so_and_begins_by_itself(files, live, monkeypatch):
    async def play(desk):
        live.unavailable = NOT_THERE
        start, panel, overlay, viewer = [await desk.page(name) for name in ("start", "panel", "overlay", "ws")]
        await desk.open(start, FIRST)
        await start.until(told(NOT_SENT))
        await panel.until(feed_is("waiting", NOT_SENT))
        await viewer.send("open", match_id=FIRST)
        await eventually(
            lambda: (
                viewer.of("messages")
                and viewer.of("messages")[-1]["messages"]
                == [{"type": "feed", "state": "waiting", "why": NOT_SENT + TRYING}]
            )
        )
        assert not panel.of("end") and not (files.recordings / f"{FIRST}.jsonl.gz").exists()
        assert not any(m.get("late") for m in overlay.of("late"))
        assert not live.urls and set(live.asked) == {f"http://dist1-ord1.steamcontent.com/tv/{FIRST}_1/sync"}
        monkeypatch.setattr(live_module, "NEVER_SENT_AFTER_S", 0)
        await start.until(told(NEVER_SENT))
        await panel.until(feed_is("waiting", NEVER_SENT))
        live.next += [GAME, GAME]
        live.unavailable = ""
        for page in (panel, overlay):
            await page.until(tick_at(199))
        assert start.of("match")[-1]["why"] == "" and start.of("match")[-1]["state"] == "live"
        await eventually(lambda: desk.program.viewer.session.on_page.last is not None)
        assert "why" not in desk.program.viewer.session.feed

    assert evening(files, live, play).spectated == 1


def test_a_match_that_valve_never_sends_is_lost_and_can_be_tried_again(files, live, monkeypatch):
    limit = live_module.GIVE_UP_AFTER_S
    monkeypatch.setattr(live_module, "GIVE_UP_AFTER_S", 1)
    monkeypatch.setattr(live_module, "NEVER_SENT_AFTER_S", 0)

    async def play(desk):
        live.unavailable = NOT_THERE
        start, panel, viewer = [await desk.page(name) for name in ("start", "panel", "ws")]
        await desk.open(start, FIRST)
        await viewer.send("open", match_id=FIRST)
        lost = await start.until(match_is("lost"))
        assert (lost["why"], lost["error"]) == ("", NEVER_SENT + ".")
        assert (await panel.until(lambda m: m["type"] == "end"))["error"] == NEVER_SENT + "."
        await eventually(
            lambda: any(
                m == {"type": "end", "error": NEVER_SENT + "."}
                for sent in viewer.of("messages")
                for m in sent["messages"]
            )
        )
        monkeypatch.setattr(live_module, "GIVE_UP_AFTER_S", limit)
        live.unavailable = ""
        live.next.append(GAME)
        await start.send("again")
        await panel.until(tick_at(199), after=await panel.switched())

    assert evening(files, live, play).spectated == 1


def test_the_viewer_comes_back_too_and_shows_the_hole(files, live):
    async def play(desk):
        viewer = await desk.page("ws")
        live.next += [GAME, back()]
        await viewer.send("open", match_id=FIRST)

        def shown(kind):
            return [m for sent in viewer.of("messages") for m in sent["messages"] if m["type"] == kind]

        await eventually(lambda: shown("tick") and shown("tick")[-1]["t_s"] >= 199)
        live.cut()
        await eventually(lambda: shown("tick")[-1]["t_s"] >= 239)
        assert shown("gap") == [{"type": "gap", "from_s": 200, "to_s": 230}] and not shown("end")
        session = desk.program.viewer.session
        assert "trouble" not in session.path.read_text() and session.on_page.state(time.monotonic())["state"] in (
            "live",
            "late",
        )

    assert evening(files, live, play).spectated == 1


@pytest.fixture
def watched(files, live, monkeypatch, tmp_path):
    """Runs `winprob watch` with its own live client, and serve_match in place of its pages."""

    def run(serve_match, start_server=lambda: None):
        live.next = live.next or [GAME]
        monkeypatch.setattr(live_module, "GIVE_UP_AFTER_S", 3)
        monkeypatch.setattr(watch_module, "serve_match", serve_match)
        monkeypatch.setattr(watch_module, "ensure_container", start_server)
        monkeypatch.setattr(watch_module, "spectate_logged", lambda *args: "http://dist1-ord1.steamcontent.com/tv/5_1")
        monkeypatch.setattr(watch_module, "RECORDINGS", tmp_path / "recordings")
        return watch_module.watch(5, files.model, port=0, open_pages=False)

    return run


def test_watch_starts_the_live_server_again_too(watched, live):
    starts, seen = [], []

    def start_server():
        starts.append(1)
        if len(starts) == 2:
            live.next.append([*back(), end()])
            live.start()

    async def serve_match(events, *args):
        for event in events:
            seen.append(event.name)
            if len(seen) == len(GAME):
                live.stop()

    watched(serve_match, start_server)

    assert len(starts) == 2 and seen[-1] == "end" and seen.count("message") == 2


def test_watch_goes_on_after_the_limit_and_shows_the_match_again(watched, live, monkeypatch):
    monkeypatch.setattr(live_module, "RARE_RECONNECT_WAIT_S", 0.2)
    seen = []

    async def serve_match(events, *args):
        for event in events:
            seen.append((event.name, event.data))
            if len(seen) == len(GAME):
                live.unavailable = "Demo not available: error sending request for url (x)"
                live.cut()
            if event.data == "The feed did not come back":
                live.next.append([*back(), end()])
                live.unavailable = ""

    watched(serve_match)

    assert ("trouble", "The feed did not come back") in seen and seen[-1][0] == "end"


def test_watch_leaves_the_feed_once_a_core_fell(watched, live):
    """The live server may go away before the end of the feed: nobody waits for that match any more."""
    patron = next(index for kind, index, _ in buildings(2) if kind == "boss_tier3")
    core = [building("boss_tier3", 201.0 + i, patron, 2, 0, health) for i, health in enumerate([0, 3000, 0])]
    starts, requests = [], []

    live.next.append([*GAME, *[e for i, fall in enumerate(core) for e in (fall, tick_end(201.0 + i))]])

    async def serve_match(events, *args):
        screen = SimpleNamespace(
            names=lambda: ("A", "B"), heard=lambda *said: None, trouble=lambda text: None, publish=lambda m: None
        )
        await asyncio.to_thread(stream_server.feed, screen, asyncio.get_running_loop(), events, MODEL, LOOSE)
        live.stop()
        await asyncio.sleep(1)
        requests.append(len(live.urls))
        assert closed(watch_module.RECORDINGS / "5.jsonl.gz")

    watched(serve_match, lambda: starts.append(1))

    assert (requests, len(starts)) == ([1], 1)


def test_watch_stops_at_once_while_the_live_server_says_nothing(watched, live):
    left = []

    async def serve_match(events, *args):
        threading.Thread(target=lambda: list(events), daemon=True).start()
        await asyncio.sleep(0.5)
        live.answers = False
        live.cut()
        while len(live.urls) < 2:
            await asyncio.sleep(0.01)
        left.append(time.monotonic())  # Ctrl-C

    recording = watched(serve_match)

    assert time.monotonic() - left[0] < 10 and closed(recording)
