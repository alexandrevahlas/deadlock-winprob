"""Which swings go on air: a fight that names an objective, a recap, or a team that takes the lead."""

from dataclasses import replace

import pytest
from swing_fixtures import rows

from deadlock_winprob import delivery
from deadlock_winprob.cards import make_card, swing_cause
from deadlock_winprob.delivery import swing_message
from deadlock_winprob.live_runner import DEFAULT_MODEL
from deadlock_winprob.model import load
from deadlock_winprob.pregame import night_shift_model
from deadlock_winprob.swings import OBJECTIVES, Swing, SwingConfig, detect_swings, load_config

MODEL = load(DEFAULT_MODEL)
# lanes_end_cap_s=0: the stream is joined after the end of lanes, so nothing is held as laning.
# objective_settle_s=999: every card waits for the end of its fight. The quick ones are in test_quick_cards.py.
CONFIG = SwingConfig(
    threshold_pts=10,
    hold_s=5,
    quiet_s=20,
    cooldown_s=60,
    max_fight_s=120,
    mid_boss_settle_s=20,
    objective_settle_s=999,
    lanes_end_cap_s=0,
    lead_pts=20,
)


def cause(swing: Swing) -> str:
    return swing_cause(MODEL, swing)


def steps(*points: tuple[int, float]):
    """P(Team0 wins) that takes each value from its second on."""
    return lambda t: [p for at, p in points if at <= t][-1]


def seen(swings: list[Swing]) -> list[tuple]:
    return [(s.end_s, s.on_air, s.held, s.lead) for s in swings]


def buff(from_s: int, to_s: int):
    """A Rejuvenator buff of Team0: its recap starts at from_s and is due at to_s."""
    boss = {"killed_s": from_s - 5, "killed_by": 0, "claimed_by": 0, "revives_used": 0, "window_end_s": to_s}
    return lambda t: [{**boss, "pickups": [3, 0] if t >= from_s else [0, 0]}] if t >= from_s - 5 else []


def rift(secured_s: int, team: int | None):
    """A rift the team takes at secured_s: with no fight around it, its card is due 20 s later."""
    seen_from = {"appeared_s": 150, "secured_s": None, "secured_by": None, "souls": [0, 0]}
    return lambda t: (
        [] if t < 150 else [{**seen_from, "secured_s": secured_s, "secured_by": team} if t >= secured_s else seen_from]
    )


def told(swings: list[Swing]) -> list[tuple]:
    return [(s.end_s, s.trigger, s.held) for s in swings]


# A fight's card needs an objective


def test_a_fight_with_no_objective_stays_on_the_panel():
    swings = detect_swings(rows(steps((0, 0.60), (200, 0.75)), events=(200,)), CONFIG, cause)

    assert seen(swings) == [(220, False, "no objective", False)]


def test_a_held_fight_does_not_block_the_walker_30_seconds_later():
    p = steps((0, 0.55), (200, 0.67), (230, 0.80))

    swings = detect_swings(rows(p, events=(200,), changes={230: {"walkers_0": 1}}), CONFIG, cause)

    assert seen(swings) == [(220, False, "no objective", False), (250, True, None, False)]


def test_a_fight_where_the_other_team_took_the_building_is_held():
    p = steps((0, 0.60), (200, 0.75))

    swings = detect_swings(rows(p, events=(200, 202, 204), changes={205: {"walkers_1": 1}}), CONFIG, cause)

    assert seen(swings) == [(225, False, "no objective", False)]


@pytest.mark.parametrize("feature", ["walkers", "barrack_bosses", "shrines"])
@pytest.mark.parametrize("team", [0, 1])
def test_a_fight_that_took_an_objective_airs(feature, team):
    p = steps((0, 0.50), (200, 0.65 if team == 0 else 0.35))

    swings = detect_swings(rows(p, changes={200: {f"{feature}_{team}": 1}}), CONFIG, cause)

    assert seen(swings) == [(220, True, None, False)]


def test_a_recap_that_moved_enough_airs_whatever_it_names():
    swings = detect_swings(rows(steps((0, 0.50), (230, 0.62)), mid_bosses=buff(200, 260)), CONFIG, cause)

    assert [(s.trigger, s.on_air) for s in swings] == [("Rejuv push", True)]


def test_the_older_reasons_come_before_no_objective():
    p = steps((0, 0.40), (200, 0.52), (230, 0.65))
    walker_then_kill = rows(p, events=(230,), changes={200: {"walkers_0": 1}})

    assert [s.held for s in detect_swings(walker_then_kill, CONFIG, cause)] == [None, "cooldown"]

    laning = replace(CONFIG, lanes_end_cap_s=840)
    assert [s.held for s in detect_swings(rows(steps((0, 0.60), (200, 0.75)), events=(200,)), laning, cause)] == [
        "laning"
    ]


def test_what_airs_is_decided_by_the_cause_the_card_prints():
    for changes in ({"walkers_0": 1}, {"walkers_1": 1}, {"guardians_0": 2}, {"shrines_0": 1, "walkers_1": 1}, {}):
        swings = detect_swings(
            rows(steps((0, 0.60), (200, 0.75)), events=(200,), changes={201: changes}), CONFIG, cause
        )
        [swing] = swings
        card = make_card(
            MODEL,
            swing.before_row,
            swing.after_row,
            swing.start_s,
            trigger=swing.trigger,
            rows=swing.rows,
            lead=swing.lead,
        )

        assert cause(swing) == card["cause"]
        assert swing.on_air == (card["cause"] in OBJECTIVES)


def test_a_night_shift_swing_is_decided_and_named_with_the_same_model():
    changes = {200: {"walkers_0": 1}}
    made = [{**r, "night_shift": 12} for r in rows(steps((0, 0.60), (200, 0.75)), events=(200,), changes=changes)]
    [swing] = detect_swings(made, CONFIG, cause)

    assert swing.on_air and swing_message(swing, MODEL, CONFIG, ("Amber", "Sapphire"))["card"]["cause"] == "Walker"


def test_the_live_program_decides_what_airs_with_the_model_that_splits_the_card(monkeypatch):
    changes = {200: {"walkers_0": 1}}
    made = [
        {**r, "night_shift": 12, "urns": []}
        for r in rows(steps((0, 0.60), (200, 0.75)), events=(200,), changes=changes)
    ]
    monkeypatch.setattr(delivery, "run", lambda events, model, ratings, seen: made)
    used = []
    monkeypatch.setattr(delivery, "swing_cause", lambda model, swing: used.append(model) or swing_cause(model, swing))

    [swing] = [m for m in delivery.pipeline([], MODEL, CONFIG) if m["type"] == "swing"]

    assert swing["on_air"] and used
    assert all(model == night_shift_model(MODEL) != MODEL for model in used)


# A rift or a Rejuvenator recap needs threshold_pts, like a fight


def test_a_rift_that_moved_one_point_does_not_silence_the_mid_boss_after_it():
    p = steps((0, 0.60), (200, 0.61), (265, 0.92))
    changes = {250: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}}

    swings = detect_swings(rows(p, changes=changes, rifts=rift(200, 0)), CONFIG, cause)

    assert told(swings) == [(220, "Rift", "small change"), (270, "Mid Boss", None)]


@pytest.mark.parametrize("sign", [1, -1])
@pytest.mark.parametrize(("change", "held"), [(0.09, "small change"), (0.10, None)])
def test_a_buff_recap_needs_ten_points_for_either_team(change, held, sign):
    p = steps((0, 0.50), (230, 0.50 + sign * change))

    assert told(detect_swings(rows(p, mid_bosses=buff(200, 260)), CONFIG, cause)) == [(260, "Rejuv push", held)]


@pytest.mark.parametrize("team", [0, 1])
@pytest.mark.parametrize(("change", "held"), [(0.09, "small change"), (0.10, None)])
def test_a_rift_card_needs_ten_points(change, held, team):
    p = steps((0, 0.50), (200, 0.50 + change if team == 0 else 0.50 - change))

    assert told(detect_swings(rows(p, rifts=rift(200, team)), CONFIG, cause)) == [(220, "Rift", held)]


def test_a_small_buff_recap_does_not_hold_the_fight_that_ends_with_it():
    p = steps((0, 0.40), (200, 0.52), (205, 0.55))  # the Walker falls before the first pickup at 205

    swings = detect_swings(
        rows(p, events=(215,), changes={200: {"walkers_0": 1}}, mid_bosses=buff(205, 225)), CONFIG, cause
    )

    assert told(swings) == [(235, None, None), (235, "Rejuv push", "small change")]


def test_a_small_rift_does_not_hold_the_fight_that_ends_with_it():
    p = steps((0, 0.50), (200, 0.62), (260, 0.51))  # the Mid Boss card at 220 takes the first half of the fight
    changes = {200: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}, 270: {"walkers_1": 1}}

    swings = detect_swings(rows(p, events=(215, 230, 245, 260), changes=changes, rifts=rift(265, 1)), CONFIG, cause)

    assert told(swings) == [(220, "Mid Boss", None), (290, None, None), (290, "Rift", "small change")]


def test_a_small_recap_inside_the_cooldown_does_not_lengthen_it():
    p = steps((0, 0.40), (200, 0.52), (250, 0.53), (265, 0.65))
    changes = {200: {"walkers_0": 1}, 265: {"walkers_0": 1}}

    swings = detect_swings(rows(p, changes=changes, rifts=rift(240, 0)), CONFIG, cause)

    assert told(swings) == [(220, None, None), (260, "Rift", "small change"), (285, None, None)]


def test_end_of_lanes_airs_at_zero_points():
    swings = detect_swings(rows(steps((0, 0.50)), start=700, stop=900), replace(CONFIG, lanes_end_cap_s=840), cause)

    assert told(swings) == [(840, "End of lanes", None)]


# A rift card needs the team that took the rift to be the one that gained


def test_a_rift_whose_team_gained_makes_its_card():
    p = steps((0, 0.50), (240, 0.62))

    swings = detect_swings(rows(p, events=(240,), changes={240: {"walkers_0": 1}}, rifts=rift(250, 0)), CONFIG, cause)

    assert told(swings) == [(260, None, "in Rift"), (270, "Rift", None)]


@pytest.mark.parametrize("walker_s", [240, 255])  # the fight is over before the rift card is due, or with it
def test_a_walker_of_the_other_team_is_told_instead_of_the_rift(walker_s):
    p = steps((0, 0.50), (240, 0.38))
    changes = {walker_s: {"walkers_1": 1}}

    swings = detect_swings(rows(p, events=(240,), changes=changes, rifts=rift(250, 0)), CONFIG, cause)
    [card] = [swing_message(s, MODEL, CONFIG, ("Amber", "Sapphire"))["card"] for s in swings if s.on_air]

    assert told(swings) == [(walker_s + 20, None, None), (max(walker_s + 20, 270), "Rift", "other team gained")]
    assert (card["header"], card["team"]) == ("Walker Down", 1)


def test_a_rift_the_other_team_gained_from_makes_no_card_and_starts_no_cooldown():
    p = steps((0, 0.55), (240, 0.67), (290, 0.80))

    swings = detect_swings(
        rows(p, events=(240, 255), changes={290: {"walkers_0": 1}}, rifts=rift(250, 1)), CONFIG, cause
    )

    assert told(swings) == [(275, None, "no objective"), (275, "Rift", "other team gained"), (310, None, None)]


def test_the_team_that_takes_the_lead_is_told_instead_of_the_rift_of_the_other():
    p = steps((0, 0.40), (240, 0.65))

    swings = detect_swings(rows(p, events=(240, 255), rifts=rift(250, 1)), CONFIG, cause)

    assert told(swings) == [(275, None, None), (275, "Rift", "other team gained")]
    assert swings[0].lead


@pytest.mark.parametrize("after", [0.38, 0.62])
def test_a_rift_taken_by_a_team_that_is_not_known_needs_ten_points_only(after):
    p = steps((0, 0.50), (200, after))

    assert told(detect_swings(rows(p, rifts=rift(200, None)), CONFIG, cause)) == [(220, "Rift", None)]


def test_a_buff_recap_airs_when_the_other_team_gained():
    p = steps((0, 0.50), (230, 0.38))

    assert told(detect_swings(rows(p, mid_bosses=buff(200, 260)), CONFIG, cause)) == [(260, "Rejuv push", None)]


# While a Rejuvenator buff runs, only a Walker or a Shrine gets a card before the recap


@pytest.mark.parametrize("team", [0, 1])
@pytest.mark.parametrize("feature", ["walkers", "shrines"])
def test_a_walker_or_a_shrine_airs_during_a_buff(feature, team):
    p = steps((0, 0.50), (220, 0.62 if team == 0 else 0.38))

    swings = detect_swings(rows(p, changes={220: {f"{feature}_{team}": 1}}, mid_bosses=buff(200, 380)), CONFIG, cause)

    assert told(swings) == [(240, None, None), (380, "Rejuv push", None)]


def test_a_walker_that_moved_nine_points_during_a_buff_makes_no_card():
    p = steps((0, 0.50), (220, 0.59))

    swings = detect_swings(rows(p, changes={220: {"walkers_0": 1}}, mid_bosses=buff(200, 380)), CONFIG, cause)

    assert told(swings) == [(380, "Rejuv push", "small change")]


def test_a_second_walker_40_seconds_later_in_the_buff_waits_for_the_cooldown():
    p = steps((0, 0.40), (220, 0.52), (260, 0.64))

    swings = detect_swings(
        rows(p, changes={220: {"walkers_0": 1}, 260: {"walkers_0": 1}}, mid_bosses=buff(200, 380)), CONFIG, cause
    )

    assert told(swings) == [(240, None, None), (280, None, "cooldown"), (380, "Rejuv push", None)]


@pytest.mark.parametrize("changes", [{"barrack_bosses_0": 1}, {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}, {}])
def test_every_other_fight_waits_for_the_recap(changes):
    p = steps((0, 0.40), (225, 0.65))  # 25 points and a new favourite

    swings = detect_swings(rows(p, events=(225,), changes={220: changes}, mid_bosses=buff(200, 380)), CONFIG, cause)

    assert told(swings) == [(245, None, "in Rejuv push"), (380, "Rejuv push", None)]


@pytest.mark.parametrize(
    ("start", "walker_held", "recap_held"),
    [(0.50, "in Rejuv push", None), (0.62, None, "small change")],  # the buff brings 15 points, or 3
)
def test_a_walker_that_ends_with_the_recap_airs_only_if_the_recap_does_not(start, walker_held, recap_held):
    p = steps((0, start), (230, 0.50), (250, 0.65))

    swings = detect_swings(rows(p, changes={250: {"walkers_0": 1}}, mid_bosses=buff(200, 260)), CONFIG, cause)

    assert told(swings) == [(270, None, walker_held), (270, "Rejuv push", recap_held)]


def test_a_rift_taken_during_a_buff_does_not_hold_the_walker_of_its_fight():
    p = steps((0, 0.50), (220, 0.65))
    changes = {220: {"walkers_0": 1}}

    swings = detect_swings(
        rows(p, events=(235,), changes=changes, mid_bosses=buff(200, 380), rifts=rift(225, 0)), CONFIG, cause
    )

    assert told(swings) == [(255, None, None), (255, "Rift", "in Rejuv push"), (380, "Rejuv push", None)]


def test_a_recap_40_seconds_after_a_walker_waits_for_the_cooldown():
    p = steps((0, 0.50), (220, 0.65))

    swings = detect_swings(rows(p, changes={220: {"walkers_0": 1}}, mid_bosses=buff(200, 280)), CONFIG, cause)

    assert told(swings) == [(240, None, None), (280, "Rejuv push", "cooldown")]


# Takes the Lead


def lead(before: float, after: float, shown: tuple[float, float] | None = None, **changes) -> list[tuple]:
    """A fight with kills only that moves Team0 from before to after, and the % printed if another."""
    made = rows(steps((0, before), (200, after)), events=(200,), changes={200: changes} if changes else None)
    if shown:
        made = [{**r, "p_shown": shown[0] if r["t_s"] < 200 else shown[1]} for r in made]
    return seen(detect_swings(made, CONFIG, cause))


def test_the_points_a_lead_card_needs_come_from_the_config_file():
    assert load_config().lead_pts == 10


@pytest.mark.parametrize(("before", "after"), [(0.41, 0.61), (0.61, 0.41), (0.213, 0.622)])
def test_a_fight_of_20_points_that_changes_the_favourite_airs(before, after):
    assert lead(before, after) == [(220, True, None, True)]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (0.41, 0.609),  # 19.9 points
        (0.55, 0.80),  # the favourite stays
        (0.20, 0.45),
        (0.30, 0.50),  # nobody leads at 50%
        (0.50, 0.75),
    ],
)
def test_a_smaller_change_or_the_same_favourite_is_held(before, after):
    assert lead(before, after) == [(220, False, "no objective", False)]


@pytest.mark.parametrize(
    ("shown", "takes"),
    [
        ((0.38, 0.62), True),
        ((0.52, 0.72), False),  # the printed favourite stays
        ((0.30, 0.504), False),  # prints 50%
        ((0.496, 0.70), False),  # printed 50% before
        ((0.494, 0.70), True),  # printed 49% before
        ((0.42, 0.58), False),  # the printed % moves by 16 points only
    ],
)
def test_the_favourite_must_change_in_the_printed_percent_too(shown, takes):
    assert lead(0.41, 0.63, shown) == [(220, takes, None if takes else "no objective", takes)]


def test_a_printed_change_alone_is_not_a_lead():
    assert lead(0.55, 0.76, (0.45, 0.66)) == [(220, False, "no objective", False)]


def test_a_lead_card_starts_the_cooldown_and_waits_for_it_like_any_other():
    p = steps((0, 0.40), (200, 0.61), (235, 0.75))
    first = detect_swings(rows(p, events=(200,), changes={235: {"walkers_0": 1}}), CONFIG, cause)
    assert seen(first) == [(220, True, None, True), (255, False, "cooldown", False)]

    p = steps((0, 0.30), (200, 0.45), (235, 0.66))
    second = detect_swings(rows(p, events=(235,), changes={200: {"walkers_0": 1}}), CONFIG, cause)
    assert seen(second) == [(220, True, None, False), (255, False, "cooldown", True)]


def test_a_fight_cut_by_the_end_of_the_game_still_says_who_took_the_lead():
    feed = rows(steps((0, 0.30), (200, 0.70)), events=(200,), stop=210)
    [swing] = detect_swings([*feed, {"end": True, "winner": 0}], CONFIG, cause)

    assert (swing.end_s, swing.on_air, swing.held, swing.lead) == (210, False, "game over", True)


def test_a_fight_that_took_an_objective_keeps_its_own_name_when_it_changes_the_favourite():
    assert lead(0.30, 0.70, walkers_0=1) == [(220, True, None, False)]
