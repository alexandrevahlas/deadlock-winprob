"""Delay buffer, manual mode and replay determinism."""

import json
import time
from http.client import IncompleteRead

import pytest
from live_fixtures import boss_killed, building, buildings, controller, hero_killed, pawn, rejuv, stream, team_msg
from swing_fixtures import fitted_model

from deadlock_winprob.delivery import DelayBuffer, Gate, StreamSettings, encode, load_stream_settings, pipeline
from deadlock_winprob.swings import SwingConfig

MODEL = fitted_model()
LOOSE = SwingConfig(
    threshold_pts=0.5, hold_s=2, quiet_s=10, cooldown_s=30, max_fight_s=120, mid_boss_settle_s=20, lanes_end_cap_s=0
)

KILL = [
    pawn(130.0, 107, 3, health=0),
    hero_killed(130.0, victim=107, attacker=101, victim_team=3),
    controller(130.0, 1, 2, kills=1, net_worth=4000),
]


def test_a_card_stays_on_screen_for_eight_seconds():
    assert load_stream_settings().card_s == StreamSettings().card_s == 8


# Delay buffer


def test_every_message_comes_out_exactly_the_delay_later_in_order():
    buffer = DelayBuffer(delay_s=10)
    for i, now in enumerate([0.0, 0.5, 0.5, 3.0]):
        buffer.push({"n": i}, now)

    assert buffer.release(9.99) == []
    assert buffer.release(10.0) == [{"n": 0}]
    assert buffer.release(10.5) == [{"n": 1}, {"n": 2}]
    assert buffer.release(12.9) == []
    assert buffer.release(13.0) == [{"n": 3}]


def test_a_zero_delay_releases_at_once():
    buffer = DelayBuffer(delay_s=0)
    buffer.push({"n": 0}, 5.0)

    assert buffer.release(5.0) == [{"n": 0}]


def test_changing_the_delay_keeps_waiting_messages_in_order_and_sends_none_twice():
    buffer = DelayBuffer(delay_s=10)
    buffer.push({"n": 0}, 0.0)
    buffer.set_delay(2)
    buffer.push({"n": 1}, 1.0)

    released = buffer.release(3.0) + buffer.release(10.0) + buffer.release(20.0)

    assert released == [{"n": 0}, {"n": 1}]


# Manual mode


def swing_message(n: int) -> dict:
    return {"type": "swing", "id": f"swing-{n}", "card": {"lines": ["a", "b"]}}


def test_in_manual_mode_a_card_waits_until_send():
    gate = Gate(mode="manual")

    assert gate.offer(swing_message(1)) == []
    assert gate.offer({"type": "tick", "t_s": 300, "p_team0": 0.5}) == [{"type": "tick", "t_s": 300, "p_team0": 0.5}]
    assert gate.pending() == ["swing-1"]
    assert gate.send("swing-1") == [swing_message(1)]
    assert gate.pending() == []


def test_in_manual_mode_a_dropped_card_is_never_sent():
    gate = Gate(mode="manual")
    gate.offer(swing_message(1))

    gate.drop("swing-1")

    assert gate.send("swing-1") == []


def test_switching_to_manual_holds_the_next_card_and_auto_sends_it_at_once():
    gate = Gate(mode="auto")
    assert gate.offer(swing_message(1)) == [swing_message(1)]

    gate.set_mode("manual")

    assert gate.offer(swing_message(2)) == []
    assert gate.send("swing-3") == []


# Replay determinism


def fight_stream() -> list:
    return stream(
        {
            130.0: [
                pawn(130.0, 107, 3, health=0),
                hero_killed(130.0, victim=107, attacker=101, victim_team=3),
                controller(130.0, 1, 2, kills=1, net_worth=4000),
            ],
            131.0: [
                pawn(131.0, 108, 3, health=0),
                hero_killed(131.0, victim=108, attacker=102, victim_team=3),
                controller(131.0, 2, 2, kills=1, net_worth=4000),
            ],
            150.0: [boss_killed(150.0, 4, None, killer=101)],
            157.0: [rejuv(157.0, player=101, user_team=2, killing_team=2)],
        },
        until=260.0,
    )


def test_the_fight_a_game_ends_in_reaches_the_panel_before_the_end_message():
    patron = next(b for b in buildings(3) if b[0] == "boss_tier3")
    changes = {
        90.0: [building("boss_tier3", 90.0, patron[1], 3, None, 1)],
        130.0: KILL,
        138.25: [building("boss_tier3", 138.25, patron[1], 3, None, 0)],  # the Core: Team0 wins
    }

    messages = [m for m in pipeline(stream(changes, until=150.0), MODEL, LOOSE) if m["type"] in ("swing", "end")]

    assert [(m["type"], m.get("trigger"), m.get("on_air"), m.get("held")) for m in messages] == [
        ("swing", "Patron", True, None),
        ("swing", None, False, "game over"),
        ("end", None, None, None),
    ]


def test_a_fight_cut_by_a_gap_makes_no_card():
    events = stream({130.0: KILL}, until=200.0)
    cut = [e for e in events if e.name == "end" or not 135.0 < json.loads(e.data).get("game_time", 0) < 145.0]

    assert [m["type"] for m in pipeline(events, MODEL, LOOSE) if m["type"] in ("swing", "gap")] == ["swing"]
    assert [m["type"] for m in pipeline(cut, MODEL, LOOSE) if m["type"] in ("swing", "gap")] == ["gap"]


def test_replaying_a_recording_twice_gives_byte_identical_messages():
    first = [encode(m) for m in pipeline(fight_stream(), MODEL, LOOSE)]
    second = [encode(m) for m in pipeline(fight_stream(), MODEL, LOOSE)]

    assert first == second
    assert {m["type"] for m in pipeline(fight_stream(), MODEL, LOOSE)} >= {"tick", "swing", "rejuv"}


def test_the_server_puts_a_manual_card_in_the_overlay_queue_only_after_send():
    from deadlock_winprob.delivery import StreamSettings
    from deadlock_winprob.stream_server import StreamServer

    server = StreamServer(StreamSettings(mode="manual"))
    server.publish(swing_message(1) | {"on_air": True})

    assert [m for _, m in server.delay.waiting] == []
    server.command({"cmd": "send", "value": "swing-1"})
    assert [m["id"] for _, m in server.delay.waiting] == ["swing-1"]
    assert server.status()["cards"]["swing-1"]["state"] == "queued"


def test_lowering_a_mistyped_delay_releases_the_waiting_messages_at_the_new_delay():
    buffer = DelayBuffer(delay_s=300)
    buffer.push({"n": 0}, 0.0)
    buffer.set_delay(30)

    assert buffer.release(29.9) == []
    assert buffer.release(30.0) == [{"n": 0}]


@pytest.fixture
def manual(monkeypatch):
    """A server in manual mode with a 60 s delay, and at(s) to set its clock."""
    from deadlock_winprob.stream_server import StreamServer

    now = [0.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])

    def at(seconds: float) -> StreamServer:
        now[0] = seconds
        return server

    server = StreamServer(StreamSettings(mode="manual", delay_s=60))
    return at


def swing_on_air(n: int) -> dict:
    return swing_message(n) | {"on_air": True}


def aired(server, now: float) -> list:
    return [m.get("id", m["type"]) for m in server.delay.release(now)]


def test_a_card_approved_early_airs_the_delay_after_its_swing(manual):
    manual(0).publish(swing_on_air(1))
    manual(10).command({"cmd": "send", "value": "swing-1"})

    assert aired(manual(59.9), 59.9) == []
    assert aired(manual(60), 60) == ["swing-1"]


def test_a_card_approved_after_the_delay_airs_at_once(manual):
    manual(0).publish(swing_on_air(1))
    for t in range(1, 70):
        manual(t).publish({"type": "tick", "t_s": t})
        manual(t).delay.release(t)
    manual(70).command({"cmd": "send", "value": "swing-1"})

    assert aired(manual(70), 70)[0] == "swing-1"
    assert aired(manual(200), 200) == ["tick"] * 59


def test_without_a_delay_an_approved_card_airs_at_once(manual):
    manual(0).command({"cmd": "delay", "value": 0})
    manual(0).publish(swing_on_air(1))
    manual(10).command({"cmd": "send", "value": "swing-1"})

    assert aired(manual(10), 10) == ["swing-1"]


@pytest.mark.parametrize("changed_at", [5, 15])
def test_a_delay_changed_while_a_card_waits_counts_from_its_swing(manual, changed_at):
    manual(0).publish(swing_on_air(1))
    for t, command in sorted(
        [(changed_at, {"cmd": "delay", "value": 20}), (10, {"cmd": "send", "value": "swing-1"})], key=lambda c: c[0]
    ):
        manual(t).command(command)

    assert aired(manual(19.9), 19.9) == []
    assert aired(manual(20), 20) == ["swing-1"]


def test_cards_approved_out_of_order_air_in_the_order_of_the_match(manual):
    for t, message in enumerate(
        [{"type": "tick"}, swing_on_air(1), {"type": "tick"}, swing_on_air(2), {"type": "tick"}, {"type": "end"}]
    ):
        manual(t).publish(message)
    manual(10).command({"cmd": "send", "value": "swing-2"})
    manual(11).command({"cmd": "send", "value": "swing-1"})

    assert aired(manual(100), 100) == ["tick", "swing-1", "tick", "swing-2", "tick", "end"]


def test_a_dropped_card_never_airs_and_sending_it_later_does_nothing(manual):
    manual(0).publish(swing_on_air(1))
    manual(5).command({"cmd": "drop", "value": "swing-1"})
    manual(6).command({"cmd": "send", "value": "swing-1"})

    assert aired(manual(100), 100) == []


class NowLoop:
    """Runs a callback at once, in place of an event loop."""

    def call_soon_threadsafe(self, callback, *args):
        callback(*args)


def test_the_server_ignores_bad_panel_commands():
    from deadlock_winprob.delivery import StreamSettings
    from deadlock_winprob.stream_server import StreamServer

    server = StreamServer(StreamSettings(delay_s=10))
    for bad in ("text", ["delay", 0], {"cmd": "delay", "value": float("inf")}, {"cmd": "delay", "value": -5}):
        server.command(bad)

    assert server.settings.delay_s == 10 and server.delay.delay_s == 10


def test_a_lost_feed_reaches_the_panel_as_an_end_with_the_error():
    from deadlock_winprob.delivery import StreamSettings
    from deadlock_winprob.live_events import GaveUp
    from deadlock_winprob.stream_server import StreamServer, feed

    def lost():
        yield from fight_stream()[:50]
        raise GaveUp("gave up after 5 attempts")

    server = StreamServer(StreamSettings())
    feed(server, NowLoop(), lost(), MODEL, LOOSE)

    assert server.history[-1] == {"type": "end", "error": "live feed lost: gave up after 5 attempts"}


@pytest.mark.parametrize("failure", [IncompleteRead(b""), KeyError("net_worth"), RuntimeError("a bug")], ids=repr)
def test_any_failure_of_the_feed_ends_the_panel_and_the_overlay(capsys, failure):
    from deadlock_winprob.stream_server import StreamServer, feed

    def broken():
        yield from fight_stream()[:50]
        raise failure

    server = StreamServer(StreamSettings(delay_s=30))
    feed(server, NowLoop(), broken(), MODEL, LOOSE)

    assert server.history[-1]["type"] == "end"
    assert server.history[-1]["error"].startswith("live feed lost: ")
    assert server.delay.release(float("inf"))[-1] == server.history[-1]
    assert "Traceback" in capsys.readouterr().err


@pytest.mark.parametrize("started", [False, True])
def test_a_match_that_is_given_up_is_one_line_in_the_terminal(capsys, started):
    from deadlock_winprob.live_events import NEVER_SENT, NO_VALVE, NotBack
    from deadlock_winprob.stream_server import StreamServer, feed

    given_up = NotBack(NO_VALVE if started else NEVER_SENT, started)

    def lost():
        yield from fight_stream()[: 50 if started else 0]
        raise given_up

    server = StreamServer(StreamSettings())
    feed(server, NowLoop(), lost(), MODEL, LOOSE)

    assert server.history[-1] == {"type": "end", "error": str(given_up)}
    assert capsys.readouterr().err == f"warning: {given_up}\n"


def test_a_server_that_is_stopping_ends_the_feed_quietly(capsys):
    from deadlock_winprob.stream_server import StreamServer, feed

    class ClosedLoop:
        def call_soon_threadsafe(self, callback, *args):
            raise RuntimeError("Event loop is closed")

    feed(StreamServer(StreamSettings()), ClosedLoop(), fight_stream(), MODEL, LOOSE)

    assert capsys.readouterr().err == ""


def test_the_timeline_gets_every_kill_and_objective_with_its_change():
    events = [m for m in pipeline(fight_stream(), MODEL, LOOSE) if m["type"] == "event"]

    assert [(m["t_s"], m["items"]) for m in events] == [
        (130, [{"team": 0, "what": "kill", "count": 1}]),
        (131, [{"team": 0, "what": "kill", "count": 1}]),
        (150, [{"team": 0, "what": "Mid Boss kill", "count": 1}, {"team": 0, "what": "Mid Boss claim", "count": 1}]),
    ]
    assert events[0]["p_after"] > events[0]["p_before"]


def test_the_panel_gets_one_urn_message_for_each_change_of_the_soul_urn():
    events = stream(
        {
            100.0: [team_msg(100.0, 1, 3, player=12)],
            130.0: [team_msg(130.0, 1, 2, player=1)],
            155.0: [team_msg(155.0, 2, 2, player=1, souls=994)],
        },
        until=200.0,
    )

    urns = [
        (m["t_s"], m["team"], m["returned_s"], m["souls"]) for m in pipeline(events, MODEL, LOOSE) if m["type"] == "urn"
    ]

    assert urns == [(100, 1, None, 0), (130, 0, None, 0), (155, 0, 155, 994)]
