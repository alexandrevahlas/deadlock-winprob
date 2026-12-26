"""A Patron that falls always gets its card on air, in that second: the match can end right after."""

import pytest
from live_fixtures import building, buildings, stream
from swing_fixtures import rows
from test_delivery import LOOSE, MODEL
from test_what_airs import CONFIG, buff, cause, rift, steps, told

from deadlock_winprob.cards import make_card
from deadlock_winprob.delivery import pipeline, swing_message
from deadlock_winprob.swings import detect_swings, load_config

NAMES = ("Amber", "Sapphire")


def played(p, config=CONFIG, **options):
    return detect_swings(rows(p, **options), config, cause)


def shares(swing) -> tuple[float, float]:
    return swing.before, swing.after


@pytest.mark.parametrize("team", [0, 1])
@pytest.mark.parametrize("points", [0.30, 0.03, 0.0])
def test_a_patron_airs_in_the_second_it_falls_however_little_it_moved(team, points):
    p = steps((0, 0.65), (200, 0.65 + points)) if team == 0 else steps((0, 0.35), (200, 0.35 - points))

    [swing] = played(p, changes={200: {f"patrons_{team}": 1}})

    assert (swing.end_s, swing.trigger, swing.team, swing.on_air, swing.held) == (200, "Patron", team, True, None)


def test_it_airs_during_a_buff_and_the_recap_still_comes():
    p = steps((0, 0.50), (220, 0.65), (300, 0.90))

    swings = played(p, changes={220: {"patrons_0": 1}}, mid_bosses=buff(200, 380))

    assert told(swings) == [(220, "Patron", None), (380, "Rejuv push", None)]


def test_it_airs_a_few_seconds_after_another_card_and_the_next_one_waits():
    p = steps((0, 0.40), (200, 0.55), (225, 0.60), (240, 0.75))

    swings = played(p, changes={200: {"walkers_0": 1}, 225: {"patrons_0": 1}, 240: {"shrines_0": 1}})

    assert told(swings) == [(220, None, None), (225, "Patron", None), (260, None, "cooldown")]


def test_a_recap_due_in_the_same_second_waits_for_the_fight_and_the_cooldown():
    swings = played(steps((0, 0.50), (230, 0.65)), changes={260: {"patrons_0": 1}}, mid_bosses=buff(200, 260))

    assert told(swings) == [(260, "Patron", None), (280, "Rejuv push", "cooldown")]


def test_it_does_not_wait_for_the_pickups_of_a_mid_boss():
    p = steps((0, 0.50), (200, 0.70))

    swings = played(p, changes={200: {"mid_boss_kills_0": 1}, 205: {"patrons_0": 1}}, mid_bosses=buff(215, 380))

    assert told(swings)[0] == (205, "Patron", None)


def test_the_shrines_of_the_same_fight_are_in_its_card_and_make_no_second_one():
    p = steps((0, 0.50), (200, 0.62), (210, 0.75), (220, 0.90))

    swings = played(p, changes={200: {"shrines_0": 1}, 210: {"shrines_0": 1}, 220: {"patrons_0": 1}})

    assert told(swings) == [(220, "Patron", None)]
    assert shares(swings[0]) == (0.50, 0.90)


def test_a_rift_of_the_same_fight_is_measured_from_the_patron():
    p = steps((0, 0.50), (200, 0.80))

    swings = played(p, events=(195,), changes={205: {"patrons_0": 1}}, rifts=rift(200, 0))

    assert told(swings) == [(205, "Patron", None), (225, "Rift", "small change")]


def test_a_rift_card_due_in_the_same_second_stays_on_the_panel():
    p = steps((0, 0.50), (200, 0.70))

    swings = played(p, changes={220: {"patrons_0": 1}}, rifts=rift(200, 0))

    assert told(swings) == [(220, "Patron", None), (220, "Rift", "small change")]


def test_each_team_can_lose_its_patron_once():
    p = steps((0, 0.40), (200, 0.60), (230, 0.45))

    swings = played(p, changes={200: {"patrons_0": 1}, 230: {"patrons_1": 1}})

    assert [(s.end_s, s.team, s.on_air) for s in swings] == [(200, 0, True), (230, 1, True)]


@pytest.mark.parametrize("team", [0, 1])
def test_the_card_is_told_by_the_team_that_took_it_also_when_it_lost_points_in_the_fight(team):
    """The fight took Team0 from 70 to 40%, then its Patron kill to 43: the card starts at 40."""
    side = (lambda p: p) if team == 0 else (lambda p: 1 - p)
    p = steps((0, side(0.70)), (200, side(0.40)), (210, side(0.43)))

    [swing] = [s for s in played(p, events=(200,), changes={210: {f"patrons_{team}": 1}}) if s.trigger == "Patron"]
    message = swing_message(swing, MODEL, load_config(), NAMES)

    assert shares(swing) == pytest.approx((side(0.40), side(0.43)))
    assert message["card"]["team"] == team
    assert message["card"]["header"] == "Patron Down"
    assert message["card"]["icon"] == ("Archmother Down" if team == 0 else "Hidden King Down")
    assert message["card"]["lines"][0] == f"{NAMES[team]} 40% → 43%"


@pytest.mark.parametrize(("souls", "texts"), [([50_000, 40_000], []), ([50_600, 40_000], [["+0.6k", "+0"]])])
def test_a_card_told_right_after_another_has_no_row_of_zeros(souls, texts):
    a, b = rows(steps((0, 0.90)), changes={200: {"patrons_0": 1}})[199:201]
    a, b = (
        {**a, "totals": {"souls": [50_000, 40_000], "kills": [9, 5]}},
        {**b, "totals": {"souls": souls, "kills": [9, 5]}},
    )

    assert [r["text"] for r in make_card(MODEL, a, b, 200, NAMES, "Patron", [a, b], 0)["rows"]] == texts


def test_a_patron_already_down_when_the_stream_is_joined_makes_no_card():
    made = rows(steps((0, 0.50)), changes={200: {"patrons_0": 1}})

    assert detect_swings(made[200:], CONFIG, cause) == []


@pytest.mark.parametrize("team", [2, 3])
def test_it_airs_before_the_match_ends_one_second_later(team):
    index = next(b[1] for b in buildings(team) if b[0] == "boss_tier3")
    changes = {
        130.0: [building("boss_tier3", 130.0, index, team, None, 1)],
        131.0: [building("boss_tier3", 131.0, index, team, None, 0)],  # the Core
    }

    messages = [m for m in pipeline(stream(changes, until=150.0), MODEL, LOOSE) if m["type"] in ("swing", "end")]

    assert [(m["type"], m.get("trigger"), m.get("on_air")) for m in messages] == [
        ("swing", "Patron", True),
        ("end", None, None),
    ]
    assert messages[0]["card"]["team"] == 3 - team
