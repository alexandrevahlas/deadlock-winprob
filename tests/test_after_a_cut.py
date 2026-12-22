"""What the pipeline says after a cut that skipped seconds (brief 22, part B, rule 3): a snapshot does not say
since when a hero is dead, so each second carries "unsure" until every hero dead in it is alive again."""

import json

import pytest

from deadlock_winprob.delivery import pipeline
from live_fixtures import BASE_POSITION, building, buildings, end, entity, hero_killed, pawn, snapshot, stream, tick_end, tick_of, ticks
from test_delivery import LOOSE, MODEL

HERO, OTHER, ENEMY = 101, 102, 107
CUT, BACK = 130.0, 190.0
WALKER = next(index for kind, index, _ in buildings(3) if kind == "boss_tier2")
PATRON = next(index for kind, index, _ in buildings(2) if kind == "boss_tier3")
FIELD = [0.0, 2000.0, 300.0]


def rejoined(at=BACK, missing=(), health=None, position=None):
    """The snapshot of a new connection. health: pawn -> its health then, 800 for the others; position: where they stand."""
    creates = {("player_pawn_entity_create", index): pawn(at, index, 2, h, "create", position) for index, h in (health or {}).items()}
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
    return list(pipeline(first + rejoined(**snap) + played(snap.get("at", BACK) + 0.25, until, changes or {}) + [end()], MODEL, LOOSE))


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

    assert unsure(after_cut({200.0: [pawn(200.0, HERO, 2, health=800)]}, before=before, health={HERO: 0})) == list(range(190, 200))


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


def test_a_match_joined_late_is_shown_at_once_as_today():
    events = rejoined(health={HERO: 0}) + ticks(190.25, 200.0) + [end()]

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
    fall = {195.0: [building("boss_tier2", 195.0, WALKER, 3, 1, 0, delta="delete")], 200.0: [pawn(200.0, HERO, 2, health=800)]}

    assert [m["trigger"] for m in after_cut(fall) if m["type"] == "swing"] != []
    assert [m for m in after_cut(fall, health={HERO: 0}) if m["type"] in ("swing", "event")] == []


def test_a_card_can_come_again_once_it_is_sure():
    changes = {200.0: [pawn(200.0, HERO, 2, health=800)], 210.0: [building("boss_tier2", 210.0, WALKER, 3, 1, 0, delta="delete")]}

    assert [m["start_s"] for m in after_cut(changes, health={HERO: 0}) if m["type"] == "swing"] != []


def test_the_end_without_a_winner_after_a_cut_is_no_error():
    assert after_cut()[-1] == {"type": "end"}
