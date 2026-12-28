"""`winprob start`, over its real WebSockets with hand-written feeds: one program for a whole evening,
from one match to the next.

What the start page says and hears on /start:
- it sends {"cmd": "open", "match_id", "night_shift", "teams", "confirmed"} and {"cmd": "stop", "confirmed"},
  where confirmed lists the questions already answered yes: "live", "delay", "spectate";
- it gets {"type": "match", "match_id", "state", "opening", "error", "warnings"}, state being "none", "live",
  "ended" or "lost", and {"type": "ask", "ask", "text"} when a click needs a yes first;
- it gets the settings too, with a "warning" when there is one.
The panel and the overlay get {"type": "reset"} when another match takes the place of the one they show.
"""

import asyncio
import errno
import gzip
import http.server
import json
import queue
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from contextlib import suppress
from unittest.mock import Mock

import pytest
from live_fixtures import building, buildings, end, rules, stream, ticks
from test_delivery import LOOSE, MODEL
from test_viewer import Api, free_port
from viewer_feed import match_feed
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from deadlock_winprob import cli, feed_clock, preflight, recorder
from deadlock_winprob import start as start_module
from deadlock_winprob import viewer as viewer_module
from deadlock_winprob import watch as watch_module
from deadlock_winprob.delivery import load_stream_settings
from deadlock_winprob.live_events import GaveUp, read_recording
from deadlock_winprob.model import save
from deadlock_winprob.preflight import WatchError
from deadlock_winprob.pregame import aired_ratings_file
from deadlock_winprob.spectates import SPECTATES_PER_HOUR, log_spectate
from deadlock_winprob.start import MatchScreen, Start
from deadlock_winprob.viewer import Files

FIRST, SECOND = 158000001, 158000002
WALKER = next(index for kind, index, lane in buildings(3) if kind == "boss_tier2")
WALKER_DOWN = [building("boss_tier2", 130.0, WALKER, 3, 1, 0, delta="delete")]
CARD = "swing-140-fight"  # the card it makes, the same id in every match


class Feed:
    """A broadcast the test controls: it sends what it is given and stays open until its `end` event. An
    exception in place of an event is a feed that fails."""

    def __init__(self, *events):
        self.queue = queue.Queue()
        self.send(*events)

    def send(self, *events):
        for event in events:
            self.queue.put(event)

    def __iter__(self):
        while True:
            event = self.queue.get()
            if isinstance(event, Exception):
                raise event
            yield event
            if event.name == "end":
                return


def long_match(over=False) -> Feed:
    """200 s with one card at 2:20."""
    events = stream({130.0: WALKER_DOWN}, until=200.0)
    return Feed(*(events if over else events[:-1]))


def short_match() -> Feed:
    """20 s and no card, still live."""
    return Feed(*stream(until=20.0)[:-1])


class Broadcasts(Api):
    """The deadlock-api and the live-events server: a feed for each match, and the spectates taken."""

    def __init__(self, feeds, **lists):
        super().__init__(**lists)
        self.feeds = feeds
        self.opened = []
        self.playing = []

    def spectate(self, match_id):
        super().spectate(match_id)
        if match_id not in self.feeds:
            raise urllib.error.HTTPError("https://api.deadlock-api.com", 404, "Not Found", {}, None)
        return f"http://spectated/{match_id}"

    def feed(self, url):
        match_id = int(re.search(r"\d{9}", url).group())
        self.opened.append(match_id)
        feed = self.feeds[match_id]
        self.playing.append(feed() if callable(feed) else feed)
        return self.playing[-1]


@pytest.fixture
def files(tmp_path):
    save(MODEL, tmp_path / "model.json")
    (tmp_path / "heroes.json").write_text(json.dumps({"1": "Infernus"}))
    (tmp_path / "teams.json").write_text(json.dumps({"Leviathan": "leviathan.webp", "Cloud9": "cloud9.webp"}))
    players = {str(100 + i): [2.0 if i < 6 else -2.0, 0] for i in range(12)}
    (tmp_path / "ratings.json").write_text(json.dumps({"k": 0.3, "half_life_days": None, "players": players}))
    return Files(
        model=tmp_path / "model.json", heroes=tmp_path / "heroes.json", ratings=tmp_path / "ratings.json",
        history=tmp_path / "none.json", spectate_log=tmp_path / "spectates.jsonl", sessions=tmp_path / "sessions",
        samples=tmp_path / "samples", portraits=tmp_path / "portraits", teams=tmp_path / "teams.json",
        recordings=tmp_path / "recordings", settings=tmp_path / "stream.json",
    )  # fmt: skip


class Page:
    """One open page: everything it was sent, in order."""

    def __init__(self, ws):
        self.ws = ws
        self.seen = []
        self.reading = asyncio.create_task(self.read())

    async def read(self):
        async for text in self.ws:
            self.seen.append(json.loads(text))

    async def send(self, cmd, **fields):
        await self.ws.send(json.dumps({"cmd": cmd, **fields}))

    async def until(self, found, after=0):
        """The first message sent from place `after` on for which found is true."""
        for _ in range(1000):
            if message := next((m for m in self.seen[after:] if found(m)), None):
                return message
            await asyncio.sleep(0.01)
        raise AssertionError(f"not sent within 10 s; the last messages: {self.seen[-5:]}")

    def of(self, kind, after=0):
        return [m for m in self.seen[after:] if m["type"] == kind]

    async def switched(self):
        """Wait until the page is told that another match begins, and return the place of that message."""
        return self.seen.index(await self.until(reset))


class Desk:
    """The pages of one evening."""

    def __init__(self, port, viewer_port):
        self.port, self.viewer_port = port, viewer_port
        self.pages = []

    async def page(self, name):
        port = self.viewer_port if name == "ws" else self.port
        page = Page(await connect(f"ws://127.0.0.1:{port}/{name}", origin=f"http://localhost:{port}"))
        self.pages.append(page)
        return page

    async def open(self, start, match_id, **fields):
        """Press Open and wait until the match is live."""
        await start.send("open", match_id=match_id, **fields)
        await start.until(
            lambda m: m["type"] == "match" and m["match_id"] == match_id and m["state"] in ("live", "ended", "lost")
        )


def program(files, api, start_server=lambda: None):
    out = Start(files, api, api.spectate, api.feed, start_server)
    out.config = LOOSE
    return out


def evening(files, api, play, **options):
    """Run the program, and play(desk) against its pages."""

    async def go():
        desk, ready = Desk(free_port(), free_port()), asyncio.Event()
        desk.program = program(files, api, **options)
        server = asyncio.create_task(desk.program.serve(desk.port, desk.viewer_port, ready.set))
        try:
            await asyncio.wait_for(ready.wait(), 5)
            return await asyncio.wait_for(play(desk), 30)
        finally:
            for page in desk.pages:
                await page.ws.close()
            server.cancel()
            for feed in api.playing:
                feed.send(end())  # so that no thread stays behind waiting for it
            await asyncio.gather(server, return_exceptions=True)

    return asyncio.run(go())


def tick_at(t_s):
    return lambda m: m["type"] == "tick" and m["t_s"] >= t_s


def card(m):
    return m["type"] == "swing"


def asked(what):
    return lambda m: m["type"] == "ask" and m["ask"] == what


def reset(m):
    return m["type"] == "reset"


def status(m):
    return m["type"] == "status"


def card_is(*states):
    """The panel is told that this happened to the card."""
    return lambda m: status(m) and m["cards"].get(CARD, {}).get("state") in states


def match_is(state):
    return lambda m: m["type"] == "match" and m["state"] == state


# From one match to the next


def test_a_match_plays_on_the_panel_and_the_overlay_and_is_recorded(files):
    api = Broadcasts({FIRST: long_match(over=True)})

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        assert (await start.until(lambda m: m["type"] == "match"))["state"] == "none"
        await desk.open(start, FIRST)
        assert (await panel.until(card))["id"] == (await overlay.until(card))["id"] == CARD
        await start.until(lambda m: m["type"] == "match" and m["state"] == "ended")

    evening(files, api, play)

    assert api.spectated == 1
    assert [e.name for e in read_recording(files.recordings / f"{FIRST}.jsonl.gz")][-1] == "end"


def test_the_next_match_starts_on_clean_pages(files):
    api = Broadcasts({FIRST: long_match(over=True), SECOND: short_match()})

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        await desk.open(start, FIRST)
        for page in (panel, overlay):
            await page.until(lambda m: m["type"] == "end")
        await desk.open(start, SECOND)
        late = await desk.page("panel")
        for page in (panel, overlay, late):
            await page.until(tick_at(19), after=await page.switched() if page is not late else 0)
        assert not late.of("swing") and not late.of("end")
        assert max(m["t_s"] for m in late.of("tick")) <= 20
        for page in (panel, overlay):
            after = await page.switched()
            assert not page.of("swing", after) and not page.of("end", after)
            assert page.of("tick", after)[0]["t_s"] < 20

    evening(files, api, play)


def test_an_overlay_refreshed_before_the_next_match_starts_shows_nothing_of_the_last_one(files):
    api = Broadcasts({FIRST: long_match(), SECOND: Feed()})

    async def play(desk):
        start, overlay = await desk.page("start"), await desk.page("overlay")
        await desk.open(start, FIRST)
        await overlay.until(tick_at(199))
        await desk.open(start, SECOND, confirmed=["live"])
        await overlay.switched()
        refreshed = await desk.page("overlay")
        await asyncio.sleep(0.5)
        assert [m["type"] for m in refreshed.seen] == ["pages", "settings"]

    evening(files, api, play)


def test_what_the_old_feed_still_sends_is_dropped_and_its_recording_is_closed(files):
    old = long_match()
    api = Broadcasts({FIRST: old, SECOND: short_match()})

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        await desk.open(start, FIRST)
        await overlay.until(tick_at(199))
        await desk.open(start, SECOND, confirmed=["live"])
        old.send(*ticks(200.25, 230.0), end())
        for page in (panel, overlay):
            await page.until(tick_at(19), after=await page.switched())
        await asyncio.sleep(0.5)
        for page in (panel, overlay):
            assert max(m["t_s"] for m in page.of("tick")) <= 200
            assert not page.of("end")
        assert (start.of("match")[-1]["match_id"], start.of("match")[-1]["state"]) == (SECOND, "live")

    evening(files, api, play)

    with gzip.open(files.recordings / f"{FIRST}.jsonl.gz", "rt") as f:  # fails on a file that was not closed
        lines = f.readlines()
    assert len(lines) > 800 and '"end"' not in lines[-1]  # listening stopped at the switch, not at the end of the match


@pytest.mark.parametrize("decision", ["send", "drop"])
def test_a_card_of_the_next_match_waits_even_with_the_id_of_one_already_decided(files, decision):
    api = Broadcasts({FIRST: long_match(over=True), SECOND: long_match()})

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        await panel.send("mode", value="manual")
        await desk.open(start, FIRST)
        await panel.until(card_is("waiting"))
        await panel.send(decision, value=CARD)
        await panel.until(card_is("on air", "dropped"))
        await panel.until(lambda m: m["type"] == "end")
        await desk.open(start, SECOND)
        after = await panel.switched()
        assert (await panel.until(status, after))["cards"] == {}
        await panel.until(card_is("waiting"), after)
        await panel.until(tick_at(199), after)
        assert not overlay.of("swing", await overlay.switched())
        await panel.send("send", value=CARD)
        await overlay.until(card, after=await overlay.switched())

    evening(files, api, play)


def test_a_card_left_waiting_goes_with_its_match(files):
    api = Broadcasts({FIRST: long_match(over=True), SECOND: short_match()})

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        await panel.send("mode", value="manual")
        await desk.open(start, FIRST)
        await panel.until(card_is("waiting"))
        await panel.until(lambda m: m["type"] == "end")
        await desk.open(start, SECOND)
        after = await panel.switched()
        assert (await panel.until(status, after))["cards"] == {}
        await panel.send("send", value=CARD)  # a click made just before the page heard of the switch
        await overlay.until(tick_at(19), after=await overlay.switched())
        await asyncio.sleep(0.3)
        assert not overlay.of("swing")

    evening(files, api, play)


def test_the_next_match_does_not_start_as_game_over(files):
    api = Broadcasts({FIRST: Feed(*stream(until=20.0)), SECOND: Feed()})

    async def play(desk):
        start, panel = await desk.page("start"), await desk.page("panel")
        await desk.open(start, FIRST)
        await panel.until(lambda m: status(m) and m["feed"]["state"] == "ended")
        await desk.open(start, SECOND)
        assert (await panel.until(status, after=await panel.switched()))["feed"] == {"state": "waiting"}

    evening(files, api, play)


def test_a_pause_of_the_old_match_is_no_pause_of_the_next_one(files):
    first = short_match()
    api = Broadcasts({FIRST: first, SECOND: short_match()})

    async def play(desk):
        start, panel = await desk.page("start"), await desk.page("panel")
        await desk.open(start, FIRST)
        await panel.until(tick_at(19))
        await desk.open(start, SECOND, confirmed=["live"])
        await panel.until(tick_at(19), after=await panel.switched())
        first.send(rules(20.25, paused=True))
        await asyncio.sleep(0.5)
        assert panel.of("status")[-1]["feed"] == {"state": "live"}

    evening(files, api, play)


@pytest.fixture
def quick_to_be_late(monkeypatch):
    """A feed is late after 1 s of silence, so that a test does not wait 10 s."""
    for name, seconds in {"LATE_S": 1, "LIVE_S": 0.5, "USUAL_LAG_S": 0, "SILENT_S": 1}.items():
        monkeypatch.setattr(feed_clock, name, seconds)


@pytest.mark.parametrize("over", [False, True], ids=["left while late", "over after a stall"])
def test_the_next_match_is_not_late_because_the_last_one_was(files, quick_to_be_late, monkeypatch, over):
    """Each match has its own best second, and the overlay forgets that it had to hide its line."""
    first, second = long_match(), Feed()
    api = Broadcasts({FIRST: first, SECOND: second})

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        await desk.open(start, FIRST)
        await overlay.until(lambda m: m == {"type": "late", "late": True})
        if over:
            first.send(*ticks(200.25, 201.0), end())
            await overlay.until(lambda m: m["type"] == "end")
        monkeypatch.setattr(feed_clock, "LATE_S", 10)  # less than the 180 s between the two matches
        await desk.open(start, SECOND, confirmed=["live"])
        began, cleared = await panel.switched(), await overlay.switched()
        opened_now = await desk.page("overlay")
        await opened_now.until(lambda m: m["type"] == "settings")
        assert (await panel.until(status, after=began))["feed"] == {"state": "waiting"}
        await asyncio.sleep(0.3)  # the server looks at what is late every 0.1 s
        second.send(*stream(until=20.0)[:-1])
        await overlay.until(tick_at(19), after=cleared)
        await panel.until(lambda m: status(m) and m["feed"]["state"] == "live", after=began)
        await asyncio.sleep(0.3)
        assert {m["feed"]["state"] for m in panel.of("status", began)} == {"waiting", "live"}
        assert not overlay.of("late", cleared) and not opened_now.of("late")

    evening(files, api, play)


def test_what_a_feed_says_counts_at_once_and_only_for_the_match_on_screen(files):
    """At once: a second must be compared with its own tick, not with an earlier one."""
    api = Broadcasts({FIRST: Feed(), SECOND: Feed()})

    async def play(desk):
        start = await desk.page("start")
        await desk.open(start, FIRST)
        first, clock = MatchScreen(desk.program, desk.program.match), desk.program.server.clock
        first.heard(tick=640)
        assert clock.tick_s == 10
        await desk.open(start, SECOND, confirmed=["live"])
        first.heard(paused=True, tick=6400)
        assert (desk.program.server.clock.tick_s, desk.program.server.clock.paused) == (None, False)

    evening(files, api, play)


def test_the_next_match_can_be_late_too(files, quick_to_be_late):
    api = Broadcasts({FIRST: long_match(), SECOND: short_match()})

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        await desk.open(start, FIRST)
        await overlay.until(lambda m: m["type"] == "late")
        await desk.open(start, SECOND, confirmed=["live"])
        await overlay.until(lambda m: m == {"type": "late", "late": True}, after=await overlay.switched())
        await panel.until(lambda m: status(m) and m["feed"]["state"] == "late", after=await panel.switched())

    evening(files, api, play)


def test_the_start_page_knows_that_the_feed_is_late_and_that_it_is_back(files, quick_to_be_late):
    live = Feed(*stream(until=20.0)[:-1])
    api = Broadcasts({FIRST: live})

    async def play(desk):
        start = await desk.page("start")
        assert (await start.until(status))["feed"] == "waiting"
        await desk.open(start, FIRST)
        await start.until(lambda m: status(m) and m["feed"] == "late")
        assert (await (await desk.page("start")).until(status))["feed"] == "late"
        place = len(start.seen)
        for second in range(20, 60):  # it goes on, faster than the game
            live.send(*ticks(second + 0.25, second + 1.0))
            await asyncio.sleep(0.2)
            if [m for m in start.of("status", place) if m["feed"] == "live"]:
                return
        raise AssertionError(start.of("status", place))

    evening(files, api, play)


def test_a_panel_that_is_slow_to_load_a_match_gets_nothing_of_it_after_the_next_one_began(files):
    api = Broadcasts({FIRST: Feed(*stream(until=20.0)), SECOND: short_match()})

    async def play(desk):
        start, panel = await desk.page("start"), await desk.page("panel")
        await desk.open(start, FIRST)
        await start.until(match_is("ended"))
        long_game = "x" * 200_000
        desk.program.server.history.extend(
            {"type": "gap", "from_s": 0, "to_s": 0, "long": long_game} for _ in range(100)
        )
        async with connect(f"ws://127.0.0.1:{desk.port}/panel", max_queue=1, compression=None) as slow:
            await slow.recv()
            await desk.open(start, SECOND)
            await panel.until(tick_at(19), after=await panel.switched())
            page = Page(slow)
            await page.until(tick_at(19), after=await page.switched())
            assert not page.of("gap", after=await page.switched())
            await slow.close()

    evening(files, api, play)


def test_each_note_is_kept_with_its_own_match(files):
    api = Broadcasts({FIRST: long_match(over=True), SECOND: short_match()})

    async def play(desk):
        start, panel = await desk.page("start"), await desk.page("panel")
        for match_id, text, played in ((FIRST, "one", lambda m: m["type"] == "end"), (SECOND, "two", tick_at(19))):
            await desk.open(start, match_id)
            await panel.until(played, after=await panel.switched() if match_id == SECOND else 0)
            await panel.send("note", value={"kind": "text", "text": text})
            await panel.until(lambda m, text=text: m["type"] == "note" and m["text"] == text)

    evening(files, api, play)

    notes = {m: [json.loads(line) for line in (files.recordings / f"{m}.notes.jsonl").open()] for m in (FIRST, SECOND)}
    assert [n["text"] for n in notes[FIRST]] == ["one"]
    assert [n["text"] for n in notes[SECOND]] == ["two"]
    assert notes[SECOND][0]["last_card"] is None  # not the last card of the match before


def test_the_choices_of_the_evening_stay_from_one_match_to_the_next(files):
    api = Broadcasts({FIRST: long_match(over=True), SECOND: short_match()})

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        for cmd, value in CHOICES:
            await panel.send(cmd, value=value)
        await desk.open(start, FIRST)
        await panel.until(lambda m: m["type"] == "end")
        await desk.open(start, SECOND, confirmed=["delay"])
        await panel.until(tick_at(19), after=await panel.switched())
        return (await desk.page("overlay")), panel, overlay

    async def look(desk):
        fresh, *_ = await play(desk)
        return await fresh.until(lambda m: m["type"] == "settings")

    assert chosen(evening(files, api, look)) == CHOSEN


# Nothing leaves the screen by accident


@pytest.mark.parametrize("command", [{"cmd": "open", "match_id": SECOND}, {"cmd": "stop"}])
def test_leaving_a_live_match_asks_first_and_changes_nothing_until_the_yes(files, command):
    first = long_match()
    api = Broadcasts({FIRST: first, SECOND: short_match()})

    async def play(desk):
        start, other, panel, overlay = [await desk.page(name) for name in ("start", "start", "panel", "overlay")]
        await desk.open(start, FIRST)
        await overlay.until(tick_at(199))
        await start.send(**command)
        assert (await start.until(asked("live")))["text"]
        first.send(*ticks(200.25, 210.0))
        await overlay.until(tick_at(209))  # the first match goes on
        assert not panel.of("reset") and not overlay.of("reset")
        assert not other.of("ask")  # only the page that clicked is asked
        assert api.spectated == 1
        await start.send(**command, confirmed=["live"])
        await overlay.until(reset)

    evening(files, api, play)


def test_a_match_that_is_over_is_still_live_for_a_stream_that_is_behind(files):
    api = Broadcasts({FIRST: long_match(over=True), SECOND: short_match()})

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        await panel.send("delay", value=60)
        await desk.open(start, FIRST)
        await panel.until(lambda m: m["type"] == "end")
        await start.send("open", match_id=SECOND)
        behind = int(re.search(r"(\d+) s", (await start.until(asked("delay")))["text"]).group(1))
        assert 50 <= behind <= 60
        assert not overlay.of("reset") and api.spectated == 1
        await start.send("open", match_id=SECOND, confirmed=["delay"])
        await overlay.until(reset)
        await panel.send("delay", value=0)
        await overlay.until(tick_at(19))
        await asyncio.sleep(0.3)  # what the old delay still held would come now
        assert not overlay.of("swing")  # the card of the first match went with it

    evening(files, api, play)


def test_the_question_counts_the_delay_from_when_the_last_seconds_should_have_come(files, quick_to_be_late):
    first = long_match()
    api = Broadcasts({FIRST: first, SECOND: short_match()})

    async def play(desk):
        start, panel = await desk.page("start"), await desk.page("panel")
        await panel.send("delay", value=60)
        await desk.open(start, FIRST)
        await panel.until(tick_at(199))
        await asyncio.sleep(4)  # the feed stops, then sends what it missed
        first.send(*ticks(200.25, 201.0), end())
        await panel.until(lambda m: m["type"] == "end")
        await start.send("open", match_id=SECOND)
        behind = int(re.search(r"(\d+) s", (await start.until(asked("delay")))["text"]).group(1))
        assert 54 <= behind <= 58  # not 60: these seconds are 3 s late already

    evening(files, api, play)


@pytest.mark.parametrize("mode", ["auto", "manual"])
def test_once_the_stream_has_caught_up_the_next_match_opens_without_a_question(files, mode):
    """A card nobody approved does not hold the next match back."""
    api = Broadcasts({FIRST: long_match(over=True), SECOND: short_match()})

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        await panel.send("mode", value=mode)
        await panel.send("delay", value=1)
        await desk.open(start, FIRST)
        await overlay.until(lambda m: m["type"] == "end")
        await desk.open(start, SECOND)
        assert not start.of("ask")

    evening(files, api, play)


def test_the_teams_of_the_next_match_wait_for_it(files):
    """A card is drawn with the names of the moment, so the last cards must go out before the names change."""
    api = Broadcasts({FIRST: long_match(over=True), SECOND: short_match()})

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        await panel.send("delay", value=1)
        await desk.open(start, FIRST, teams=["Leviathan", "Cloud9"])
        await panel.until(lambda m: m["type"] == "end")
        await start.send("open", match_id=SECOND, teams=["Cloud9", "Leviathan"])
        await start.until(asked("delay"))
        await overlay.until(card)
        assert overlay.of("settings")[-1]["team_names"] == ["Leviathan", "Cloud9"]
        await overlay.until(lambda m: m["type"] == "end")
        await desk.open(start, SECOND, teams=["Cloud9", "Leviathan"])
        for page in (panel, overlay):
            now = await page.until(lambda m: m["type"] == "settings", after=await page.switched())
            assert now["team_names"] == ["Cloud9", "Leviathan"]
            assert now["team_logos"] == ["cloud9.webp", "leviathan.webp"]
            before = [m["team_names"] for m in page.seen[: await page.switched()] if m["type"] == "settings"]
            assert before[-1] == ["Leviathan", "Cloud9"] and ["Cloud9", "Leviathan"] not in before

    evening(files, api, play)


def test_a_team_picked_for_the_match_on_screen_shows_at_once(files):
    api = Broadcasts({FIRST: long_match()})

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        await panel.send("delay", value=60)
        await desk.open(start, FIRST)
        await panel.send("pick_team", value={"side": 0, "name": "Cloud9"})
        await overlay.until(lambda m: m["type"] == "settings" and m["team_names"][0] == "Cloud9")

    evening(files, api, play)


def test_a_match_that_cannot_be_opened_leaves_the_one_on_screen_alone(files):
    first = long_match()
    api = Broadcasts({FIRST: first})

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        await desk.open(start, FIRST, teams=["Leviathan", "Cloud9"])
        await overlay.until(tick_at(199))
        await start.send("open", match_id=SECOND, confirmed=["live"], teams=["Cloud9", "Leviathan"])
        failed = await start.until(lambda m: m["type"] == "match" and m["error"])
        assert str(SECOND) in failed["error"]
        assert (failed["match_id"], failed["state"], failed["opening"]) == (FIRST, "live", None)
        first.send(*ticks(200.25, 210.0))
        await overlay.until(tick_at(209))
        assert not overlay.of("reset") and not panel.of("reset")
        assert overlay.of("settings")[-1]["team_names"] == ["Leviathan", "Cloud9"]

    evening(files, api, play)


def test_a_yes_to_leaving_a_live_match_still_counts_if_it_ends_before_the_click(files):
    api = Broadcasts({FIRST: long_match(over=True), SECOND: short_match()})

    async def play(desk):
        start, panel = await desk.page("start"), await desk.page("panel")
        await panel.send("delay", value=60)
        await desk.open(start, FIRST)
        await panel.until(lambda m: m["type"] == "end")
        await desk.open(start, SECOND, confirmed=["live"])
        assert not start.of("ask")

    evening(files, api, play)


def test_stop_asks_too_while_the_stream_is_behind(files):
    api = Broadcasts({FIRST: long_match(over=True)})

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        await panel.send("delay", value=60)
        await desk.open(start, FIRST)
        await panel.until(lambda m: m["type"] == "end")
        await start.send("stop")
        await start.until(asked("delay"))
        assert not panel.of("reset") and not overlay.of("reset")
        await start.send("stop", confirmed=["delay"])
        await overlay.until(reset)

    evening(files, api, play)


# When something fails in the middle of a match


def test_a_lost_feed_is_not_a_finished_match_and_opens_again_for_free(files):
    feeds = iter([Feed(*stream(until=20.0)[:-1], GaveUp("no answer for 60 s")), short_match()])
    api = Broadcasts({FIRST: lambda: next(feeds)})

    async def play(desk):
        start, panel = await desk.page("start"), await desk.page("panel")
        await desk.open(start, FIRST)
        await start.until(
            lambda m: m["type"] == "match" and m["state"] == "lost" and "no answer for 60 s" in m["error"]
        )
        assert "ended" not in [m["state"] for m in start.of("match")]
        late = await desk.page("start")
        assert "no answer for 60 s" in (await late.until(lambda m: m["type"] == "match"))["error"]
        await start.send("open", match_id=FIRST)
        await panel.until(tick_at(19), after=await panel.switched())
        assert (start.of("match")[-1]["state"], start.of("match")[-1]["error"]) == ("live", "")

    evening(files, api, play)

    assert api.spectated == 1


def test_the_overlay_and_the_panel_go_on_when_the_viewer_fails(files, monkeypatch):
    fail, release = asyncio.Event(), viewer_module.Viewer.release_loop

    async def failing(self):
        waiting = asyncio.create_task(release(self))
        await fail.wait()
        waiting.cancel()
        raise RuntimeError("the viewer broke")

    monkeypatch.setattr(viewer_module.Viewer, "release_loop", failing)
    first = long_match()
    api = Broadcasts({FIRST: first})

    async def play(desk):
        start, viewer, panel, overlay = [await desk.page(name) for name in ("start", "ws", "panel", "overlay")]
        await desk.open(start, FIRST)
        await overlay.until(tick_at(199))
        fail.set()
        await asyncio.wait_for(viewer.ws.wait_closed(), 5)
        first.send(*ticks(200.25, 210.0))
        for page in (panel, overlay):
            await page.until(tick_at(209))
        await start.until(lambda m: m["type"] == "match" and m["viewer"] is False)

    evening(files, api, play)


def test_settings_that_cannot_be_saved_cost_nothing_but_a_warning(files):
    files.settings = files.model / "stream.json"  # a folder that cannot exist
    api = Broadcasts({FIRST: short_match()})

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        await panel.send("mode", value="manual")
        for page in (start, panel):
            shown = await page.until(lambda m: m["type"] == "settings" and m["mode"] == "manual")
            assert "not saved" in shown["warning"]
        await desk.open(start, FIRST, teams=["Leviathan", "Cloud9"])
        for page in (panel, overlay):
            await page.until(tick_at(19))
            assert page.of("settings")[-1]["team_names"] == ["Leviathan", "Cloud9"]

    evening(files, api, play)


def test_a_recording_that_stops_is_told_on_the_panel_until_the_next_match(files, tmp_path):
    (tmp_path / "recordings").write_text("")  # a file in place of the folder
    api = Broadcasts({FIRST: long_match(over=True), SECOND: Feed()})

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        await desk.open(start, FIRST)
        await overlay.until(lambda m: m["type"] == "end")
        late = await desk.page("panel")
        for page in (panel, late):
            assert "recording stopped" in (await page.until(lambda m: m["type"] == "warning"))["text"]
        assert len(panel.of("warning")) == 1 and not overlay.of("warning")
        assert len(overlay.of("tick")) == 201  # every second of the match
        await desk.open(start, SECOND)
        await panel.switched()
        after = await desk.page("panel")
        await after.until(status)
        assert not after.of("warning")

    evening(files, api, play)


def test_what_else_cannot_be_saved_is_told_on_the_start_page_and_the_match_starts(files, capsys):
    """Nobody looks at the terminal."""
    windows = sys.platform == "win32"
    no_folder, a_folder = ("File exists", "Permission denied") if windows else ("Not a directory", "Is a directory")
    files.spectate_log = files.model / "log" / "spectates.jsonl"  # a folder that cannot exist
    aired_ratings_file(files.recordings / f"{FIRST}.jsonl.gz").mkdir(parents=True)  # a folder in place of the file
    api = Broadcasts({FIRST: night_shift_feed(), SECOND: short_match()})

    async def play(desk):
        start, overlay = await desk.page("start"), await desk.page("overlay")
        await desk.open(start, FIRST)
        await start.until(lambda m: m["type"] == "match" and len(m["warnings"]) == 2)
        late = await desk.page("start")
        log, ratings = (await late.until(match_is("live")))["warnings"]
        assert f"not counted among the 6 of the hour: {no_folder}" in log
        assert f"ratings of this match are not saved: {a_folder}" in ratings
        assert (await overlay.until(tick_at(50)))["pregame"] and not overlay.of("warning")
        files.spectate_log = files.recordings / "spectates.jsonl"
        await desk.open(start, SECOND, confirmed=["live"])
        assert start.of("match")[-1]["warnings"] == []  # they go with their match

    evening(files, api, play)
    assert capsys.readouterr().out.count("warning: ") == 2


def test_a_match_that_never_sends_anything_leaves_no_file(files):
    silent = Feed()
    api = Broadcasts({FIRST: silent})

    async def play(desk):
        start = await desk.page("start")
        await desk.open(start, FIRST)  # a Night Shift match, so it has ratings to keep
        assert not files.recordings.exists()
        silent.send(GaveUp("no answer"))
        await start.until(match_is("lost"))

    evening(files, api, play)

    assert not files.recordings.exists()


def test_a_recording_that_never_starts_leaves_no_ratings_behind(files, monkeypatch):
    monkeypatch.setattr(recorder, "recording_line", Mock(side_effect=OSError(errno.ENOSPC, "No space left on device")))
    api = Broadcasts({FIRST: night_shift_feed()})

    async def play(desk):
        start, panel = await desk.page("start"), await desk.page("panel")
        await desk.open(start, FIRST)
        assert (await panel.until(tick_at(50)))["pregame"]

    evening(files, api, play)

    assert list(files.recordings.iterdir()) == []


def test_closing_the_program_in_a_match_closes_its_recording(files):
    first = long_match()
    api = Broadcasts({FIRST: first})

    async def play(desk):
        await desk.open(await desk.page("start"), FIRST)
        await (await desk.page("panel")).until(tick_at(199))
        api.playing.clear()  # this feed goes on, and its next event comes after the program was told to close
        threading.Timer(0.5, first.send, ticks(200.25, 200.5)).start()

    evening(files, api, play)

    with gzip.open(files.recordings / f"{FIRST}.jsonl.gz", "rt") as f:  # fails on a file that was not closed
        assert len(f.readlines()) > 800


# What cannot be opened


@pytest.mark.parametrize("night_shift", [True, False])
def test_another_game_mode_is_refused_and_takes_no_new_match(files, night_shift):
    api = Broadcasts({FIRST: long_match()}, active=[{"match_id": FIRST, "game_mode": 4}])

    async def play(desk):
        start = await desk.page("start")
        await start.send("open", match_id=FIRST, night_shift=night_shift)
        refused = await start.until(lambda m: m["type"] == "match" and m["error"])
        assert "Street Brawl" in refused["error"] and refused["state"] == "none"

    evening(files, api, play)

    assert api.spectated == 0


MALFORMED = [
    "not json", "[]", "null", '"open"', "{}", '{"cmd": "open"}', '{"cmd": "stop", "confirmed": 5}',
    f'{{"cmd": "open", "match_id": {SECOND}, "confirmed": 5}}',
    *(f'{{"cmd": "open", "match_id": {bad}, "confirmed": ["live"]}}' for bad in ("null", '"abc"', "true", "-1", "1.5", "1e999")),
    *(f'{{"cmd": "open", "match_id": {SECOND}, "confirmed": ["live"], "teams": {teams}}}' for teams in ('[1, 2]', '["Leviathan"]', '"ab"', '["", " "]', '["\\ud800", "Leviathan"]', "{}")),
]  # fmt: skip


def test_a_malformed_command_changes_nothing_and_leaves_the_page_connected(files):
    first = long_match()
    api = Broadcasts({FIRST: first, SECOND: short_match()})

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        await desk.open(start, FIRST, teams=["Leviathan", "Cloud9"])
        await overlay.until(tick_at(199))
        before = len(start.seen)
        for text in MALFORMED:
            await start.ws.send(text)
        await start.send("stop")  # the page still answers, and the match is still there to leave
        await start.until(asked("live"))
        assert start.of("match", before) == [] and len(start.of("ask")) == 1
        assert not panel.of("reset") and overlay.of("settings")[-1]["team_names"] == ["Leviathan", "Cloud9"]

    evening(files, api, play)

    assert api.spectated == 1


# The six new matches an hour


def test_loading_and_reloading_every_page_takes_no_new_match(files):
    api = Broadcasts({FIRST: long_match()})

    async def play(desk):
        for _ in range(2):
            for name in ("start", "panel", "overlay", "ws"):
                await (await desk.page(name)).until(lambda m: True)
        status = await asyncio.to_thread(
            lambda: urllib.request.urlopen(f"http://127.0.0.1:{desk.port}/", timeout=5).status
        )
        assert status == 200
        assert api.spectated == 0
        start = await desk.page("start")
        await desk.open(start, FIRST)
        for name in ("start", "panel", "overlay", "ws"):
            await (await desk.page(name)).until(lambda m: True)

    evening(files, api, play)

    assert api.spectated == 1


def test_a_double_click_on_open_takes_one_new_match(files):
    api = Broadcasts({FIRST: long_match()})

    async def play(desk):
        start, panel = await desk.page("start"), await desk.page("panel")
        await start.send("open", match_id=FIRST)
        await start.send("open", match_id=FIRST)
        await panel.until(tick_at(199))
        await start.send("open", match_id=FIRST)
        await asyncio.sleep(0.3)
        assert not start.of("ask") and len(panel.of("reset")) <= 1

    evening(files, api, play)

    assert (api.spectated, api.opened) == (1, [FIRST])


def test_a_broadcast_already_open_is_used_first(files):
    url = f"http://dist1-ord1.steamcontent.com/tv/{FIRST}_1"
    api = Broadcasts(
        {FIRST: long_match()}, broadcasts=[{"match_id": FIRST, "broadcast_url": url, "updated_at": 4_000_000_000}]
    )

    async def play(desk):
        await desk.open(await desk.page("start"), FIRST)

    evening(files, api, play)

    assert (api.spectated, api.opened) == (0, [FIRST])


@pytest.mark.parametrize("order", ["start first", "viewer first", "together"])
def test_the_viewer_and_the_stream_share_one_new_match(files, order):
    api = Broadcasts({FIRST: long_match})

    async def play(desk):
        start, viewer = await desk.page("start"), await desk.page("ws")
        steps = [lambda: desk.open(start, FIRST), lambda: follow(viewer)]
        if order == "together":
            await asyncio.gather(*(step() for step in steps))
        else:
            for step in steps if order == "start first" else reversed(steps):
                await step()

    async def follow(viewer):
        await viewer.send("open", match_id=FIRST)
        await viewer.until(lambda m: m["type"] == "session" and m["header"] and m["header"]["state"] == "live")

    evening(files, api, play)

    assert (api.spectated, api.opened) == (1, [FIRST, FIRST])


@pytest.mark.parametrize(("minutes", "spectated"), [(55, 1), (65, 2)])
def test_an_address_is_used_again_for_an_hour_at_most(files, monkeypatch, minutes, spectated):
    api = Broadcasts({FIRST: short_match})
    real_time = time.time

    async def play(desk):
        start, panel = await desk.page("start"), await desk.page("panel")
        await desk.open(start, FIRST)
        await panel.until(tick_at(19))
        await start.send("stop", confirmed=["live"])
        after = await panel.switched()
        monkeypatch.setattr(time, "time", lambda: real_time() + 60 * minutes)
        await start.send("open", match_id=FIRST)
        await panel.until(tick_at(19), after)

    evening(files, api, play)

    assert api.spectated == spectated


def test_the_last_new_matches_of_the_hour_are_asked_for_on_top_of_leaving_a_live_one(files):
    for _ in range(SPECTATES_PER_HOUR - 3):
        log_spectate(1, time.time(), files.spectate_log)
    api = Broadcasts({FIRST: long_match(), SECOND: short_match()})

    async def play(desk):
        start, overlay = await desk.page("start"), await desk.page("overlay")
        await desk.open(start, FIRST)
        await start.send("open", match_id=SECOND, confirmed=["live"])
        await start.until(asked("spectate"))
        assert api.spectated == 1 and not overlay.of("reset")
        await desk.open(start, SECOND, confirmed=["live", "spectate"])

    evening(files, api, play)

    assert api.spectated == 2


def test_a_match_stopped_while_it_opens_takes_no_new_match(files):
    api = Broadcasts({FIRST: long_match()})
    asked_to_start, go_on = threading.Event(), threading.Event()

    def slow_container():
        asked_to_start.set()
        go_on.wait(10)

    async def play(desk):
        start = await desk.page("start")
        await start.send("open", match_id=FIRST)
        await start.until(lambda m: m["type"] == "match" and m["opening"] == FIRST)
        await asyncio.to_thread(asked_to_start.wait, 10)
        await start.send("stop")
        await start.until(lambda m: m["type"] == "match" and m["opening"] is None, after=len(start.seen))
        go_on.set()
        await asyncio.sleep(0.5)
        assert start.of("match")[-1]["state"] == "none"

    evening(files, api, play, start_server=slow_container)

    assert api.spectated == 0


# The Night Shift switch, chosen with each match


def pregame(files, api, **fields):
    """Whether the odds of the match counted the players' past results."""

    async def play(desk):
        start, panel = await desk.page("start"), await desk.page("panel")
        await desk.open(start, FIRST, **fields)
        await panel.until(tick_at(50))
        return {m.get("pregame", False) for m in panel.of("tick") if m["t_s"] > 5}

    return evening(files, api, play)


def night_shift_feed():
    return Feed(*list(match_feed(seconds=60))[:-1])


@pytest.mark.parametrize(
    ("active", "fields", "expected"),
    [
        ([], {}, {True}),
        ([], {"night_shift": False}, {False}),
        ([{"match_id": FIRST, "match_mode_parsed": "Ranked"}], {"night_shift": True}, {False}),
    ],
    ids=["on by default", "off when asked", "never on a public match"],
)
def test_the_switch_is_on_by_default_and_never_counts_on_a_public_match(files, active, fields, expected):
    assert pregame(files, Broadcasts({FIRST: night_shift_feed()}, active=active), **fields) == expected


def test_the_switch_stays_off_when_the_public_list_cannot_be_read(files):
    api = Broadcasts({FIRST: night_shift_feed()})
    api.active = None  # answers null, which is not a list

    assert pregame(files, api) == {False}


def test_a_damaged_ratings_file_costs_the_night_shift_odds_not_the_match(files):
    files.ratings.write_text("{")

    assert pregame(files, Broadcasts({FIRST: night_shift_feed()})) == {False}


def test_stop_then_open_changes_the_switch_and_takes_no_new_match(files):
    api = Broadcasts({FIRST: night_shift_feed})

    async def play(desk):
        start, panel = await desk.page("start"), await desk.page("panel")
        await desk.open(start, FIRST)
        assert (await panel.until(tick_at(50))).get("pregame") is True
        await start.send("stop", confirmed=["live"])
        await panel.until(reset)
        await start.send("open", match_id=FIRST, night_shift=False)
        assert not (await panel.until(tick_at(50), after=await panel.switched())).get("pregame")

    evening(files, api, play)

    assert (api.spectated, api.opened) == (1, [FIRST, FIRST])
    recordings = sorted(files.recordings.glob(f"{FIRST}*.jsonl.gz"), key=lambda path: len(path.name))
    assert len(recordings) == 2  # the second does not overwrite the first
    # A replay and the session report show each one as it was shown on stream.
    assert [aired_ratings_file(path).exists() for path in recordings] == [True, False]


def test_a_match_opened_again_before_it_sent_anything_keeps_its_own_recording(files):
    """The feed that was stopped can still get the broadcast. It must not write over the new recording."""
    old, new = Feed(), Feed()
    feeds, events = iter([old, new]), stream(until=20.0)
    api = Broadcasts({FIRST: lambda: next(feeds)})

    async def play(desk):
        start, panel = await desk.page("start"), await desk.page("panel")
        await desk.open(start, FIRST)
        await start.send("stop", confirmed=["live"])
        await start.until(match_is("none"), after=len(start.seen))
        await desk.open(start, FIRST, night_shift=False)
        new.send(*events[:-40])
        await panel.until(tick_at(5))
        old.send(*events)
        await asyncio.sleep(0.3)
        new.send(*events[-40:])
        await start.until(match_is("ended"))

    evening(files, api, play)

    assert list(read_recording(files.recordings / f"{FIRST}.jsonl.gz")) == events
    assert [path.name for path in files.recordings.iterdir()] == [
        f"{FIRST}.jsonl.gz"
    ]  # and no ratings, as it aired without


def test_a_match_stopped_while_its_address_is_asked_for_does_not_start(files):
    asked_for, answer = threading.Event(), threading.Event()
    api = Broadcasts({FIRST: long_match()})
    spectate = api.spectate

    def slow(match_id):
        asked_for.set()
        answer.wait(10)
        return spectate(match_id)

    api.spectate = slow

    async def play(desk):
        start = await desk.page("start")
        await start.send("open", match_id=FIRST)
        await asyncio.to_thread(asked_for.wait, 5)
        await start.send("stop")
        await start.until(lambda m: m["type"] == "match" and m["opening"] is None, after=len(start.seen))
        answer.set()
        await asyncio.sleep(0.5)
        assert start.of("match")[-1]["state"] == "none"

    evening(files, api, play)


def test_open_on_the_live_match_cancels_the_one_that_is_opening(files):
    go_on, started = threading.Event(), []

    def start_server():
        started.append(1)
        if len(started) == 2:
            go_on.wait(10)

    api = Broadcasts({FIRST: long_match(), SECOND: short_match()})

    async def play(desk):
        start = await desk.page("start")
        await desk.open(start, FIRST)
        await start.send("open", match_id=SECOND, confirmed=["live"])
        await start.until(lambda m: m["type"] == "match" and m["opening"] == SECOND)
        await start.send("open", match_id=FIRST)
        await start.until(lambda m: m["type"] == "match" and m["opening"] is None, after=len(start.seen))
        go_on.set()
        await asyncio.sleep(0.5)
        assert (start.of("match")[-1]["match_id"], start.of("match")[-1]["state"]) == (FIRST, "live")

    evening(files, api, play, start_server=start_server)

    assert api.spectated == 1


def test_only_the_page_that_clicked_is_asked_about_the_last_matches(files):
    for _ in range(SPECTATES_PER_HOUR - 2):
        log_spectate(1, time.time(), files.spectate_log)

    async def play(desk):
        start, other = await desk.page("start"), await desk.page("start")
        await start.send("open", match_id=FIRST)
        await start.until(asked("spectate"))
        await asyncio.sleep(0.3)
        assert not other.of("ask")

    evening(files, Broadcasts({FIRST: short_match()}), play)


def test_no_match_opens_while_the_program_closes(files, monkeypatch):
    monkeypatch.setattr(start_module, "STOP_WAIT_S", 1)
    api = Broadcasts({FIRST: Feed(), SECOND: short_match()})

    async def go():
        desk, ready = Desk(free_port(), free_port()), asyncio.Event()
        server = asyncio.create_task(program(files, api).serve(desk.port, desk.viewer_port, ready.set))
        await ready.wait()
        start = await desk.page("start")
        await desk.open(start, FIRST)
        server.cancel()
        await asyncio.sleep(0.2)
        with suppress(ConnectionClosed):
            await start.send("open", match_id=SECOND, confirmed=["live"])
        await asyncio.gather(server, return_exceptions=True)
        api.playing[0].send(end())

    asyncio.run(go())

    assert api.spectated == 1


def test_a_note_without_a_match_is_told_as_not_saved(files):
    async def play(desk):
        panel = await desk.page("panel")
        await panel.send("note", value={"kind": "text", "text": "before the game"})
        assert (await panel.until(lambda m: m["type"] == "note"))["error"] == "no live match is open"

    evening(files, Broadcasts({}), play)


def test_the_page_says_nothing_about_the_odds_when_they_were_not_asked_for(files):
    api = Broadcasts({FIRST: short_match()})
    api.active = None  # the public list cannot be read

    async def play(desk):
        start = await desk.page("start")
        await desk.open(start, FIRST, night_shift=False)
        assert start.of("match")[-1]["ratings_note"] == ""

    evening(files, api, play)


# Settings over a restart

CHOICES = [
    ("delay", 45),
    ("mode", "manual"),
    ("display", "odds"),
    ("overlay_rejuv", True),
    ("names", ["Leviathan", "Cloud9"]),
]
CHOSEN = {"delay_s": 45, "mode": "manual", "display": "odds", "overlay_rejuv": True, "team_names": ["Leviathan", "Cloud9"], "team_logos": ["leviathan.webp", "cloud9.webp"]}  # fmt: skip


def chosen(settings):
    return {key: settings[key] for key in CHOSEN}


def settings_shown(files, *commands):
    """The settings a panel opened after these commands is sent."""

    async def play(desk):
        panel = await desk.page("panel")
        for cmd, value in commands:
            before = len(panel.seen)
            await panel.send(cmd, value=value)
            await panel.until(lambda m: m["type"] == "settings", before)
        return await (await desk.page("panel")).until(lambda m: m["type"] == "settings")

    return evening(files, Broadcasts({}), play)


def test_the_choices_come_back_after_a_restart(files):
    assert chosen(settings_shown(files)) != CHOSEN

    settings_shown(files, *CHOICES)

    assert chosen(settings_shown(files)) == CHOSEN


def test_a_restart_keeps_the_choices_only_and_reads_the_rest_from_the_config_file(files):
    settings_shown(files, *CHOICES)
    first_start = load_stream_settings()

    assert set(json.loads(files.settings.read_text())) == set(CHOSEN)
    assert settings_shown(files)["icons"] == first_start.icons


def test_a_card_approved_by_hand_before_a_crash_still_needs_it_after(files):
    settings_shown(files, ("mode", "manual"))
    api = Broadcasts({FIRST: long_match()})

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        await desk.open(start, FIRST)
        await panel.until(card_is("waiting"))
        await overlay.until(tick_at(199))
        assert not overlay.of("swing")

    evening(files, api, play)


@pytest.mark.parametrize(
    "content",
    ["", "{", "[]", '{"mode": "loud"}', '{"delay_s": "soon"}', '{"delay_s": 1e999}', '{"team_names": ["one"]}'],
)
def test_a_damaged_settings_file_is_set_aside_and_nothing_airs_by_itself(files, capsys, tmp_path, content):
    files.settings.write_text(content)
    files.stream_config = tmp_path / "stream.toml"
    files.stream_config.write_text('mode = "auto"\ndisplay = "odds"\noverlay_rejuv = true\n')

    async def play(desk):
        start, panel = await desk.page("start"), await desk.page("panel")
        for page in (start, panel):
            shown = await page.until(lambda m: m["type"] == "settings")
            assert (shown["mode"], shown["display"], shown["overlay_rejuv"]) == ("manual", "cards", False)
            assert "Set the delay" in shown["warning"]
        await panel.send("names", value=["Leviathan", "Cloud9"])
        assert (
            "Set the delay"
            in (await start.until(lambda m: m["type"] == "settings" and m["team_names"][0] == "Leviathan"))["warning"]
        )
        await panel.send("delay", value=60)
        assert not (await start.until(lambda m: m["type"] == "settings" and m["delay_s"] == 60)).get("warning")

    evening(files, Broadcasts({}), play)
    assert "warning" in capsys.readouterr().out
    assert files.settings.with_suffix(".damaged.json").read_text() == content


def test_a_settings_file_that_cannot_be_opened_does_not_stop_the_program(files):
    files.settings.mkdir()

    assert settings_shown(files)["mode"] == "manual"


def test_a_lost_delay_is_asked_for_at_every_start_until_it_is_set(files, tmp_path):
    files.settings.write_text("{")
    files.stream_config = tmp_path / "stream.toml"
    files.stream_config.write_text('mode = "auto"\ndisplay = "odds"\n')

    settings_shown(files)
    again = settings_shown(files, ("names", ["Leviathan", "Cloud9"]))
    assert (again["mode"], again["display"]) == ("manual", "cards") and "Set the delay" in again["warning"]
    assert "Set the delay" in settings_shown(files)["warning"]  # another choice was saved, but not the delay
    third = settings_shown(files, ("delay", 60))
    assert (third["mode"], third["delay_s"]) == ("manual", 60) and "warning" not in third
    last = settings_shown(files)
    assert (last["mode"], last["delay_s"], last["team_names"]) == (
        "manual",
        60,
        ["Leviathan", "Cloud9"],
    ) and "warning" not in last


def test_half_a_character_in_a_team_name_does_not_lock_the_pages_out(files):
    async def play(desk):
        panel = await desk.page("panel")
        await panel.send("names", value=["Levi\ud800athan", "Cloud9"])
        await panel.until(lambda m: m["type"] == "settings" and m["team_names"] == ["Leviathan", "Cloud9"])
        await (await desk.page("start")).until(lambda m: m["type"] == "match")

    evening(files, Broadcasts({}), play)


# Starting it


def test_another_site_cannot_open_a_match(files):
    api = Broadcasts({FIRST: long_match()})

    async def play(desk):
        for name in ("start", "panel"):
            with pytest.raises(InvalidStatus):
                async with connect(f"ws://127.0.0.1:{desk.port}/{name}", origin="https://example.com"):
                    pass

    evening(files, api, play)


def start_command(port, viewer_port=None):
    args = cli.parse_args(["start", "--port", str(port), "--viewer-port", str(viewer_port or free_port())])
    return args.run(args)


@pytest.fixture
def browser(monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    return opened


def test_starting_it_twice_opens_the_page_of_the_first(files, browser, capsys):
    async def play(desk):
        return desk.port, await asyncio.to_thread(start_command, desk.port)

    port, code = evening(files, Broadcasts({}), play)

    assert code == 0
    assert [url.rstrip("/") for url in browser] == [f"http://localhost:{port}"]
    assert "already running" in capsys.readouterr().out


class OtherProgram(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"<title>something else</title>")

    def log_message(self, *args):
        pass


@pytest.mark.parametrize("which", ["port", "viewer port"])
def test_a_port_used_by_another_program_is_one_error_line(browser, capsys, which):
    with http.server.HTTPServer(("127.0.0.1", 0), OtherProgram) as other:
        threading.Thread(target=other.serve_forever, daemon=True).start()
        taken = other.server_address[1]
        code = start_command(taken) if which == "port" else start_command(free_port(), taken)
        other.shutdown()

    err = capsys.readouterr().err
    assert code == 1 and browser == []
    assert err.startswith("error: ") and str(taken) in err and len(err.strip().splitlines()) == 1


def test_a_port_held_by_a_program_that_never_answers_is_an_error_too(browser, capsys):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        began = time.monotonic()
        assert start_command(taken.getsockname()[1]) == 1
    assert time.monotonic() - began < 10
    assert capsys.readouterr().err.startswith("error: ")


def test_watch_on_a_taken_port_takes_no_new_match(monkeypatch, tmp_path):
    save(MODEL, tmp_path / "model.json")
    monkeypatch.setattr(watch_module, "ensure_container", lambda: None)
    monkeypatch.setattr(watch_module, "spectate_logged", lambda *args: pytest.fail("a new match was taken"))
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        with pytest.raises(WatchError, match=str(taken.getsockname()[1])):
            watch_module.watch(FIRST, tmp_path / "model.json", port=taken.getsockname()[1], open_pages=False)


def test_a_page_opened_before_the_viewer_is_ready_hears_when_it_is(files):
    async def go():
        desk, start_viewer = Desk(free_port(), free_port()), asyncio.Event()
        desk.program = program(files, Broadcasts({}))

        async def viewer(port, ready):
            await start_viewer.wait()
            ready()
            await asyncio.Event().wait()

        desk.program.viewer.serve = viewer
        server = asyncio.create_task(desk.program.serve(desk.port, desk.viewer_port))
        while desk.program.server is None or not desk.program.server.starts:
            with suppress(OSError):
                start = await desk.page("start")
            await asyncio.sleep(0.01)
        assert (await start.until(lambda m: m["type"] == "match"))["viewer"] is False
        start_viewer.set()
        await start.until(lambda m: m["type"] == "match" and m["viewer"])
        server.cancel()
        await asyncio.gather(server, return_exceptions=True)

    asyncio.run(go())


def test_a_computer_without_one_of_the_addresses_of_localhost_can_still_watch(monkeypatch):
    """No IPv6: the server skips that address, so the check must too."""
    missing = (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("192.0.2.1", 0))  # an address no computer has
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [missing])

    preflight.check_port(0)


def test_a_port_that_is_not_allowed_is_not_called_used():
    refused = PermissionError(errno.EACCES, "Permission denied")
    assert (
        preflight.port_problem(80, "--port", refused)
        == "port 80 cannot be used (Permission denied): choose another port with --port."
    )


@pytest.mark.parametrize("port", [99999, -1])
def test_a_port_that_does_not_exist_is_refused(browser, capsys, port):
    """Linux would take another one, and the page would be at another address than the one shown."""
    for ports, option in (((port,), "--port"), ((free_port(), port), "--viewer-port")):
        assert start_command(*ports) == 1
        assert (
            capsys.readouterr().err == f"error: port {port} does not exist: choose one from 0 to 65535 with {option}.\n"
        )
    with pytest.raises(WatchError, match=f"{port} does not exist"):
        preflight.check_port(port)
    assert browser == []


def test_a_mistake_in_a_config_file_is_one_error_line(browser, capsys, monkeypatch, tmp_path):
    config = tmp_path / "stream.toml"
    config.write_text("dleay_s = 30")
    monkeypatch.setattr(preflight, "load_stream_settings", lambda: load_stream_settings(config))

    assert start_command(free_port()) == 1
    assert capsys.readouterr().err.startswith("error: a file in config/ has a mistake") and browser == []
