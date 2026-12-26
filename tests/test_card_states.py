"""What the server tells the panel: what really happened to each card, and whether the feed is alive."""

import json
import os
from pathlib import Path

import pytest
from live_fixtures import rules, stream, tick_end, tick_of
from swing_fixtures import fitted_model
from test_delivery import LOOSE, NowLoop

from deadlock_winprob import stream_server
from deadlock_winprob.delivery import NO_CARDS, StreamSettings
from deadlock_winprob.live_events import RawEvent, read_recording
from deadlock_winprob.stream_server import WARNING, StreamServer

GAME_S = 1700  # the game clock when a test starts
RECORDINGS = Path(__file__).parent.parent / "recordings"


class Desk:
    """A server on a clock the test moves. A second of the game passes every second, unless it is stopped."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, **settings) -> None:
        self.now = 0.0
        self.seconds = 0
        self.on_stream: list[str] = []
        self.told: list[dict] = []  # the statuses a panel got
        monkeypatch.setattr(stream_server.time, "monotonic", lambda: self.now)
        monkeypatch.setattr(stream_server, "broadcast", self.sent)
        self.server = StreamServer(StreamSettings(**settings))
        self.server.panels.add("a panel")
        self.open_overlay()

    def sent(self, connections: set, text: str) -> None:
        message = json.loads(text)
        if connections is self.server.overlays and connections and message["type"] == "swing":
            self.on_stream.append(message["id"])
        elif connections is self.server.panels and message["type"] == "status":
            self.told.append(message)

    def open_overlay(self) -> None:
        self.server.overlays.add("the overlay page")

    def close_overlay(self) -> None:
        self.server.overlays.clear()

    def reload_overlay(self) -> None:
        self.close_overlay()
        self.server.overlays.add("the page, loaded again")

    def run_to(self, seconds: float, data: bool = True, game: bool = True) -> "Desk":
        """Play up to this moment, as the server's own loop does: data comes in, and the game moves on."""
        while round(self.now, 1) < seconds:
            self.now = round(self.now + 0.1, 1)
            if self.now == int(self.now):
                if data:
                    self.server.heard(tick=round(self.now) * 64)
                if data and game:
                    self.seconds += 1
                    self.server.publish({"type": "tick", "t_s": GAME_S + self.seconds, "p_team0": 0.5, "odds": ""})
            self.server.release()
        return self

    def swing(self, name: str, held: str | None = None, trigger: str | None = None) -> None:
        self.server.publish(
            {
                "type": "swing",
                "id": name,
                "trigger": trigger,
                "t_s": GAME_S + self.seconds,
                "on_air": held is None,
                "held": held,
                "card": {"lines": ["", ""]},
            }
        )

    def click(self, cmd: str, value) -> None:
        self.server.command({"cmd": cmd, "value": value})

    def card(self, name: str) -> dict:
        return self.server.status()["cards"][name]

    def feed(self) -> dict:
        return self.server.status()["feed"]


@pytest.fixture
def desk(monkeypatch):
    return lambda **settings: Desk(monkeypatch, **settings)


# A card on its way to the stream


def test_a_card_says_when_it_goes_out_then_is_on_air_only_while_it_is_on_screen(desk):
    at = desk(delay_s=20)
    at.run_to(5).swing("walker")

    assert at.card("walker") == {"state": "queued", "in_s": 20}
    assert at.run_to(10).card("walker") == {"state": "queued", "in_s": 15}
    assert at.run_to(24.5).card("walker") == {"state": "queued", "in_s": 1}
    assert at.run_to(25).card("walker") == {"state": "on air"}
    assert at.run_to(32.9).card("walker") == {"state": "on air"}
    assert at.run_to(33).card("walker") == {"state": "aired", "game_s": GAME_S + 25}
    assert at.run_to(600).card("walker") == {"state": "aired", "game_s": GAME_S + 25}
    assert at.on_stream == ["walker"]


def test_the_time_a_card_stays_on_screen_is_the_setting(desk):
    at = desk(delay_s=0, card_s=12)
    at.run_to(5).swing("walker")

    assert at.run_to(16.9).card("walker")["state"] == "on air"
    assert at.run_to(17.2).card("walker")["state"] == "aired"


def test_two_cards_at_once_the_second_is_not_on_air_until_the_first_has_left(desk):
    at = desk(delay_s=10)
    at.run_to(5).swing("walker")
    at.swing("shrine")

    assert [at.run_to(15).card(name)["state"] for name in ("walker", "shrine")] == ["on air", "queued"]
    assert at.card("shrine")["in_s"] == 9  # 8 s of the first card and its fade out
    assert [at.run_to(23.2).card(name)["state"] for name in ("walker", "shrine")] == ["aired", "queued"]
    assert [at.run_to(23.6).card(name)["state"] for name in ("walker", "shrine")] == ["aired", "on air"]
    assert at.run_to(31.6).card("shrine") == {"state": "aired", "game_s": GAME_S + 23}


def test_a_patron_takes_the_place_of_the_card_on_screen_and_comes_before_the_waiting_ones(desk):
    """The same times as on the page: test_dial_page.py plays this there."""
    at = desk(delay_s=0)
    at.run_to(5).swing("walker")
    at.swing("shrine")
    at.run_to(8).swing("patron", trigger="Patron")
    names = ("walker", "patron", "shrine")

    assert [at.run_to(8.2).card(name) for name in names] == [
        {"state": "aired", "game_s": GAME_S + 5},
        {"state": "queued", "in_s": 1},
        {"state": "queued", "in_s": 9},
    ]
    assert [at.run_to(8.8).card(name)["state"] for name in names] == ["aired", "on air", "queued"]
    assert [at.run_to(16.8).card(name)["state"] for name in names] == ["aired", "aired", "queued"]
    assert [at.run_to(17.3).card(name)["state"] for name in names] == ["aired", "aired", "on air"]
    assert at.run_to(25.3).card("shrine")["state"] == "aired"


def test_a_patron_is_next_when_a_card_is_leaving_and_waits_for_another_patron(desk):
    at = desk(delay_s=0)
    at.run_to(5).swing("walker")
    at.swing("shrine")
    at.run_to(13.2).swing("patron", trigger="Patron")
    at.run_to(15).swing("other patron", trigger="Patron")
    names = ("patron", "other patron", "shrine")

    assert [at.run_to(15.2).card(name)["state"] for name in names] == ["on air", "queued", "queued"]
    assert [at.run_to(22.3).card(name)["state"] for name in names] == ["aired", "on air", "queued"]
    assert [at.run_to(30.8).card(name)["state"] for name in names] == ["aired", "aired", "on air"]


def test_after_the_odds_line_the_next_card_comes_at_once(desk):
    """On the page too: test_dial_page.py plays this there."""
    at = desk(delay_s=0)
    at.run_to(5).swing("walker")
    at.run_to(6).click("display", "odds")
    at.run_to(7).click("display", "cards")
    at.run_to(8).swing("patron", trigger="Patron")

    assert at.run_to(8.2).card("patron") == {"state": "on air"}
    assert at.run_to(16.2).card("patron")["state"] == "aired"


def test_a_changed_delay_moves_the_time_a_waiting_card_goes_out(desk):
    at = desk(delay_s=60)
    at.run_to(5).swing("walker")
    at.run_to(15).click("delay", 30)

    assert at.card("walker") == {"state": "queued", "in_s": 20}
    assert at.run_to(35).card("walker") == {"state": "on air"}


# Not shown


def test_a_card_is_not_on_air_when_no_overlay_page_is_open(desk):
    at = desk(delay_s=5)
    at.close_overlay()
    at.run_to(5).swing("walker")
    at.run_to(10)

    assert at.card("walker") == {"state": "not shown", "why": "no overlay"}
    at.open_overlay()
    assert at.run_to(60).card("walker") == {"state": "not shown", "why": "no overlay"}  # the page never got it


@pytest.mark.parametrize(("display", "why"), [("odds", "odds line"), ("dial", "small dial")])
def test_a_card_is_not_on_air_while_the_overlay_shows_the_live_odds(desk, display, why):
    at = desk(delay_s=5, display=display)
    at.run_to(5).swing("walker")

    assert at.run_to(10).card("walker") == {"state": "not shown", "why": why}
    at.click("display", "cards")
    assert at.run_to(11).card("walker") == {"state": "not shown", "why": why}


@pytest.mark.parametrize("why", ["no overlay", "odds line", "small dial"])
def test_a_card_behind_another_is_lost_when_the_overlay_goes(desk, why):
    at = desk(delay_s=0)
    at.run_to(5).swing("walker")
    at.swing("shrine")
    at.run_to(8)
    at.close_overlay() if why == "no overlay" else at.click(
        "display", {name: display for display, name in NO_CARDS.items()}[why]
    )
    at.run_to(8.1)

    assert at.card("walker") == {"state": "aired", "game_s": GAME_S + 5}  # it was seen, and is off the screen now
    assert at.card("shrine") == {"state": "not shown", "why": why}


def test_an_overlay_that_opens_again_shows_the_next_card_at_once(desk):
    at = desk(delay_s=0)
    at.run_to(5).swing("walker")
    at.swing("shrine")
    at.run_to(6).close_overlay()
    at.run_to(7).open_overlay()
    at.swing("patron")

    assert at.run_to(7.1).card("patron") == {"state": "on air"}  # the page starts with no card in its queue


def test_an_overlay_page_loaded_again_has_none_of_its_cards(desk):
    # A reload takes less than the 0.1 s between two looks at the pages.
    at = desk(delay_s=0)
    at.run_to(5).swing("walker")
    at.swing("shrine")
    at.run_to(6).reload_overlay()
    at.swing("patron")
    at.run_to(6.1)

    assert at.card("walker") == {"state": "aired", "game_s": GAME_S + 5}
    assert at.card("shrine") == {"state": "not shown", "why": "no overlay"}
    assert at.card("patron") == {"state": "on air"}


def test_a_card_stays_on_air_while_one_of_the_pages_that_got_it_is_open(desk):
    at = desk(delay_s=0)
    at.server.overlays.add("a second page")
    at.run_to(5).swing("walker")
    at.run_to(6).server.overlays.remove("the overlay page")

    assert at.run_to(7).card("walker") == {"state": "on air"}


def test_a_card_lost_to_the_odds_line_takes_no_time_from_the_next_one(desk):
    at = desk(delay_s=0)
    at.run_to(5).swing("walker")
    at.swing("shrine")
    at.run_to(6).click("display", "odds")
    at.run_to(7).click("display", "cards")
    at.run_to(14).swing("patron")

    assert at.run_to(14.1).card("patron") == {"state": "on air"}
    assert at.run_to(22.1).card("patron")["state"] == "aired"


def test_the_panel_is_told_only_what_changed(desk):
    at = desk(mode="manual")
    at.run_to(5)
    at.told.clear()

    assert at.run_to(15).told == []
    at.swing("walker")
    at.told.clear()
    assert [m["cards"]["walker"]["age_s"] for m in at.run_to(25).told] == list(range(1, 11))


# How many overlay pages are open


def test_the_panel_is_told_how_many_overlay_pages_are_open(desk):
    at = desk()
    at.run_to(5)
    at.told.clear()

    assert at.server.status()["overlays"] == 1
    at.server.overlays.add("OBS")
    at.run_to(5.2)
    at.close_overlay()
    at.run_to(5.4)
    assert [m["overlays"] for m in at.told] == [2, 0]  # told at once, although nothing else changed


# Manual mode


def test_the_newest_waiting_card_is_fresh_for_60_s_after_its_swing(desk):
    at = desk(mode="manual")
    at.run_to(5).swing("walker")

    assert at.card("walker") == {"state": "waiting", "age_s": 0, "fresh_s": 60}
    assert at.run_to(15).card("walker") == {"state": "waiting", "age_s": 10, "fresh_s": 50}
    assert at.run_to(64).card("walker") == {"state": "waiting", "age_s": 59, "fresh_s": 1}
    assert at.run_to(65).card("walker") == {"state": "waiting", "age_s": 60, "fresh_s": 0}
    assert at.run_to(425).card("walker") == {"state": "waiting", "age_s": 420, "fresh_s": 0}


@pytest.mark.parametrize(("delay_s", "fresh_s"), [(20, 60), (90, 90)])
def test_a_card_is_fresh_until_the_later_of_60_s_and_the_stream_delay(desk, delay_s, fresh_s):
    at = desk(mode="manual", delay_s=delay_s)
    at.run_to(5).swing("walker")

    assert at.card("walker")["fresh_s"] == fresh_s


def test_only_the_newest_waiting_card_is_fresh(desk):
    at = desk(mode="manual")
    at.run_to(5).swing("walker")
    at.run_to(15).swing("shrine")

    assert at.card("walker") == {"state": "waiting", "age_s": 10, "fresh_s": 0}
    assert at.card("shrine") == {"state": "waiting", "age_s": 0, "fresh_s": 60}
    at.click("drop", "shrine")
    assert at.card("walker")["fresh_s"] == 50


def test_a_sent_card_goes_out_with_the_stream_and_a_late_one_at_once(desk):
    at = desk(mode="manual", delay_s=30)
    at.run_to(5).swing("walker")
    at.run_to(15).click("send", "walker")

    assert at.card("walker") == {"state": "queued", "in_s": 20}
    assert at.run_to(35).card("walker") == {"state": "on air"}
    at.run_to(50).swing("shrine")
    at.run_to(150).click("send", "shrine")
    assert at.run_to(150.1).card("shrine") == {"state": "on air"}


def test_a_dropped_card_and_a_held_one_say_so(desk):
    at = desk(mode="manual")
    at.run_to(5).swing("walker")
    at.swing("fight", held="no objective")
    at.click("drop", "walker")

    assert at.run_to(100).card("walker") == {"state": "dropped"}
    assert at.card("fight") == {"state": "held", "why": "no objective"}
    assert at.on_stream == []


@pytest.mark.parametrize("winner", [0, None])
def test_a_waiting_card_can_be_sent_until_the_end_of_the_match_is_on_stream(desk, winner):
    at = desk(mode="manual", delay_s=20)
    at.run_to(5).swing("walker")
    at.run_to(8).swing("patron")
    at.run_to(30).server.publish({"type": "end", "winner": winner})

    assert at.run_to(45, data=False).card("walker")["state"] == "waiting"
    at.click("send", "walker")
    assert at.run_to(45.1, data=False).card("walker") == {"state": "on air"}
    assert at.run_to(49.8, data=False).card("patron")["state"] == "waiting"
    assert at.run_to(50.1, data=False).card("patron") == {"state": "not sent"}
    assert at.run_to(60, data=False).card("walker")["state"] == "aired"  # a card on screen finishes
    assert at.on_stream == ["walker"]


@pytest.mark.parametrize("cmd", ["send", "drop"])
def test_a_click_that_comes_after_the_end_changes_nothing(desk, cmd):
    at = desk(mode="manual")
    at.run_to(5).swing("walker")
    at.run_to(10).server.publish({"type": "end", "winner": 0})
    at.run_to(10.1, data=False).click(cmd, "walker")

    assert at.run_to(20, data=False).card("walker") == {"state": "not sent"}
    assert at.on_stream == []


def test_a_delay_changed_after_the_end_moves_the_moment_the_buttons_go(desk):
    at = desk(mode="manual", delay_s=20)
    at.run_to(5).swing("walker")
    at.run_to(30).server.publish({"type": "end", "winner": 0})
    at.click("delay", 60)

    assert at.run_to(89.8, data=False).card("walker")["state"] == "waiting"
    assert at.run_to(90.1, data=False).card("walker") == {"state": "not sent"}


def test_the_end_changes_only_the_cards_that_wait_for_a_click(desk):
    at = desk(mode="manual", delay_s=20)
    at.run_to(5).swing("walker")
    at.swing("fight", held="no objective")
    at.swing("shrine")
    at.swing("guardian")
    at.click("drop", "shrine")
    at.click("mode", "auto")
    at.run_to(29).swing("patron")
    at.run_to(30).server.publish({"type": "end", "winner": 0})

    assert at.run_to(50.1, data=False).card("walker") == at.card("guardian") == {"state": "not sent"}
    assert at.card("fight") == {"state": "held", "why": "no objective"} and at.card("shrine") == {"state": "dropped"}
    assert at.card("patron") == {"state": "on air"}


def test_a_lost_feed_is_not_the_end_of_the_game_so_its_cards_can_still_be_sent(desk):
    at = desk(mode="manual")
    at.run_to(5).swing("walker")
    at.run_to(10).server.publish({"type": "end", "error": "live feed lost: gave up after 5 attempts"})

    assert at.run_to(20, data=False).card("walker")["state"] == "waiting"
    at.click("send", "walker")
    assert at.run_to(20.1, data=False).card("walker") == {"state": "on air"}


def test_a_panel_opened_late_is_told_the_same(desk):
    import asyncio

    at = desk(mode="manual", delay_s=5)
    for start, name in ((5, "walker"), (30, "shrine"), (60, "patron")):
        at.run_to(start).swing(name)
    at.click("send", "walker")
    at.click("drop", "shrine")
    at.run_to(65)

    class Panel:
        request = type("Request", (), {"path": "/panel"})
        got: list[dict] = []

        async def send(self, text: str) -> None:
            self.got.append(json.loads(text))

        def __aiter__(self):
            return self

        async def __anext__(self):
            raise StopAsyncIteration

    asyncio.run(at.server.handler(Panel()))
    status = Panel.got[-1]
    assert status == {"type": "status", **at.server.status()}
    assert {name: card["state"] for name, card in status["cards"].items()} == {
        "walker": "on air",
        "shrine": "dropped",
        "patron": "waiting",
    }


# The feed


def test_ten_seconds_without_data_is_a_late_feed(desk):
    """When it ends is in test_late_feed.py."""
    at = desk()

    assert at.run_to(20).feed() == {"state": "live"}
    assert at.run_to(29.9, data=False).feed() == {"state": "live"}
    assert at.run_to(30, data=False).feed() == {"state": "late", "silent_s": 10, "behind_s": 10, "on_stream": True}
    assert at.run_to(47, data=False).feed() == {"state": "late", "silent_s": 27, "behind_s": 27, "on_stream": True}


def test_a_pause_of_five_minutes_is_a_pause_and_not_a_late_feed(desk):
    at = desk()
    at.run_to(20).server.heard(paused=True)

    assert at.feed() == {"state": "paused", "silent_s": 0}  # at once: the game says so
    assert [at.run_to(t, game=False).feed() for t in range(21, 320)] == [{"state": "paused", "silent_s": 0}] * 299
    at.server.heard(paused=False)
    assert at.feed() == {"state": "live"}
    assert at.run_to(400).feed() == {"state": "live"}


def test_a_pause_says_when_its_data_stopped_too(desk):
    # In 157278939 no data came for 30 s of a 37 s pause.
    at = desk()
    at.run_to(20).server.heard(paused=True)

    assert at.run_to(29.9, data=False).feed() == {"state": "paused", "silent_s": 0}
    assert at.run_to(45, data=False).feed() == {"state": "paused", "silent_s": 25}


def test_data_without_a_new_second_of_the_game_is_late_too(desk):
    at = desk()
    at.run_to(20)

    assert at.run_to(35, game=False).feed() == {"state": "late", "silent_s": 15, "behind_s": 15, "on_stream": True}


def test_before_the_first_second_the_panel_waits_for_the_game(desk):
    at = desk()

    assert at.run_to(300, data=False).feed() == {"state": "waiting"}
    assert at.run_to(330, game=False).feed() == {"state": "waiting"}


def test_an_ended_feed_is_not_late(desk):
    at = desk()
    at.run_to(20)
    at.server.publish({"type": "end", "winner": 0})

    assert at.run_to(100, data=False).feed() == {"state": "ended"}


def played(monkeypatch: pytest.MonkeyPatch, events: list, moments: list[float]) -> list[tuple[int, int | None, str]]:
    """Every second while these events arrive at these moments, through the real feed(): the moment, the
    game clock and the state of the feed."""
    at = Desk(monkeypatch)
    seen = []

    def arriving():
        for event, moment in zip(events, moments):
            while int(at.now) < int(moment):
                at.now = int(at.now) + 1
                seen.append((at.now, (at.server.last_tick or {}).get("t_s"), at.feed()["state"]))
            at.now = moment
            yield event

    stream_server.feed(at.server, NowLoop(), arriving(), fitted_model(), LOOSE)
    return seen


def test_the_real_feed_tells_a_pause_from_a_late_feed(monkeypatch):
    events, moments = [], []
    for event in stream(until=30.0):
        events.append(event)
        moments.append(json.loads(event.data).get("game_time", 0.0) if event.name != "end" else 30.0)
    events, moments = events[:-1], moments[:-1]  # without its end
    events += [rules(30.0, paused=True), *(tick_end(30.0 + i) for i in range(1, 65))]
    moments += [30.0 + i for i in range(65)]
    events += [
        rules(31.0, paused=False),
        tick_end(31.0, tick=tick_of(96.0)),
        tick_end(32.0, tick=tick_of(97.0)),
        tick_end(33.0, tick=tick_of(120.0)),
    ]
    moments += [95.5, 95.5, 96.5, 120.0]  # the last one after 23 s of nothing

    states = {moment: state for moment, _, state in played(monkeypatch, events, moments)}

    assert {states[t] for t in states if 5 <= t <= 30} == {"live"}
    assert {states[t] for t in states if 32 <= t <= 95} == {"paused"}
    assert {states[t] for t in states if 97 <= t <= 105} == {"live"}
    assert {states[t] for t in states if 107 <= t <= 119} == {"late"}


def test_the_real_feed_is_late_until_it_has_caught_up(monkeypatch):
    """Through feed(): the server's clock is read from the ticks themselves."""
    events, moments = [], []
    for event in stream(until=120.0)[:-1]:
        game_time = json.loads(event.data).get("game_time", 0.0)
        events.append(event)
        moments.append(
            game_time if game_time <= 30 or game_time >= 87 else 70 + (game_time - 30) / 3.4
        )  # 40 s of nothing

    states = {moment: state for moment, _, state in played(monkeypatch, events, moments)}

    assert {states[t] for t in states if 5 <= t <= 39} == {"live"}
    assert {states[t] for t in states if 42 <= t <= 83} == {"late"}
    assert {states[t] for t in states if 88 <= t <= 119} == {"live"}


def test_seconds_that_wait_for_the_event_loop_are_as_old_as_they_are(monkeypatch):
    """After a stall the feed's thread reads far ahead of the event loop, which still has to publish the seconds."""

    class SlowLoop:
        waiting: list = []

        def call_soon_threadsafe(self, callback, *args):
            self.waiting.append((callback, args))

    at, loop = Desk(monkeypatch), SlowLoop()
    seen = []

    def run_loop():
        while loop.waiting:
            callback, args = loop.waiting.pop(0)
            callback(*args)
            seen.append((at.now - (at.server.last_tick or {"t_s": at.now})["t_s"], at.feed()["state"]))

    def arriving():
        for event in stream(until=100.0)[:-1]:
            game_time = json.loads(event.data).get("game_time", 0.0)
            if game_time <= 30:
                at.now = game_time
                yield event
                run_loop()
            else:  # all the rest at once, 100 s after the start
                at.now = 100.0
                yield event

    stream_server.feed(at.server, loop, arriving(), fitted_model(), LOOSE)
    run_loop()

    assert {state for age, state in seen if age >= 12} == {"late"}
    assert [state for _, state in seen if state != "ended"][-1] == "live"


def test_a_warning_of_this_program_is_no_sign_of_life(monkeypatch):
    at, seen = Desk(monkeypatch), []

    def arriving():
        yield from (event for event in stream(until=30.0) if event.name != "end")
        yield rules(30.0, paused=True)
        for at.now in (5.0, 10.0, 20.0):
            yield RawEvent(WARNING, "The recording stopped.", 0.0)
            seen.append(at.feed())

    stream_server.feed(at.server, NowLoop(), arriving(), fitted_model(), LOOSE)

    assert seen == [{"state": "paused", "silent_s": silent_s} for silent_s in (0, 10, 20)]
    assert [m["text"] for m in at.server.history if m["type"] == "warning"] == ["The recording stopped."] * 3


@pytest.mark.skipif(
    not os.environ.get("REPLAY_RECORDINGS"), reason="set REPLAY_RECORDINGS=1 to replay the recorded matches"
)
def test_a_recorded_match_with_a_pause_and_a_hole_in_its_data(monkeypatch):
    """157278939 was paused for 37 s at 29:02, and its data stopped for 31 s at 22:35."""
    events = list(read_recording(RECORDINGS / "157278939.jsonl.gz"))
    seen = played(monkeypatch, events, [e.received - events[0].received for e in events])
    at = {game_s: [state for _, g, state in seen if g == game_s] for game_s in (1741, 1355)}

    assert set(at[1741]) <= {"live", "paused"} and at[1741].count("paused") >= 35
    assert set(at[1355]) == {"late"} and len(at[1355]) >= 30  # already 13 s behind when the data stops
    joined = [(game_s, state) for _, game_s, state in seen if game_s and game_s < 1100]
    assert {state for game_s, state in joined if game_s < 868} == {
        "late"
    }  # three heroes were dead when it was joined: no % until all are back
    assert {state for game_s, state in joined if game_s >= 868} == {"live"}
