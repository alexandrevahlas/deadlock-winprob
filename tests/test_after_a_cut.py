"""What the pipeline says after a cut that skipped seconds: a snapshot does not say
since when a hero is dead, so each second carries "unsure" until every hero dead in it is alive again."""

import json

import pytest
from live_fixtures import (
    BASE_POSITION,
    boss_killed,
    building,
    buildings,
    end,
    entity,
    hero_killed,
    pawn,
    rejuv,
    rules,
    snapshot,
    stream,
    tick_end,
    tick_of,
    ticks,
)  # fmt: skip
from test_delivery import LOOSE, MODEL
from test_late_feed import Broadcast

from deadlock_winprob.delivery import pipeline
from deadlock_winprob.feed_clock import UNSURE, noted
from deadlock_winprob.live_events import TROUBLE, RawEvent
from deadlock_winprob.stream_server import only_the_match

HERO, OTHER, ENEMY = 101, 102, 107
CUT, BACK = 130.0, 190.0
WALKER = next(index for kind, index, _ in buildings(3) if kind == "boss_tier2")
PATRON = next(index for kind, index, _ in buildings(2) if kind == "boss_tier3")
FIELD = [0.0, 2000.0, 300.0]


def rejoined(at=BACK, missing=(), health=None, position=None):
    """The snapshot of a new connection. health: pawn -> its health then, 800 for the others; position: where they stand."""
    creates = {
        ("player_pawn_entity_create", index): pawn(at, index, 2, h, "create", position)
        for index, h in (health or {}).items()
    }
    creates["boss_tier3_entity_create", PATRON] = entity(
        "boss_tier3", "create", at, PATRON, team=2, lane=0, health=5000, max_health=5000, position=BASE_POSITION[2]
    )
    hello, *state = [creates.get((e.name, json.loads(e.data).get("entity_index")), e) for e in snapshot(at, missing)]
    # As in every recording: a tick 0, then one whose clock is wrong, since the game rules are not known yet.
    return [hello, tick_end(0.0, tick=0), tick_end(at + 100, tick=tick_of(at) - 1), *state]


def played(start, stop, changes):
    """The ticks from start to stop, with changes[t] in the tick at t."""
    return [e for tick in ticks(start, stop) for e in [*changes.get(json.loads(tick.data)["game_time"], []), tick]]


def after_cut(changes=None, until=260.0, before=None, **snap):
    first = snapshot(0.0) + played(0.25, CUT, before or {})
    return list(
        pipeline(
            first + rejoined(**snap) + played(snap.get("at", BACK) + 0.25, until, changes or {}) + [end()], MODEL, LOOSE
        )
    )


def unsure(messages):
    return [m["t_s"] for m in messages if m["type"] == "tick" and m.get("unsure")]


def test_the_seconds_are_unsure_until_the_dead_hero_is_back():
    messages = after_cut({200.0: [pawn(200.0, HERO, 2, health=800)]}, health={HERO: 0})

    assert unsure(messages) == list(range(190, 200))


@pytest.mark.parametrize(("health", "position", "seconds"), [
    (1, FIELD, list(range(190, 200))),
    (250, BASE_POSITION[2], list(range(190, 200))),
    (250, FIELD, []),
], ids=["1 health", "some health at the base", "hurt in the field"])  # fmt: skip
def test_a_dead_hero_can_show_some_health_in_the_snapshot(health, position, seconds):
    """7 in 100 do in the recordings: 1, or up to a third of it at the base. A hero hurt in the field is alive."""
    changes = {195.0: [pawn(195.0, HERO, 2, health=300, position=position)], 200.0: [pawn(200.0, HERO, 2, health=800)]}

    assert unsure(after_cut(changes, health={HERO: health}, position=position)) == seconds


def test_every_dead_hero_must_be_back():
    back = {200.0: [pawn(200.0, HERO, 2, health=800)], 215.0: [pawn(215.0, OTHER, 2, health=800)]}

    assert unsure(after_cut(back, health={HERO: 0, OTHER: 0})) == list(range(190, 215))


def test_a_hero_who_was_dead_before_the_cut_may_have_died_again_in_it():
    before = {129.0: [pawn(129.0, HERO, 2, health=0), hero_killed(129.0, HERO, ENEMY, 2)]}

    assert unsure(after_cut({200.0: [pawn(200.0, HERO, 2, health=800)]}, before=before, health={HERO: 0})) == list(
        range(190, 200)
    )


def test_a_death_seen_after_the_cut_is_known_and_makes_nothing_unsure():
    changes = {
        195.0: [pawn(195.0, OTHER, 2, health=0), hero_killed(195.0, OTHER, ENEMY, 2)],
        200.0: [pawn(200.0, HERO, 2, health=800)],
        230.0: [pawn(230.0, OTHER, 2, health=800)],
    }

    assert unsure(after_cut(changes, health={HERO: 0})) == list(range(190, 200))


def test_with_nobody_dead_the_first_second_after_the_cut_is_sure():
    assert unsure(after_cut()) == []


@pytest.mark.parametrize("back", [130.0, 130.5, 128.0], ids=["the same second", "the next tick", "a piece sent again"])
def test_a_new_connection_that_skipped_no_second_makes_nothing_unsure(back):
    assert unsure(after_cut(at=back, health={HERO: 0}, until=150.0)) == []


def test_a_hero_who_never_comes_back_makes_120_s_unsure_and_no_more():
    """A player who left, say. The longest death in the recordings is 95 s."""
    assert unsure(after_cut(health={HERO: 0}, until=330.0)) == list(range(190, 310))


def test_a_second_cut_has_its_own_120_s():
    second = rejoined(at=300.0, health={HERO: 0}) + ticks(300.25, 440.0)
    events = (
        snapshot(0.0) + ticks(0.25, CUT) + rejoined(health={HERO: 0}) + ticks(BACK + 0.25, 250.0) + second + [end()]
    )

    assert unsure(pipeline(events, MODEL, LOOSE)) == [*range(190, 251), *range(300, 420)]


@pytest.mark.parametrize(("opened", "seconds"), [
    (540.0, []), (599.0, []), (600.0, list(range(600, 630))), (700.0, list(range(700, 730))),
], ids=["9:00", "9:59", "10:00", "11:40"])  # fmt: skip
def test_a_match_opened_with_a_dead_hero_is_unsure_until_they_are_back_from_10_00_on(opened, seconds):
    """Before it, not knowing since when a hero is dead changes no % by a point."""
    changes = {opened + 30: [pawn(opened + 30, HERO, 2, health=800)]}
    events = rejoined(at=opened, health={HERO: 0}) + played(opened + 0.25, opened + 40, changes) + [end()]

    assert unsure(pipeline(events, MODEL, LOOSE)) == seconds


def test_a_match_opened_after_10_00_with_nobody_dead_is_sure_at_once():
    changes = {720.0: [pawn(720.0, HERO, 2, health=0), hero_killed(720.0, HERO, ENEMY, 2)]}
    events = rejoined(at=700.0) + played(700.25, 740.0, changes) + [end()]

    assert unsure(pipeline(events, MODEL, LOOSE)) == []


def test_a_match_without_a_cut_has_no_new_field():
    changes = {130.0: [pawn(130.0, HERO, 2, health=0), hero_killed(130.0, HERO, ENEMY, 2)]}
    messages = list(pipeline(stream(changes, until=200.0), MODEL, LOOSE))

    assert {key for m in messages if m["type"] == "tick" for key in m} == {"type", "t_s", "p_team0", "odds"}


def test_what_happened_in_the_cut_makes_no_card_and_no_event():
    messages = after_cut(missing=(WALKER,))

    assert [m for m in messages if m["type"] == "gap"] == [{"type": "gap", "from_s": 130, "to_s": 190}]
    assert [m for m in messages if m["type"] in ("swing", "event")] == []


def test_no_card_and_no_event_is_measured_from_an_unsure_percentage():
    fall = {
        195.0: [building("boss_tier2", 195.0, WALKER, 3, 1, 0, delta="delete")],
        200.0: [pawn(200.0, HERO, 2, health=800)],
    }

    assert [m["trigger"] for m in after_cut(fall) if m["type"] == "swing"] != []
    assert [m for m in after_cut(fall, health={HERO: 0}) if m["type"] in ("swing", "event")] == []


def test_a_card_can_come_again_once_it_is_sure():
    changes = {
        200.0: [pawn(200.0, HERO, 2, health=800)],
        210.0: [building("boss_tier2", 210.0, WALKER, 3, 1, 0, delta="delete")],
    }

    assert [m["start_s"] for m in after_cut(changes, health={HERO: 0}) if m["type"] == "swing"] != []


MID_BOSS = {100.0: [boss_killed(100.0, 4, None, HERO)], 105.0: [rejuv(105.0, HERO, 2, 2)]}


def countdowns(messages):
    return [(m["t_s"], m["buffs"]) for m in messages if m["type"] == "rejuv"]


def test_a_rejuvenator_from_before_the_cut_is_no_longer_counted_down():
    """17 of the 24 in the recordings ended before their 3 minutes, and only a message says it."""
    *before, (at, buffs) = countdowns(after_cut(before=MID_BOSS))

    assert before[-1][1][0]["window_end_s"] == 285
    assert (at, buffs) == (190, [None, None])


def test_a_rejuvenator_from_before_the_cut_is_over_after_its_three_minutes():
    """The page then says "buff over", as without a cut, and not "time left not known" for the rest of the match."""
    *_, unknown, (at, buffs) = countdowns(after_cut(until=300.0, before=MID_BOSS))

    assert unknown == (190, [None, None])
    assert (at, buffs[0]["window_end_s"], buffs[1]) == (285, 285, None)


def test_a_rejuvenator_that_was_over_before_the_connection_came_back_is_over_at_once():
    assert countdowns(after_cut(at=290.0, until=300.0, before=MID_BOSS))[-1][1] == [
        {"revives_left": 1, "window_end_s": 285},
        None,
    ]


def test_ticks_missed_on_the_same_connection_end_the_countdown_too():
    first = snapshot(0.0) + played(0.25, CUT, MID_BOSS)
    messages = list(pipeline(first + ticks(BACK, 200.0) + [end()], MODEL, LOOSE))

    assert countdowns(messages)[-1] == (190, [None, None])


def test_a_rejuvenator_picked_up_after_the_cut_is_counted_down():
    changes = {195.0: [boss_killed(195.0, 4, None, ENEMY)], 200.0: [rejuv(200.0, ENEMY, 3, 3)]}

    at, buffs = countdowns(after_cut(changes, before=MID_BOSS))[-1]
    assert (at, buffs) == (200, [None, {"revives_left": 1, "window_end_s": 380}])


def test_a_second_pickup_after_the_cut_does_not_start_the_countdown_again():
    assert countdowns(after_cut({200.0: [rejuv(200.0, OTHER, 2, 2)]}, before=MID_BOSS))[-1][1] == [None, None]


@pytest.mark.parametrize("back", [130.0, 130.5], ids=["the same second", "the next tick"])
def test_a_new_connection_that_skipped_no_second_keeps_the_countdown(back):
    assert countdowns(after_cut(at=back, until=150.0, before=MID_BOSS))[-1][1][0]["window_end_s"] == 285


def in_a_pause(began=120.0, connected=130.0, **snap):
    """The snapshot of a connection made `connected - began` seconds into a pause of the game."""
    out = []
    for event in rejoined(at=began, **snap):
        data = json.loads(event.data)
        if event.name.startswith("game_rules_proxy"):
            data.update(
                game_paused=True, pause_start_tick=tick_of(began), total_paused_ticks=0, game_start_time=tick_of(0) / 64
            )
        elif event.name == "tick_end" and data["tick"]:
            data["tick"] += round((connected - began) * 64)
        out.append(RawEvent(event.name, json.dumps(data), 0.0))
    return out


def paused_ticks(first, last, began=120.0):
    return [(float(now), tick_end(began + now - first, tick=tick_of(now))) for now in range(first, last)]


def on_stream(monkeypatch, script, delay_s, until):
    """Plays (moment, event) and gives, for each tenth of a second, the feed's state and the second of the game
    that the stream shows, None while the overlay hides its line."""
    at, seen = Broadcast(monkeypatch, delay_s=delay_s), {}

    def wait(moment):
        while round(at.now, 1) < moment:
            at.wait(round(at.now + 0.1, 1))
            seen[at.now] = at.feed(), None if at.hidden() else at.server.on_stream.get("tick", {}).get("t_s")

    def events():
        for moment, event in script:
            wait(moment)
            yield event

    server = at.server
    for message in pipeline(
        noted(only_the_match(events(), server.publish, server.trouble), server.heard), MODEL, LOOSE
    ):
        if message["type"] != "end":
            server.publish(message)
    wait(until)
    return seen


BEFORE = [(0.0, e) for e in snapshot(0.0)] + [(json.loads(e.data)["game_time"], e) for e in ticks(0.25, 60.0)]
LOST, FOUND = RawEvent(TROUBLE, "No connection to Valve", 0.0), RawEvent(TROUBLE, "", 0.0)


@pytest.mark.parametrize("delay_s", [0, 20])
@pytest.mark.parametrize("dead", [False, True])
def test_a_feed_that_comes_back_in_a_pause_never_shows_the_percentage_from_before_the_cut(monkeypatch, delay_s, dead):
    """Cut at 60 s; the game goes on until 120 s, where it is paused; back at 130 s."""
    back = [(130.0, e) for e in in_a_pause(health={HERO: 0} if dead else None)]
    seen = on_stream(monkeypatch, [*BEFORE, (61.0, LOST), (130.0, FOUND), *back, *paused_ticks(131, 230)], delay_s, 230)

    shown = {second for now, (_, second) in seen.items() if now > 75 + delay_s}
    assert shown == ({None} if dead else {None, 120})
    waits = {"state": "late", "silent_s": 0, "behind_s": 0, "on_stream": True, "why": UNSURE}
    assert seen[200][0] == (waits if dead else {"state": "paused", "silent_s": 0})


@pytest.mark.parametrize("delay_s", [0, 20])
def test_a_feed_lost_in_a_pause_stays_late_when_an_old_snapshot_comes_again(monkeypatch, delay_s):
    pause = [(60.5, e) for e in (rules(60.5, paused=True), tick_end(60.5))] + [
        (60.5 + i, tick_end(60.5 + i)) for i in range(1, 10)
    ]
    again = [(float(now), e) for now in range(105, 400, 30) for e in in_a_pause(60.5, 69.0)]
    seen = on_stream(monkeypatch, [*BEFORE, *pause, (75.0, LOST), *again], delay_s, 400)

    assert {(feed["state"], second) for now, (feed, second) in seen.items() if now > 80 + delay_s} == {("late", None)}


def test_the_end_without_a_winner_after_a_cut_is_no_error():
    assert after_cut()[-1] == {"type": "end"}
