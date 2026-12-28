"""What happens when the live feed stops for a while and then sends what it missed: an old % is never shown
as if it were live, and the stream delay hides the stall when it is long enough.

A second of the game is late when it comes later than the best one of the match did, by the server's own
tick count. That count goes on in a pause, so a pause changes nothing to it."""

import asyncio
import json
from dataclasses import replace
from pathlib import Path

import pytest
from live_fixtures import tick_end, tick_of, ticks

from deadlock_winprob import feed_clock, stream_server
from deadlock_winprob.delivery import StreamSettings
from deadlock_winprob.feed_clock import FeedClock, noted
from deadlock_winprob.live_events import RawEvent
from deadlock_winprob.stream_server import StreamServer

TICKS_PER_S = 64
GAME_S = 1000  # the game clock at the first second
# From three of our recordings: [second of the game, server clock, receive time] for each second, all from 0
# at the first one. In a pause: "pause" and "go" where it starts and ends, "data" for its other data.
ARRIVALS = json.loads((Path(__file__).parent / "fixtures" / "feed_arrivals.json").read_text())


class Broadcast:
    """A server on a clock the test moves, with what its overlay and its panel get and when."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, notes: Path | None = None, **settings) -> None:
        self.now = 0.0
        self.to_overlay: list[tuple[float, dict]] = []
        self.to_panel: list[tuple[float, dict]] = []
        monkeypatch.setattr(stream_server.time, "monotonic", lambda: self.now)
        monkeypatch.setattr(stream_server, "broadcast", self.sent)
        self.server = StreamServer(StreamSettings(**settings), notes)
        self.server.panels.add("a panel")
        self.server.overlays.add("the overlay page")

    def sent(self, connections: set, text: str) -> None:
        if connections is self.server.overlays:
            self.to_overlay.append((self.now, json.loads(text)))
        elif connections is self.server.panels:
            self.to_panel.append((self.now, json.loads(text)))

    def wait(self, until: float) -> "Broadcast":
        """Until this moment, as the server's own loop does."""
        while round(self.now, 1) < until:
            self.now = round(self.now + 0.1, 1)
            self.server.release()
        return self

    def second(self, s: int, clock: float | None = None) -> None:
        """This second of the game arrives now."""
        self.server.heard(tick=round((s if clock is None else clock) * TICKS_PER_S))
        self.server.publish({"type": "tick", "t_s": GAME_S + s, "p_team0": 0.6, "odds": ""})
        self.server.release()

    def swing(self, name: str) -> None:
        self.server.publish(
            {"type": "swing", "id": name, "t_s": GAME_S, "on_air": True, "held": None, "card": {"lines": ["", ""]}}
        )
        self.server.release()

    def publish(self, message: dict) -> None:
        self.server.publish(message)
        self.server.release()

    def went_out(self, kind: str) -> float:
        """When the overlay got its last message of this type."""
        return next(moment for moment, m in reversed(self.to_overlay) if m["type"] == kind)

    def play(self, arrivals: list[tuple], each=None) -> "Broadcast":
        """Rows of ARRIVALS at their own times. each(now) is called every tenth of a second in between."""
        for what, clock, moment in arrivals:
            while round(self.now, 1) < moment:
                self.wait(round(self.now + 0.1, 1))
                if each:
                    each(self.now)
            if isinstance(what, int):
                self.second(what, clock)
            else:
                paused = {"pause": True, "go": False}.get(what)
                self.server.heard(paused=paused, tick=round(clock * TICKS_PER_S))
        return self

    def feed(self) -> dict:
        return self.server.status()["feed"]

    def hidden(self) -> bool:
        """Did the overlay last hear that what it shows is late?"""
        return ([m["late"] for _, m in self.to_overlay if m["type"] == "late"] or [False])[-1]

    def seconds_on_stream(self) -> list[tuple[int, float]]:
        return [(m["t_s"] - GAME_S, moment) for moment, m in self.to_overlay if m["type"] == "tick"]


@pytest.fixture
def broadcast(monkeypatch):
    return lambda **settings: Broadcast(monkeypatch, **settings)


def steady(first: int, last: int, late_by: float = 0) -> list[tuple[int, float, float]]:
    return [(s, s, s + late_by) for s in range(first, last + 1)]


# 60 s live, then nothing for 40 s, then five seconds of the game each second until the feed has caught up
STALL = [*steady(0, 60), *((s, s, 100 + (s - 61) / 5) for s in range(61, 110)), *steady(110, 200)]


# The state of the feed


def test_a_stall_is_late_until_the_feed_has_caught_up_and_not_only_until_the_next_data(broadcast):
    at, seen = broadcast(), {}
    at.play(STALL, each=lambda now: seen.update({now: at.feed()}))

    assert seen[69.9] == {"state": "live"}
    assert seen[70] == {"state": "late", "silent_s": 10, "behind_s": 10, "on_stream": True}
    assert seen[99.9] == {"state": "late", "silent_s": 39, "behind_s": 39, "on_stream": True}
    assert seen[100.1] == {
        "state": "late",
        "silent_s": 0,
        "behind_s": 39,
        "on_stream": True,
    }  # data again, and an old %
    assert seen[105.1] == {"state": "late", "silent_s": 0, "behind_s": 19, "on_stream": True}
    assert seen[108.1] == {"state": "late", "silent_s": 0, "behind_s": 7, "on_stream": True}  # under 10, not yet live
    assert {json.dumps(state) for now, state in seen.items() if now >= 109} == {'{"state": "live"}'}


@pytest.mark.parametrize("same", [True, False])
def test_a_match_40_s_behind_that_is_opened_again_is_not_live(broadcast, same):
    """The best second of the match still counts. Another match has its own."""
    at = broadcast().play(steady(0, 60)).wait(100)
    at.server.reset(None, same_match=same)
    at.play([(s, s, s + 40) for s in range(61, 64)])

    assert at.feed() == (
        {"state": "late", "silent_s": 0, "behind_s": 40, "on_stream": True} if same else {"state": "live"}
    )
    assert [m["late"] for moment, m in at.to_overlay if m["type"] == "late" and moment > 100] == (
        [True] if same else []
    )


def test_a_feed_seven_seconds_behind_is_live(broadcast):
    at, states = broadcast(), set()
    at.play([*steady(0, 60), *steady(61, 200, late_by=7)], each=lambda now: states.add(at.feed()["state"]))

    assert states - {"waiting"} == {"live"}
    assert not at.hidden()


def test_between_five_and_ten_seconds_behind_nothing_flickers(broadcast):
    at, states = broadcast(), []
    in_bursts = [11, 10, 9, 8, 7, 6]  # six seconds at once: from 6 s behind to 12 s until the next six
    behind = [0] * 20 + [8, 6] * 20 + in_bursts * 10 + [0] * 20 + [8, 6] * 20
    arrivals, now = [], 0.0
    for s, late_by in enumerate(behind):
        now = max(now, s + late_by)
        arrivals.append((s, s, now))
    at.play(arrivals, each=lambda now: states.append(at.feed()["state"]))

    changes = [state for state, before in zip(states, [None, *states]) if state != before]
    assert changes == ["live", "late", "live"]


def test_a_short_silence_while_catching_up_is_not_called_a_silence(broadcast):
    # In the recordings the feed is silent for up to 5.6 s while it catches up.
    at = broadcast()
    at.play([*steady(0, 60), (61, 61, 100)])

    assert at.wait(105.6).feed() == {"state": "late", "silent_s": 0, "behind_s": 44, "on_stream": True}
    assert at.wait(107).feed() == {"state": "late", "silent_s": 7, "behind_s": 46, "on_stream": True}


@pytest.mark.parametrize("per_s", [64, 32])
def test_a_tick_that_comes_3_seconds_early_does_not_make_the_rest_look_late(per_s):
    """Late is counted from the best second of the match, so one early tick would add its 3 s to all that follow."""

    def at_rate(event):
        return replace(
            event, data=json.dumps(json.loads(event.data) | {"tick": json.loads(event.data)["tick"] * per_s // 64})
        )

    in_time = [(100.0 + i / 4, at_rate(tick)) for i, tick in enumerate(ticks(1.0, 60.0))]
    early = (in_time[116][0], at_rate(tick_end(33.0)))  # with the tick of 30 s
    clock = FeedClock()

    def events():
        nonlocal now
        for at, event in [*in_time[:117], early, *in_time[117:]]:
            now = at
            yield event

    now = 0.0
    passed = list(noted(events(), lambda paused, tick: clock.heard(now, paused, tick)))

    assert passed == [tick for _, tick in in_time]
    assert clock.best == in_time[0][0] - tick_of(1.0) / TICKS_PER_S
    assert clock.best + clock.tick_s == in_time[-1][0]  # not late at the end


def test_a_tick_that_comes_3_seconds_early_just_after_joining_is_left_out_at_32_ticks_a_second_too():
    def at(tick: int) -> RawEvent:
        return RawEvent("tick_end", json.dumps({"tick": tick, "game_time": tick / 32}), 0.0)

    in_time = [at(9600), at(9601), at(9602)]

    assert list(noted([in_time[0], at(9696), *in_time[1:]], lambda paused, tick: None)) == in_time


def starts_at_tick_0(per_s: int, game_time_of_tick_1: float) -> list[RawEvent]:
    """Every tick of the first 5 seconds of a match."""
    times = {0: 0.0, 1: game_time_of_tick_1}
    return [
        RawEvent("tick_end", json.dumps({"tick": tick, "game_time": times.get(tick, tick / per_s)}), 100 + tick / per_s)
        for tick in range(5 * per_s + 1)
    ]


@pytest.mark.parametrize("per_s", [64, 32])
@pytest.mark.parametrize("skips_a_tick", [True, False])
def test_a_match_followed_from_its_first_tick_is_not_read_at_half_its_rate(per_s, skips_a_tick):
    """The game time of ticks 0 and 1 is 0 in a real one: tick 2 then looks like two ticks of game time."""
    clock, heard = FeedClock(), []
    for event in noted(starts_at_tick_0(per_s, 0.0 if skips_a_tick else 1 / per_s), lambda *said: heard.append(said)):
        while heard:
            clock.heard(event.received, *heard.pop(0))

    assert clock.tick_s == 5
    assert clock.best == 100


# Pauses


def paused(first: int, last: int, late_by: float = 0) -> list[tuple[str, float, float]]:
    """A pause of the game, by the server's clock: its data comes every second."""
    return [
        ("pause", first, first + late_by),
        *(("data", s, s + late_by) for s in range(first + 1, last)),
        ("go", last, last + late_by),
    ]


def test_a_pause_of_five_minutes_is_never_late(broadcast):
    at, seen = broadcast(), {}
    after = [(61 + i, 360 + i, 360 + i) for i in range(1, 60)]
    at.play([*steady(0, 60), *paused(60, 360), *after], each=lambda now: seen.update({now: at.feed()["state"]}))

    assert {seen[t] for t in seen if 61 <= t <= 359} == {"paused"}
    assert {seen[t] for t in seen if t > 361} == {"live"}
    assert not any(m["type"] == "late" for _, m in at.to_overlay)


def test_a_stall_that_begins_in_a_pause_and_ends_after_it_is_late(broadcast):
    # The game goes on at 90 s, but the feed says so at 130 s only: its first second is 40 s old.
    at, seen = broadcast(), {}
    pause = [("pause", 60, 60), *(("data", s, s) for s in range(61, 80)), ("go", 90, 130)]
    behind = [(60 + i, 90 + i, 130 + i / 5) for i in range(1, 51)]
    at.play([*steady(0, 60), *pause, *behind], each=lambda now: seen.update({now: at.feed()}))

    assert seen[75] == {"state": "paused", "silent_s": 0}
    assert seen[129]["state"] == "paused" and seen[129]["silent_s"] == 50  # nobody can know yet
    assert seen[131.1] == {"state": "late", "silent_s": 0, "behind_s": 36, "on_stream": True}
    assert at.wait(140.5).feed() == {"state": "live"}


def test_a_stall_that_begins_before_a_pause_and_ends_in_it_is_not_late_in_the_pause(broadcast):
    at, seen = broadcast(), {}
    missed = [(s, s, 100) for s in range(61, 71)]
    pause = [
        ("pause", 70, 100),
        *(("data", s, 100) for s in range(71, 101)),
        *(("data", s, s) for s in range(101, 120)),
        ("go", 120, 120),
    ]
    after = [(70 + i, 120 + i, 120 + i) for i in range(1, 40)]
    at.play([*steady(0, 60), *missed, *pause, *after], each=lambda now: seen.update({now: at.feed()["state"]}))

    assert seen[99] == "late"
    assert {seen[t] for t in seen if 101 <= t <= 119} == {"paused"}
    assert {seen[t] for t in seen if t >= 121} == {"live"}
    assert not at.hidden()


@pytest.mark.parametrize("delay_s", [0, 20])
def test_a_pause_that_follows_a_stall_reaches_the_stream_with_its_delay(broadcast, delay_s):
    """The pause starts at 80 s and is heard at 95 s: the line stays, on the panel's clock and on the stream's."""
    at = broadcast(delay_s=delay_s)
    missed = [(s, s, 95) for s in range(61, 80)]
    pause = [("pause", 80, 95), *(("data", s, 95) for s in range(81, 96)), *(("data", s, s) for s in range(96, 200))]
    at.play([*steady(0, 60), *missed, *pause]).wait(200)

    assert at.feed() == {"state": "paused", "silent_s": 0}
    assert not at.hidden()
    assert [m["late"] for _, m in at.to_overlay if m["type"] == "late"] == [True, False]


def test_a_feed_lost_in_a_pause_is_late_since_the_game_may_go_on(broadcast):
    at = broadcast().play([*steady(0, 60), ("pause", 60, 60)])
    at.server.trouble("No connection to Valve, trying again by itself")

    assert at.wait(69).feed() == {"state": "paused", "silent_s": 0}
    late = {
        "state": "late",
        "silent_s": 30,
        "behind_s": 30,
        "on_stream": True,
        "why": "No connection to Valve, trying again by itself",
    }
    assert at.wait(90).feed() == late and at.hidden()
    at.server.trouble("")
    at.server.heard(tick=90 * TICKS_PER_S)
    assert at.wait(90.5).feed() == {"state": "paused", "silent_s": 0} and not at.hidden()


def test_the_delay_can_be_measured_while_the_percentage_waits(broadcast):
    """The feed has caught up, so its clock is right again."""
    at = broadcast().play(steady(0, 60))
    at.publish({"type": "tick", "t_s": GAME_S + 60, "p_team0": 0.6, "odds": "", "unsure": True})
    at.server.command({"cmd": "sync", "value": str(GAME_S + 80)})

    assert at.feed()["why"] == feed_clock.UNSURE and at.hidden()
    assert {"type": "sync", "offset_s": 20, "suggested_delay_s": 0} in [m for _, m in at.to_panel]


# A new connection


def test_a_new_connection_that_starts_with_tick_0_changes_nothing(broadcast):
    """Every recording starts with a tick 0, before the real count of the match."""
    at, states = broadcast(), []
    late_start = [(s, 1000 + s, s) for s in range(61)]
    at.server.heard(tick=0)
    at.play(late_start, each=lambda now: states.append(at.feed()))
    at.server.heard(tick=0)  # the connection was lost and is back, after a pause that it missed
    at.server.heard(paused=True)
    at.server.heard(paused=False)
    states.append(at.feed())
    at.play([(s, 1000 + s, s) for s in range(61, 100)], each=lambda now: states.append(at.feed()))
    assert {json.dumps(state) for state in states} == {'{"state": "live"}'}

    assert at.wait(120).feed()["behind_s"] == 21  # 99 was the last second


# What goes out on stream


@pytest.mark.parametrize("delay_s", [0, 20, 60])
def test_without_a_stall_every_message_goes_out_the_delay_after_it_came(broadcast, delay_s):
    """A normal feed is up to 4 s behind its best moment, a little more or less each second."""
    at = broadcast(delay_s=delay_s)
    behind = [0, 1.5, 3, 4, 3, 2, 2.5, 1.5, 0.5]
    arrivals = [(s, s, s + behind[s % 9]) for s in range(200)]
    at.play(arrivals).wait(arrivals[-1][2] + delay_s)

    assert at.seconds_on_stream() == [(s, pytest.approx(moment + delay_s)) for s, _, moment in arrivals]
    assert {m["type"] for _, m in at.to_overlay} == {"tick"}


def test_a_long_enough_delay_hides_a_stall_whole(broadcast):
    at = broadcast(delay_s=60)
    at.play(STALL).wait(260)

    times = dict(at.seconds_on_stream())
    assert sorted(times) == list(range(201))
    assert all(
        60 <= moment - s <= 64.1 for s, moment in times.items()
    )  # each at its own time, as if it had come in time
    assert not any(m["type"] == "late" for _, m in at.to_overlay)


def test_the_panel_says_that_the_stream_does_not_show_a_stall_the_delay_hides(broadcast):
    at = broadcast(delay_s=60)
    at.play(STALL[:61])

    assert at.wait(94).feed() == {"state": "late", "silent_s": 34, "behind_s": 34, "on_stream": False}


def test_without_a_delay_the_overlay_hears_that_it_is_late_and_then_live(broadcast):
    at = broadcast()
    at.play(STALL)

    told = [(moment, m["late"]) for moment, m in at.to_overlay if m["type"] == "late"]
    assert [late for _, late in told] == [True, False]
    assert told[0][0] == pytest.approx(70, abs=0.2)
    assert 108 <= told[1][0] <= 109


def test_a_short_delay_hides_a_part_of_the_stall(broadcast):
    at = broadcast(delay_s=20)
    at.play(STALL).wait(220)

    told = [(moment, m["late"]) for moment, m in at.to_overlay if m["type"] == "late"]
    assert [late for _, late in told] == [True, False]
    assert told[0][0] == pytest.approx(90, abs=0.2)  # 20 s after the panel
    assert 103 <= told[1][0] <= 105  # the feed is still 20 s behind then, which the delay covers


def test_seconds_never_go_out_in_another_order_or_twice(broadcast):
    # A session starts up to 26 s behind and catches up at once: each second is then the best one so far.
    start = [(s, s, 26 + s / 10) for s in range(26)]
    for delay_s in (0, 20, 60):
        at = broadcast(delay_s=delay_s)
        at.play([*start, *((s, s, max(s, 28.6)) for s in range(26, 100))]).wait(100 + delay_s + 5)

        assert [s for s, _ in at.seconds_on_stream()] == list(range(100))
        assert not any(m["type"] == "late" for _, m in at.to_overlay)


def test_a_delay_set_during_a_stall_counts_at_once(broadcast):
    at = broadcast()
    at.play(STALL[:61]).wait(80)
    assert at.hidden()

    at.server.command({"cmd": "delay", "value": 60})
    at.wait(80.2)
    assert not at.hidden() and at.feed()["on_stream"] is False
    at.play(STALL[61:]).wait(260)
    assert not at.hidden() and at.seconds_on_stream()[-1] == (200, pytest.approx(260))

    at.server.command({"cmd": "delay", "value": 0})
    at.wait(260.2)
    assert at.hidden()  # nothing came for 60 s


# Cards


def test_a_card_found_while_catching_up_goes_out_with_the_second_it_belongs_to(broadcast):
    at = broadcast(delay_s=60)
    at.play(STALL[:81])  # second 80 comes at 103.8 s
    at.swing("walker")
    at.play(STALL[81:]).wait(200)

    assert at.went_out("swing") == pytest.approx(dict(at.seconds_on_stream())[80])


def test_a_rejuvenator_found_while_catching_up_goes_out_with_its_second_too(broadcast):
    at = broadcast(delay_s=60)
    at.play(STALL[:81]).publish({"type": "rejuv", "t_s": GAME_S + 80, "buffs": [None, None]})
    at.play(STALL[81:]).wait(200)

    assert at.went_out("rejuv") == pytest.approx(dict(at.seconds_on_stream())[80])


def test_a_card_sent_by_hand_during_a_stall_goes_out_with_its_second_too(broadcast):
    at = broadcast(delay_s=60, mode="manual")
    at.play(STALL[:81])
    at.swing("walker")
    at.play(STALL[81:100])
    at.server.command({"cmd": "send", "value": "walker"})
    at.play(STALL[100:]).wait(200)

    assert at.went_out("swing") == pytest.approx(dict(at.seconds_on_stream())[80])


def test_a_card_on_screen_finishes_when_the_feed_stops(broadcast):
    at = broadcast()
    at.play(STALL[:61])
    at.wait(66).swing("walker")
    at.wait(72)

    assert at.hidden()
    assert at.server.status()["cards"]["walker"] == {"state": "on air"}


# The end of the match


def test_the_result_goes_out_with_the_last_second_when_the_delay_hides_the_stall(broadcast):
    at = broadcast(delay_s=60)
    at.play(STALL[:81]).publish({"type": "end", "winner": 0})  # 20 s after its time
    at.wait(200)

    assert at.went_out("end") == pytest.approx(dict(at.seconds_on_stream())[80])


def test_a_feed_that_is_lost_during_a_stall_ends_the_delay_after_it_was_lost(broadcast):
    at = broadcast(delay_s=60)
    at.play(STALL[:61]).wait(160).publish({"type": "end", "error": "live feed lost: gave up after 5 attempts"})
    at.wait(230)

    assert at.went_out("end") == pytest.approx(220, abs=0.11)


@pytest.mark.parametrize("delay_s", [0, 20])
def test_the_end_clears_the_late_state_of_the_overlay_once_it_has_gone_out(broadcast, delay_s):
    at = broadcast(delay_s=delay_s)
    at.play(STALL[:61]).wait(100).publish({"type": "end", "error": "live feed lost: gave up after 5 attempts"})
    if delay_s:
        assert at.wait(119).hidden()  # the end is not on stream yet
    at.wait(130)

    assert not at.hidden()
    assert [m["type"] for _, m in at.to_overlay][-2:] == [
        "end",
        "late",
    ]  # the old line is gone before it could come back


# An overlay opened during a stall


class Page:
    """An overlay page that connects, then goes away."""

    request = type("Request", (), {"path": "/overlay"})

    def __init__(self) -> None:
        self.got: list[dict] = []

    async def send(self, text: str) -> None:
        self.got.append(json.loads(text))

    async def wait_closed(self) -> None:
        return


@pytest.mark.parametrize(("moment", "late"), [(65, False), (85, True)])
def test_an_overlay_opened_during_a_stall_hears_that_it_is_late_before_any_percent(
    broadcast, monkeypatch, moment, late
):
    at, page = broadcast(), Page()
    at.play(STALL[:61]).wait(moment)
    monkeypatch.setattr(stream_server, "broadcast", lambda connections, text: page.got.append(json.loads(text)))
    asyncio.run(at.server.handler(page))

    kinds = [m["type"] for m in page.got]
    assert kinds == ["pages", "settings", *(["late"] if late else []), "tick"]


# The sync


def test_a_sync_is_refused_while_the_feed_is_late_and_works_after(broadcast, tmp_path):
    notes = tmp_path / "notes.jsonl"
    at = broadcast(notes=notes)
    at.play(STALL[:81])
    at.server.command({"cmd": "sync", "value": str(GAME_S)})

    refused = [m for _, m in at.to_panel if m["type"] == "sync"]
    assert refused == [{"type": "sync", "error": "the feed is 23 s behind, so the delay would be wrong"}]
    assert not notes.exists()

    at.play(STALL[81:])
    at.server.command({"cmd": "sync", "value": str(GAME_S + 170)})
    assert [m for _, m in at.to_panel if m["type"] == "sync"][-1] == {
        "type": "sync",
        "offset_s": -30,
        "suggested_delay_s": 31,
    }
    assert notes.exists()


def test_a_sync_on_a_second_that_a_pause_made_longer_is_refused(broadcast):
    rows = [*steady(0, 100), ("pause", 100.5, 100.5), ("go", 140, 140), *((s, s + 40, s + 40) for s in range(101, 121))]
    at = broadcast(delay_s=30).play(rows)
    at.server.command({"cmd": "sync", "value": str(GAME_S + 101)})

    error = "the feed does not have that second, type a later time"
    assert [m for _, m in at.to_panel if m["type"] == "sync"] == [{"type": "sync", "error": error}]


# Real stalls


@pytest.mark.parametrize(
    ("match", "delay_s", "times", "seconds"),
    [
        ("157312444", 0, 1, 63),
        ("157279687", 0, 3, 126),
        ("157278939", 0, 3, 110),
        ("157312444", 20, 1, 37),
        ("157279687", 20, 1, 73),
        ("157278939", 20, 1, 26),
        ("157312444", 60, 0, 0),
        ("157279687", 60, 0, 0),
        ("157278939", 60, 0, 0),
    ],
)
def test_how_long_the_stream_is_late_in_our_recordings(broadcast, match, delay_s, times, seconds):
    at, late = broadcast(delay_s=delay_s), []
    at.play(ARRIVALS[match], each=lambda now: late.append(at.hidden()))
    end = ARRIVALS[match][-1][2]
    while at.now < end + delay_s:
        at.wait(round(at.now + 0.1, 1))
        if at.now < end + delay_s - 5:  # the cut of the recording is no stall
            late.append(at.hidden())

    starts = sum(now and not before for now, before in zip(late, [False, *late]))
    assert starts == times
    assert sum(late) / 10 == pytest.approx(seconds, abs=1)


def test_the_panel_never_says_live_over_an_old_percent_in_157312444(broadcast):
    """In this match, after 63 s of nothing, the panel said "live" over a % up to 64 s old."""
    at, wrong = broadcast(), []
    rows = ARRIVALS["157312444"]

    def check(now: float) -> None:
        come = [(what, moment - clock, clock) for what, clock, moment in rows if moment <= now]
        seconds = [clock for what, _, clock in come if isinstance(what, int)]
        if at.feed()["state"] == "live" and now - seconds[-1] - min(offset for _, offset, _ in come) > 10.2:
            wrong.append(now)

    at.play(rows, each=check)
    assert wrong == []
