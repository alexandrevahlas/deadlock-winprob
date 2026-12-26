"""A Walker, a Shrine or a rift gets its card 10 s after it falls, without waiting for the end of the fight."""

from dataclasses import replace

import pytest
from swing_fixtures import rows
from test_what_airs import buff, cause, rift, steps, told

from deadlock_winprob.swings import SwingConfig, detect_swings

# lanes_end_cap_s=0: the stream is joined after the end of lanes, so nothing is held as laning.
CONFIG = SwingConfig(
    threshold_pts=8, hold_s=5, quiet_s=20, cooldown_s=40, max_fight_s=120, mid_boss_settle_s=20, lanes_end_cap_s=0,
    lead_pts=10, objective_settle_s=10,
)  # fmt: skip
BUSY = tuple(range(200, 260, 10))  # a kill every 10 s: the fight goes quiet at 270 only


def cards(p, config=CONFIG, **match):
    return detect_swings(rows(p, **match), config, cause)


def changes(swings):
    return [(s.end_s, round(s.before, 2), round(s.after, 2), s.trigger, s.held) for s in swings]


@pytest.mark.parametrize("team", [0, 1])
@pytest.mark.parametrize(("feature", "name"), [("walkers", "Walker"), ("shrines", "Shrine")])
def test_a_walker_or_a_shrine_gets_its_card_10_seconds_later_from_the_start_of_the_fight(feature, name, team):
    side = lambda p: p if team == 0 else round(1 - p, 2)
    p = steps((0, side(0.40)), (205, side(0.45)), (222, side(0.60)))

    swings = cards(p, events=BUSY, changes={220: {f"{feature}_{team}": 1}})

    assert changes(swings) == [(230, side(0.40), side(0.60), None, None)]
    assert cause(swings[0]) == name


@pytest.mark.parametrize("team", [0, 1])
@pytest.mark.parametrize("feature", ["walkers", "shrines"])
def test_a_walker_or_a_shrine_keeps_its_card_when_the_other_team_took_one_in_the_same_fight(feature, team):
    # Match 159713147: Amber's Walker at 20:46 and Sapphire's at 21:43. Their points cancel out.
    side = lambda p: p if team == 0 else round(1 - p, 2)
    p = steps((0, side(0.69)), (222, side(0.85)))

    swings = cards(p, events=BUSY, changes={205: {f"{feature}_{1 - team}": 1}, 220: {f"{feature}_{team}": 1}})

    assert (swings[0].end_s, swings[0].on_air, cause(swings[0])) == (
        230,
        True,
        {"walkers": "Walker", "shrines": "Shrine"}[feature],
    )
    assert (swings[0].before, swings[0].after) == (side(0.69), side(0.85))


def test_what_follows_the_card_is_measured_from_it():
    p = steps((0, 0.40), (222, 0.60), (240, 0.45))

    swings = cards(p, events=BUSY, changes={220: {"walkers_0": 1}})

    assert changes(swings) == [(230, 0.40, 0.60, None, None), (270, 0.60, 0.45, None, None)]
    assert swings[1].lead  # the other team takes the lead back


def test_a_walker_worth_too_little_after_10_seconds_waits_for_the_end_of_the_fight():
    p = steps((0, 0.40), (222, 0.47), (240, 0.55))

    assert changes(cards(p, events=BUSY, changes={220: {"walkers_0": 1}})) == [(270, 0.40, 0.55, None, None)]


def test_a_walker_of_the_team_that_lost_the_fight_makes_no_card():
    p = steps((0, 0.60), (222, 0.40), (240, 0.60))

    assert cards(p, events=BUSY, changes={220: {"walkers_0": 1}}) == []


def test_a_walker_too_soon_after_a_card_does_not_cut_the_fight():
    p = steps((0, 0.30), (202, 0.45), (232, 0.60))

    swings = cards(p, events=BUSY, changes={200: {"walkers_0": 1}, 230: {"walkers_0": 1}})

    assert changes(swings) == [(210, 0.30, 0.45, None, None), (270, 0.45, 0.60, None, None)]


@pytest.mark.parametrize(
    ("second_s", "expected"), [(226, [(236, 0.40, 0.70)]), (240, [(230, 0.40, 0.60), (270, 0.60, 0.70)])]
)
def test_two_shrines_do_not_get_two_cards_in_a_row(second_s, expected):
    p = steps((0, 0.40), (222, 0.60), (second_s, 0.70))
    swings = cards(p, events=BUSY, changes={220: {"shrines_0": 1}, second_s: {"shrines_0": 1}})

    assert [(s.end_s, round(s.before, 2), round(s.after, 2)) for s in swings if s.on_air] == expected


def test_a_patron_right_after_a_shrine_keeps_its_card():
    p = steps((0, 0.40), (222, 0.60), (236, 0.80))
    swings = cards(p, events=BUSY, changes={220: {"shrines_0": 1}, 236: {"patrons_0": 1}})

    assert changes(swings)[:2] == [(230, 0.40, 0.60, None, None), (236, 0.60, 0.80, "Patron", None)]


def test_a_rift_gets_its_card_10_seconds_later_from_the_start_of_the_fight():
    p = steps((0, 0.40), (222, 0.60), (240, 0.58))

    assert changes(cards(p, events=BUSY, rifts=rift(220, 0))) == [(230, 0.40, 0.60, "Rift", None)]


def test_a_rift_secured_after_a_card_of_its_fight_counts_from_that_card():
    # Sapphire's Walker told from 74 to 61, then Amber took the rift. From the start of the fight it lost points.
    p = steps((0, 0.74), (212, 0.61), (240, 0.70))

    swings = cards(p, events=BUSY, changes={210: {"walkers_1": 1}}, rifts=rift(252, 0))

    assert changes(swings)[:2] == [(220, 0.74, 0.61, None, None), (262, 0.61, 0.70, "Rift", None)]


def test_a_quiet_rift_gets_its_card_10_seconds_later():
    assert told(cards(steps((0, 0.40), (205, 0.50)), rifts=rift(200, 0))) == [(210, "Rift", None)]


@pytest.mark.parametrize(("team", "after"), [(1, 0.60), (None, 0.60), (None, 0.20)])
def test_a_rift_whose_team_did_not_gain_or_is_not_known_waits_for_the_end_of_the_fight(team, after):
    p = steps((0, 0.40), (222, after))

    assert [s.end_s for s in cards(p, events=BUSY, rifts=rift(220, team))] == [270, 270]


def test_a_rift_worth_too_little_after_10_seconds_waits_for_the_end_of_the_fight():
    p = steps((0, 0.40), (222, 0.45), (240, 0.60))

    assert [(s.end_s, s.trigger) for s in cards(p, events=BUSY, rifts=rift(220, 0)) if s.on_air] == [(270, "Rift")]


def test_a_rift_that_settles_with_the_mid_boss_leaves_the_card_to_the_mid_boss():
    p = steps((0, 0.40), (222, 0.60))

    swings = cards(
        p,
        events=BUSY,
        changes={225: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}},
        rifts=rift(220, 0),
        mid_bosses=buff(230, 400),
    )

    assert [(s.end_s, s.trigger) for s in swings if s.on_air][0] == (230, "Mid Boss")


def test_a_quick_rift_card_counts_every_second_of_its_fight():
    p = steps((0, 0.40), (222, 0.60))

    swing = cards(p, events=BUSY, rifts=rift(220, 0))[0]

    assert [r["t_s"] for r in swing.rows] == list(range(199, 231))


def test_a_walker_and_a_rift_of_one_fight_make_one_card():
    p = steps((0, 0.40), (222, 0.60))

    swings = cards(p, events=BUSY, changes={220: {"walkers_0": 1}}, rifts=rift(224, 0))

    assert [(s.end_s, s.trigger) for s in swings if s.on_air] == [(230, None)]


def test_a_walker_waits_while_the_rejuvenators_are_picked_up():
    """Team0 kills the Mid Boss and Team1 takes the Rejuvenators at 228: Team0 gets no card before."""
    p = steps((0, 0.40), (212, 0.60), (228, 0.30))
    boss = {"killed_s": 212, "killed_by": 0, "revives_used": 0, "window_end_s": 420}
    stolen = lambda t: (
        [{**boss, "pickups": [0, 3] if t >= 228 else [0, 0], "claimed_by": 1 if t >= 228 else None}] if t >= 212 else []
    )

    swings = cards(
        p,
        events=(200,),
        changes={210: {"walkers_0": 1}, 212: {"mid_boss_kills_0": 1}, 228: {"mid_boss_claims_1": 1}},
        mid_bosses=stolen,
    )

    assert [(s.end_s, s.trigger, s.team, s.on_air) for s in swings][0] == (228, "Mid Boss", 1, True)


def test_a_rift_taken_during_a_buff_does_not_cut_the_fight():
    p = steps((0, 0.40), (222, 0.50), (240, 0.60))

    swings = cards(p, events=BUSY, changes={250: {"walkers_0": 1}}, rifts=rift(220, 0), mid_bosses=buff(190, 400))

    assert changes(swings)[0] == (260, 0.40, 0.60, None, None)  # the Walker tells the whole fight


def test_a_walker_just_before_the_buff_ends_gets_the_card_of_the_recap():
    p = steps((0, 0.40), (222, 0.60))

    swings = cards(p, events=(200,), changes={220: {"walkers_0": 1}}, mid_bosses=buff(190, 230))

    assert told(swings) == [(230, None, None), (240, "Rejuv push", "cooldown")]


def test_no_walker_card_before_the_end_of_lanes():
    p = steps((0, 0.40), (222, 0.60))

    swings = cards(p, replace(CONFIG, lanes_end_cap_s=840), events=BUSY, changes={220: {"walkers_0": 1}}, stop=350)

    assert [s.held for s in swings] == ["laning"]


# A hole in the feed


def with_gap(feed, from_s, to_s):
    before = [r for r in feed if r["t_s"] <= from_s]
    return [*before, {"gap_from_s": from_s, "gap_to_s": to_s}, *[r for r in feed if r["t_s"] >= to_s]]


def test_a_buff_that_still_runs_after_a_hole_keeps_its_recap():
    feed = rows(steps((0, 0.40), (240, 0.60)), mid_bosses=buff(200, 380))

    assert changes(detect_swings(with_gap(feed, 219, 222), CONFIG, cause)) == [(380, 0.40, 0.60, "Rejuv push", None)]


def test_a_buff_that_ran_out_in_a_hole_has_no_recap():
    feed = rows(steps((0, 0.40), (240, 0.60)), mid_bosses=buff(200, 380))

    assert detect_swings(with_gap(feed, 360, 390), CONFIG, cause) == []


def test_a_buff_whose_start_fell_in_a_hole_has_no_recap():
    feed = rows(steps((0, 0.40), (240, 0.60)), mid_bosses=buff(200, 380))

    assert detect_swings(with_gap(feed, 198, 203), CONFIG, cause) == []


def test_a_walker_that_fell_before_a_hole_makes_no_card():
    feed = rows(steps((0, 0.40), (222, 0.60)), events=BUSY, changes={220: {"walkers_0": 1}})

    assert [s for s in detect_swings(with_gap(feed, 225, 228), CONFIG, cause) if s.on_air] == []
