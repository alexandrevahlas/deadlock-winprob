"""A card leaves sooner on a delayed stream when nothing more happens: the program has already seen the seconds
the viewers have not. The card, its % and whether it airs stay the same."""

from dataclasses import replace

import pytest
from live_fixtures import building, buildings, controller, hero_killed, pawn, stream
from swing_fixtures import rows
from test_delivery import KILL, LOOSE, MODEL
from test_late_feed import GAME_S, broadcast, steady
from test_quick_cards import CONFIG
from test_what_airs import buff, cause, rift, steps

from deadlock_winprob.big_moments import CardDetector
from deadlock_winprob.card_timing import CardTiming
from deadlock_winprob.delivery import pipeline

assert broadcast  # the fixture, used by name
WALKER = {220: {"walkers_0": 1}}


def times(match: list[dict], config=CONFIG) -> list[tuple]:
    """(second it is decided in, first second it may show, what it names) of each card on air."""
    detector, timing, out = CardDetector(config, cause), CardTiming(config), []
    for row in match:
        timing.add(row)
        out += [(s.end_s, timing.ready_s(s, cause(s)), cause(s)) for s in detector.feed(row) if s.on_air]
    return out


# A Walker, a Shrine or a rift: decided 10 s after it falls


@pytest.mark.parametrize("feature", ["walkers", "shrines"])
@pytest.mark.parametrize(
    ("kills", "ready_s"),
    [((), 223), ((205, 215), 223), ((221,), 224), ((222, 225), 228), ((228,), 230), ((230,), 230), ((235,), 223)],
)
def test_a_building_shows_3_seconds_after_the_last_thing_that_happened(feature, kills, ready_s):
    match = rows(steps((0, 0.40), (220, 0.60)), events=kills, changes={220: {f"{feature}_0": 1}})

    assert times(match)[0][:2] == (230, ready_s)


def test_a_rift_shows_3_seconds_after_it_is_secured():
    match = rows(steps((0, 0.55), (222, 0.70)), rifts=rift(220, 0))

    assert times(match) == [(230, 223, "Rift")]


def test_a_rift_secured_after_a_walker_is_not_told_before_it_was_seen():
    match = rows(steps((0, 0.40), (220, 0.60)), changes=WALKER, rifts=rift(226, 0))

    assert times(match)[0][:2] == (230, 229)


# The end of a fight: decided 20 s after its last event


@pytest.mark.parametrize(
    ("p", "changes", "name"),
    [
        (steps((0, 0.40), (205, 0.60)), {}, "Takes the lead"),
        (steps((0, 0.55), (205, 0.70)), {}, "Wins the fight"),
        (steps((0, 0.20), (205, 0.42)), {}, "Comeback"),
        (steps((0, 0.55), (205, 0.65)), {205: {"barrack_bosses_0": 1}}, "Base Guardians"),
    ],
)
def test_a_fight_shows_5_seconds_after_its_last_event(p, changes, name):
    match = rows(p, events=(200, 205, 210), changes=changes)

    assert times(match) == [(230, 215, name)]


def test_a_fight_does_not_show_before_a_rift_its_card_can_tell():
    match = rows(steps((0, 0.40), (205, 0.60)), events=(200, 210), rifts=rift(217, 1))

    assert times(match) == [(230, 220, "Takes the lead")]


def test_a_fight_cut_after_two_minutes_shows_when_it_is_decided():
    match = rows(steps((0, 0.40), (205, 0.60)), events=tuple(range(200, 330, 10)))

    assert times(match)[0][:2] == (319, 319)


# What the card tells was seen: its % too, and what makes its souls and kills jump


@pytest.mark.parametrize(
    ("later", "ready_s"),
    [
        (((217, 0.61),), 215),  # a point: the game goes on
        (((217, 0.62),), 217),
        (((213, 0.70), (224, 0.60)), 224),  # it was higher
        (((212, 0.64), (218, 0.61), (222, 0.62)), 218),
        (tuple((s, 0.60 + (s - 210) / 200) for s in range(211, 231)), 228),
    ],
)
def test_a_card_waits_until_the_game_is_a_point_from_its_percentage(later, ready_s):
    match = rows(steps((0, 0.40), (205, 0.60), *later), events=(200, 205, 210))

    assert times(match) == [(230, ready_s, "Takes the lead")]


@pytest.mark.parametrize("p", [steps((0, 0.38), (205, 0.50), (221, 0.51)), steps((0, 0.62), (205, 0.50), (221, 0.49))])
def test_a_card_about_a_new_leader_waits_until_the_team_leads(p):
    match = rows(p, events=(200, 205, 210))

    assert times(match) == [(230, 221, "Takes the lead")]


def test_a_card_that_puts_nobody_ahead_does_not_wait_for_an_even_game():
    match = rows(steps((0, 0.38), (205, 0.49), (221, 0.50)), events=(200, 205, 210), changes={205: {"walkers_0": 1}})
    timing = CardTiming(CONFIG)
    for row in match[:131]:
        timing.add(row)

    assert timing.percent_seen_s(230) == 205


def test_a_returned_urn_or_a_kill_the_features_cannot_show_is_seen_first():
    urn = {"picked_s": 190, "team": 0, "souls": 6000}
    p = steps((0, 0.40), (205, 0.60))
    returned = rows(p, events=(200, 210), urns=lambda t: [{**urn, "returned_s": 222 if t >= 222 else None}])
    trade = rows(p, events=(200, 210), totals=lambda t: {"souls": [0, 0], "kills": [3, 2] if t >= 219 else [2, 1]})

    assert times(returned) == [(230, 225, "Takes the lead")]
    assert times(trade) == [(230, 222, "Takes the lead")]


# Every other card


def test_a_patron_a_mid_boss_and_a_recap_show_when_they_are_decided():
    patron = rows(steps((0, 0.55), (220, 0.70)), changes={220: {"patrons_0": 1}})
    recap = rows(steps((0, 0.50), (230, 0.62)), mid_bosses=buff(200, 260))
    boss = rows(
        steps((0, 0.50), (200, 0.60)),
        changes={200: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}},
        mid_bosses=buff(205, 380),
    )

    assert times(patron)[0] == (220, 220, "Patron")
    assert times(recap) == [(260, 260, "Rejuv push")]
    assert [(at, ready_s) for at, ready_s, name in times(boss) if name == "Mid Boss"] == [(205, 205)]


def test_a_mid_boss_and_a_recap_that_come_with_the_end_of_a_fight_show_when_they_are_decided():
    """What they tell can still change after the last event: who picked up the Rejuvenators, what the buff gave."""
    p = steps((0, 0.50), (200, 0.65))
    fell = {200: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}}
    one_picked_up = {"killed_s": 200, "killed_by": 0, "claimed_by": 0, "revives_used": 0, "window_end_s": 380}
    boss = rows(p, changes=fell, mid_bosses=lambda t: [{**one_picked_up, "pickups": [1, 0]}] if t >= 200 else [])
    recap = rows(steps((0, 0.50), (230, 0.62)), events=(250,), mid_bosses=buff(200, 260))

    assert times(boss)[0] == (220, 220, "Mid Boss")
    assert times(recap) == [(270, 270, "Rejuv push")]


def test_the_end_of_lanes_shows_in_its_second():
    match = rows(steps((0, 0.60)), start=100, stop=300)

    assert times(match, replace(CONFIG, lanes_end_cap_s=250)) == [(250, 250, "End of lanes")]


def test_what_happened_before_missed_seconds_does_not_count():
    before = rows(steps((0, 0.40)), events=(200,), stop=205)
    after = rows(steps((0, 0.40), (240, 0.60)), start=230, stop=300, events=(240,))
    timing = CardTiming(CONFIG)
    for row in [*before, {"gap_from_s": 205, "gap_to_s": 230}, *after[:3]]:
        timing.add(row)

    assert timing.last_event_s == 200  # the kill difference changed in the hole: no event is made up


# The message


def walker_falls(at_s: float) -> list:
    kind, index, lane = next(b for b in buildings(3) if b[0] == "boss_tier2")
    return [building(kind, at_s, index, 3, lane, 0)]


def test_a_message_says_when_its_card_may_show_only_if_that_is_sooner():
    walker = next(
        m for m in pipeline(stream({130.0: walker_falls(130.0)}, until=200.0), MODEL, LOOSE) if m["type"] == "swing"
    )
    later = [
        pawn(138.0, 107, 3, health=0),
        hero_killed(138.0, 107, 101, 3),
        controller(138.0, 1, 2, kills=1, net_worth=4000),
    ]
    busy = stream({130.0: walker_falls(130.0), 138.0: later}, until=200.0)
    held = next(m for m in pipeline(stream({130.0: KILL}, until=200.0), MODEL, LOOSE) if m["type"] == "swing")

    assert (walker["t_s"], walker["ready_s"]) == (140, 133)
    assert "ready_s" not in next(m for m in pipeline(busy, MODEL, LOOSE) if m["type"] == "swing")
    assert not held["on_air"] and "ready_s" not in held


# The overlay


def card(name: str, decided_s: int, ready_s: int | None = None, **more) -> dict:
    ready = {} if ready_s is None else {"ready_s": GAME_S + ready_s}
    return {
        "type": "swing",
        "id": name,
        "t_s": GAME_S + decided_s,
        "on_air": True,
        "held": None,
        "card": {"lines": ["", ""]},
        **ready,
        **more,
    }


def on_stream(at) -> dict[str, float]:
    return {m["id"]: moment for moment, m in at.to_overlay if m["type"] == "swing"}


def play(at, *cards: dict, until: int = 200, feed=None, match_at: float | None = 50, speed: float = 1):
    """A second of the game each second, and each card in the second it is decided in. At match_at the caster
    presses Match, when the stream shows the second that the delay of the test is right for."""
    for what, tick_s, moment in feed or steady(0, until):
        at.play([(what, tick_s, moment / speed)])
        if what == match_at:
            shown = round(what + 1 - at.server.settings.delay_s)
            assert at.server.match_clock("{}:{:02}".format(*divmod(GAME_S + shown, 60)))["error"] == ""
        for message in cards:
            if what == message["t_s"] - GAME_S:
                at.publish(message)
    return at


@pytest.mark.parametrize(
    ("delay_s", "leaves_at"),
    [(30, 83), (7, 60), (5, 60), (0, 60)],  # the stream is over second 53 at 83 with 30 s of delay
)
def test_a_card_leaves_when_the_stream_shows_the_second_it_is_ready_in_or_once_it_is_decided(
    broadcast, delay_s, leaves_at
):
    at = play(broadcast(delay_s=delay_s), card("walker", 60, 53))

    assert at.server.settings.delay_s == delay_s
    assert on_stream(at) == {"walker": pytest.approx(leaves_at, abs=0.2)}


def test_a_card_without_an_earlier_second_leaves_the_delay_after_it_is_decided(broadcast):
    assert on_stream(play(broadcast(delay_s=30), card("patron", 60))) == {"patron": pytest.approx(90, abs=0.2)}


def test_a_card_never_leaves_before_an_earlier_one(broadcast):
    at = play(broadcast(delay_s=30), card("recap", 60), card("fight", 70, 55), card("walker", 80, 73))

    assert list(on_stream(at)) == ["recap", "fight", "walker"]
    assert list(on_stream(at).values()) == pytest.approx([90, 90, 103], abs=0.2)


def test_a_card_that_does_not_air_makes_none_wait(broadcast):
    held = card("held", 60, on_air=False, held="cooldown")
    at = play(broadcast(delay_s=30), held, card("fight", 70, 55))

    assert on_stream(at) == {"fight": pytest.approx(85, abs=0.2)}


def test_a_card_sent_by_hand_leaves_at_the_same_moment(broadcast):
    at = play(broadcast(delay_s=30, mode="manual"), card("walker", 60, 53), until=70)
    assert at.server.status()["cards"]["walker"] == {"state": "waiting", "age_s": 10, "fresh_s": 50}
    at.server.command({"cmd": "send", "value": "walker"})

    assert at.server.status()["cards"]["walker"] == {"state": "queued", "in_s": 13}
    assert on_stream(at.play(steady(71, 120))) == {"walker": pytest.approx(83, abs=0.2)}


def test_cards_that_leave_at_the_same_moment_keep_their_order_when_sent_by_hand(broadcast):
    at = play(broadcast(delay_s=30, mode="manual"), card("lanes", 60), card("fight", 70, 55), until=72)
    for name in ("fight", "lanes"):
        at.server.command({"cmd": "send", "value": name})

    assert list(on_stream(at.play(steady(73, 120)))) == ["lanes", "fight"]


@pytest.mark.parametrize(("delay_s", "decided_s", "before"), [(0, 60, 60), (2, 56, 56)])
def test_a_card_that_comes_in_a_burst_goes_out_after_the_seconds_before_it(broadcast, delay_s, decided_s, before):
    """Seconds 53 to 60 come at once at 60: late enough for the card to leave at once too."""
    at = play(broadcast(delay_s=delay_s), until=52, match_at=50)
    at.wait(60)
    for s in range(53, 61):
        at.server.heard(tick=s * 64)
        at.server.publish({"type": "tick", "t_s": GAME_S + s, "p_team0": 0.6, "odds": ""})
        if s == decided_s:
            at.server.publish(card("walker", s, s - 7))
    at.wait(66)
    out = [
        m["t_s"] - GAME_S if m["type"] == "tick" else "walker"
        for _, m in at.to_overlay
        if m["type"] in ("tick", "swing")
    ]

    assert out[out.index("walker") - 1] == before


def test_a_waiting_card_is_fresh_until_its_moment_on_a_long_delay(broadcast):
    at = play(broadcast(delay_s=100, mode="manual"), card("walker", 160, 153), until=160, match_at=150)

    assert at.server.status()["cards"]["walker"] == {"state": "waiting", "age_s": 0, "fresh_s": 93}


def test_a_pause_that_starts_after_the_ready_second_does_not_hold_the_card(broadcast):
    feed = [*steady(0, 56), ("pause", 56.5, 56.5), ("go", 116.5, 116.5), *((s, s + 60, s + 60) for s in range(57, 150))]
    at = play(broadcast(delay_s=30), card("walker", 60, 53), feed=feed)

    assert on_stream(at) == {"walker": pytest.approx(120, abs=0.2)}  # decided after the pause: at once


def test_a_ready_second_that_a_pause_made_longer_shows_its_card_once_it_is_over(broadcast):
    feed = [*steady(0, 52), ("pause", 52.5, 52.5), ("go", 112.5, 112.5), *((s, s + 60, s + 60) for s in range(53, 150))]
    at = play(broadcast(delay_s=30), card("walker", 60, 53), feed=feed)

    assert on_stream(at) == {"walker": pytest.approx(143, abs=0.2)}


def test_a_ready_second_the_feed_missed_leaves_the_card_as_decided(broadcast):
    feed = [row for row in steady(0, 150) if row[0] not in (52, 53, 54)]

    assert on_stream(play(broadcast(delay_s=30), card("walker", 60, 53), feed=feed)) == {
        "walker": pytest.approx(90, abs=0.2)
    }


# Never too early: a delay that may be wrong leaves the cards as they are decided

WALKER_CARD = card("walker", 60, 53)
AS_DECIDED = {"walker": pytest.approx(90, abs=0.2)}


def test_a_delay_typed_by_hand_shows_no_card_sooner(broadcast):
    assert on_stream(play(broadcast(delay_s=30), WALKER_CARD, match_at=None)) == AS_DECIDED


@pytest.mark.parametrize(("typed", "leaves_at"), [(35, 88), (29, 89)])
def test_after_match_a_longer_delay_still_shows_it_sooner_and_a_shorter_one_does_not(broadcast, typed, leaves_at):
    at = play(broadcast(delay_s=30), until=52)
    at.server.command({"cmd": "delay", "value": typed})
    play(at, WALKER_CARD, feed=steady(53, 120), match_at=None)

    assert on_stream(at) == {"walker": pytest.approx(leaves_at, abs=0.2)}


@pytest.mark.parametrize(("typed", "leaves_at"), [(35, 88), (29, 89), (20, 80), (1, 62)])
@pytest.mark.parametrize("mode", ["auto", "manual"])
def test_a_shorter_delay_typed_while_a_card_waits_brings_back_its_later_time(broadcast, mode, typed, leaves_at):
    at = play(broadcast(delay_s=30, mode=mode), WALKER_CARD, until=62)
    at.server.command({"cmd": "delay", "value": typed})
    at.server.command({"cmd": "send", "value": "walker"})

    assert on_stream(at.play(steady(63, 120))) == {"walker": pytest.approx(leaves_at, abs=0.2)}


def test_a_card_brought_back_to_its_later_time_still_goes_before_the_next_one(broadcast):
    at = play(broadcast(delay_s=30), card("fight", 60, 45), until=61)
    at.server.command({"cmd": "delay", "value": 20})
    at.wait(61.5)
    at.server.command({"cmd": "delay", "value": 30})
    play(at, card("walker", 66, 59), feed=steady(62, 120), match_at=62)

    assert list(on_stream(at)) == ["fight", "walker"]


def test_a_card_that_waits_when_the_feed_stalls_shows_as_it_is_decided(broadcast):
    stalled = [*steady(0, 62), *((s, s, 75) for s in range(63, 76)), *steady(76, 150)]

    assert on_stream(play(broadcast(delay_s=30), WALKER_CARD, feed=stalled)) == AS_DECIDED


@pytest.mark.parametrize(("same", "leaves_at"), [(True, 83), (False, 90)])
def test_the_next_match_shows_no_card_sooner_until_match_is_pressed_again(broadcast, same, leaves_at):
    at = play(broadcast(delay_s=30), until=51)
    at.server.reset(None, same_match=same)
    play(at, WALKER_CARD, feed=steady(52, 120), match_at=None)

    assert on_stream(at) == {"walker": pytest.approx(leaves_at, abs=0.2)}


def test_after_a_stall_no_card_shows_sooner_until_match_is_pressed_again(broadcast):
    stall = [*steady(0, 30), *((s, s, 42) for s in range(31, 43)), *steady(43, 200)]
    again = card("shrine", 160, 153)
    at = play(broadcast(delay_s=30), feed=stall[:31], match_at=30)
    play(at, WALKER_CARD, feed=[row for row in stall if 30 < row[0] <= 145], match_at=None)
    assert on_stream(at) == AS_DECIDED
    play(at, again, feed=steady(146, 200), match_at=150)

    assert on_stream(at)["shrine"] == pytest.approx(183, abs=0.2)


def test_a_recording_played_at_double_speed_shows_no_card_before_its_second(broadcast):
    at = play(broadcast(delay_s=30), WALKER_CARD, match_at=None, speed=2)

    assert on_stream(at) == {"walker": pytest.approx(60, abs=0.2)}  # decided at 30 s
