"""The cards of big moments: a Mid Boss measured from its own second, a big fight, a comeback."""

import random
from dataclasses import replace

import pytest

from deadlock_winprob.big_moments import TOLD, TOLD_DEFENSE, detect_cards
from deadlock_winprob.cards import DEFAULT_NAMES
from deadlock_winprob.delivery import swing_message
from deadlock_winprob.swings import Swing, detect_swings, load_config
from swing_fixtures import rows
from test_what_airs import MODEL, buff, cause, rift, steps

CONFIG = replace(load_config(), lanes_end_cap_s=0)  # joined after the end of lanes: nothing is held as laning


def flip(p: float, team: int) -> float:
    return p if team == 0 else round(1 - p, 4)


def cards(p, config=CONFIG, **match) -> list[Swing]:
    return detect_cards(rows(p, **match), config, cause)


def named(swings: list[Swing]) -> list[tuple]:
    return [
        (s.end_s, "Takes the lead" if s.lead else cause(s), round(s.before, 2), round(s.after, 2))
        for s in swings
        if s.on_air
    ]


def boss(
    killed_s: int,
    team: int = 0,
    killer: int | None = None,
    pickups_s: int | None = None,
    window_end_s: int | None = None,
):
    """A Mid Boss killed at killed_s whose three Rejuvenators go to `team`, 5 s later if nothing else is said."""
    pickups_s = killed_s + 5 if pickups_s is None else pickups_s
    known = {
        "killed_s": killed_s,
        "killed_by": team if killer is None else killer,
        "revives_used": 0,
        "window_end_s": window_end_s,
    }
    got = [3, 0] if team == 0 else [0, 3]
    return lambda t: (
        []
        if t < killed_s
        else [
            {
                **known,
                "claimed_by": team if t >= pickups_s else known["killed_by"],
                "pickups": got if t >= pickups_s else [0, 0],
            }
        ]
    )


def both_died(team: int, at_s: int) -> dict[int, dict[str, int]]:
    """Two heroes of the team die in the same second: enough for the other team to win the fight."""
    return {at_s: {f"heroes_alive_{team}": -2}}


def killed(at_s: int, team: int = 0) -> dict[int, dict[str, int]]:
    return {at_s: {f"mid_boss_kills_{team}": 1, f"mid_boss_claims_{team}": 1}}


# The Mid Boss


@pytest.mark.parametrize("team", [0, 1])
def test_points_the_other_team_won_before_the_boss_do_not_hide_it(team):
    p = steps(*[(at, flip(value, team)) for at, value in ((0, 0.60), (200, 0.48), (222, 0.57))])
    match = {"events": (200, 210), "changes": killed(220, team), "mid_bosses": boss(220, team)}

    assert [
        s for s in detect_swings(rows(p, **match), CONFIG, cause) if s.on_air
    ] == []  # the fight as a whole moved 3 points
    [card] = [s for s in cards(p, **match) if s.on_air]
    assert (card.end_s, card.trigger, card.team) == (226, "Mid Boss", team)
    assert (card.before, card.after, card.start_s) == (flip(0.48, team), flip(0.57, team), 220)


@pytest.mark.parametrize(("points", "at_s"), [(0.09, [225]), (0.06, [250]), (0.04, [])])
def test_a_small_change_waits_30_seconds_and_a_smaller_one_gets_no_card(points, at_s):
    match = {"changes": killed(220), "mid_bosses": boss(220)}

    assert [s.end_s for s in cards(steps((0, 0.50), (220, 0.50 + points)), **match) if s.on_air] == at_s


@pytest.mark.parametrize(("gain_s", "airs"), [(255, True), (265, False)])
def test_the_card_comes_within_45_seconds_or_not_at_all(gain_s, airs):
    swings = cards(steps((0, 0.50), (gain_s, 0.57)), changes=killed(220), mid_bosses=boss(220))

    assert any(s.on_air for s in swings) == airs


FIGHT = (
    (0, 0.86),
    (170, 0.69),
    (190, 0.87),
    (221, 0.88),
)  # match 159713147: the other team gained first, then lost it all


@pytest.mark.parametrize("team", [0, 1])
def test_a_boss_that_gave_little_counts_the_fight_that_won_it_after_30_seconds(team):
    p = steps(*[(at, flip(value, team)) for at, value in FIGHT])
    match = {"events": (170, 180, 190, 210), "changes": killed(220, team), "mid_bosses": boss(220, team)}
    [card] = [s for s in cards(p, **match) if s.on_air]

    assert (card.end_s, card.trigger, card.team) == (250, "Mid Boss", team)
    assert (card.before, card.after) == (flip(0.69, team), flip(0.88, team))


@pytest.mark.parametrize(
    "p",
    [
        ((0, 0.69), (150, 0.87), (221, 0.88)),  # won more than a minute before the boss
        ((0, 0.86), (170, 0.81), (190, 0.87), (221, 0.88)),  # 7 points
        ((0, 0.86), (170, 0.69), (173, 0.87), (221, 0.88)),  # the low held 3 seconds only
        ((0, 0.86), (170, 0.69), (190, 0.87), (221, 0.88), (247, 0.75)),  # lost again by then
        ((0, 0.88), (230, 0.79), (240, 0.88)),  # lost and won back after the boss
    ],
)
def test_the_fight_that_won_the_boss_is_not_counted(p):
    swings = cards(steps(*p), changes=killed(220), mid_bosses=boss(220))

    assert not [s for s in swings if s.on_air]


def test_the_fight_that_won_the_boss_counts_once_its_points_held_5_seconds():
    p = steps((0, 0.86), (170, 0.69), (190, 0.74), (249, 0.78))
    [card] = [s for s in cards(p, changes=killed(220), mid_bosses=boss(220)) if s.on_air]

    assert (card.end_s, card.before, card.after) == (253, 0.69, 0.78)


def test_the_fight_that_won_the_boss_counts_from_the_card_before():
    p = steps((0, 0.50), (171, 0.40), (185, 0.60), (205, 0.70), (221, 0.71))
    swings = cards(p, events=(170,), changes={**killed(220), 178: {"walkers_0": 1}}, mid_bosses=boss(220))

    assert named(swings) == [(188, "Walker", 0.50, 0.60), (250, "Mid Boss", 0.60, 0.71)]


def test_a_stolen_boss_is_told_for_the_team_that_has_it_once_that_is_known():
    changes = {220: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}, 228: {"mid_boss_claims_1": 1}}
    [card] = [
        s
        for s in cards(
            steps((0, 0.60), (205, 0.70), (221, 0.62)),
            events=(205,),
            changes=changes,
            mid_bosses=boss(220, 1, killer=0, pickups_s=228),
        )
        if s.on_air
    ]

    message = swing_message(card, MODEL, CONFIG, DEFAULT_NAMES)
    assert (card.end_s, card.team, message["card"]["header"], message["card"]["team"]) == (228, 1, "Mid Boss Stolen", 1)
    assert (card.before, card.after) == (0.70, 0.62)


def test_a_boss_told_by_its_fight_gets_one_card():
    p = steps((0, 0.50), (222, 0.57), (226, 0.70))
    swings = cards(p, events=(214, 230, 240), changes=killed(220), mid_bosses=boss(220))

    assert [s.trigger for s in swings if s.on_air] == ["Mid Boss"]


@pytest.mark.parametrize(("end", "held"), [(0.70, "no objective"), (0.69, TOLD)])
def test_the_same_boss_gets_no_second_card(end, held):
    # The boss is told at 232 from its own second. The end of the fight would name it again.
    p = steps((0, 0.60), (200, 0.53), (228, 0.62), (240, end))
    swings = cards(p, events=(200, 240), changes=killed(220), mid_bosses=boss(220))

    assert [(s.end_s, s.on_air) for s in swings] == [(232, True), (260, False)]
    assert (swings[1].before, swings[1].held) == (0.62, held)


def test_the_same_boss_gets_no_second_card_whatever_names_the_rest_of_its_fight():
    p = steps((0, 0.60), (200, 0.53), (228, 0.62), (240, 0.80))
    made = rows(p, events=(200, 240), changes=killed(220), mid_bosses=boss(220))

    assert [s.end_s for s in detect_cards(made, CONFIG, lambda swing: "Mid Boss") if s.on_air] == [232]


def test_a_fight_held_back_for_the_boss_card_makes_no_walker_wait():
    p = steps((0, 0.60), (200, 0.53), (228, 0.62), (240, 0.69), (277, 0.80))
    swings = cards(p, events=(200, 240), changes={**killed(220), 275: {"walkers_0": 1}}, mid_bosses=boss(220))

    assert named(swings) == [(232, "Mid Boss", 0.53, 0.62), (285, "Walker", 0.69, 0.80)]


def test_the_rest_of_the_boss_fight_can_take_the_lead():
    p = steps((0, 0.35), (222, 0.40), (227, 0.45), (240, 0.60))
    swings = cards(p, events=(210, 240), changes=killed(220), mid_bosses=boss(220))

    assert named(swings) == [(231, "Mid Boss", 0.35, 0.45), (260, "Takes the lead", 0.45, 0.60)]


def test_the_boss_waits_while_a_walkers_card_is_about_to_be_decided():
    p = steps((0, 0.50), (226, 0.59))
    swings = cards(p, changes={**killed(220), 224: {"walkers_1": 1}}, mid_bosses=boss(220))

    assert named(swings) == [(234, "Mid Boss", 0.50, 0.59)]


def test_a_walker_that_falls_after_the_boss_card_gets_its_own():
    # The whole fight would be named after the Mid Boss, which gave more points than the Walker.
    p = steps((0, 0.50), (222, 0.55), (227, 0.60), (236, 0.70))
    made = rows(p, events=(210, 230), changes={**killed(220), 235: {"walkers_0": 1}}, mid_bosses=boss(220))
    swings = detect_cards(made, CONFIG, lambda swing: "Mid Boss" if swing.start_s <= 220 else cause(swing))

    assert [(s.end_s, s.before, s.after) for s in swings if s.on_air] == [(231, 0.50, 0.60), (245, 0.60, 0.70)]


def test_a_boss_card_does_not_come_seconds_before_the_walker_that_tells_the_same():
    # The Walker of 225 was worth too little after 10 seconds, so the end of its fight tells it.
    p = steps((0, 0.50), (222, 0.54), (241, 0.60))
    swings = cards(p, events=(240,), changes={**killed(220), 225: {"walkers_0": 1}}, mid_bosses=boss(220))

    assert named(swings) == [(260, "Walker", 0.50, 0.60)]


def test_a_walker_the_other_team_took_in_the_fight_does_not_hide_the_boss():
    p = steps((0, 0.60), (200, 0.48), (222, 0.57))
    swings = cards(p, events=(200, 230), changes={**killed(220), 202: {"walkers_1": 1}}, mid_bosses=boss(220))

    assert named(swings) == [(212, "Walker", 0.60, 0.48), (252, "Mid Boss", 0.48, 0.57)]


@pytest.mark.parametrize(
    ("end", "recap"),
    [
        (0.80, [(400, "Rejuv push", 0.65, 0.80)]),
        (0.70, [(400, "Rejuv push", 0.65, 0.70)]),
        (0.53, [(400, "Rejuv push", 0.65, 0.53)]),
    ],
)
def test_the_recap_counts_from_the_boss_card(end, recap):
    p = steps((0, 0.50), (222, 0.65), (300, end))
    swings = cards(p, stop=450, changes=killed(220), mid_bosses=boss(220, pickups_s=221, window_end_s=400))

    assert named(swings) == [(226, "Mid Boss", 0.50, 0.65), *recap]


def test_the_recap_counts_from_the_boss_card_after_seconds_that_were_not_seen():
    seen = rows(
        steps((0, 0.50), (222, 0.65), (300, 0.70)),
        stop=450,
        changes=killed(220),
        mid_bosses=boss(220, pickups_s=221, window_end_s=400),
    )
    holed = [{"gap_from_s": 310, "gap_to_s": 312} if r["t_s"] == 311 else r for r in seen]

    assert named(detect_cards(holed, CONFIG, cause)) == [(226, "Mid Boss", 0.50, 0.65), (400, "Rejuv push", 0.65, 0.70)]


def test_a_walker_airs_when_the_recap_of_its_second_is_too_small_to():
    # The Walker lost points at first, so the end of its fight tells it, in the second the recap is due.
    p = steps((0, 0.50), (222, 0.65), (385, 0.60), (392, 0.65), (405, 0.71))
    swings = cards(
        p,
        stop=450,
        changes={**killed(220), 390: {"walkers_0": 1}},
        mid_bosses=boss(220, pickups_s=221, window_end_s=400),
    )

    assert named(swings) == [
        (226, "Mid Boss", 0.50, 0.65),
        (410, "Walker", 0.60, 0.71),
        (425, "Rejuv push", 0.65, 0.71),
    ]


@pytest.mark.parametrize("walker_s", [420, 382])
def test_a_recap_that_airs_only_from_the_boss_card_costs_no_walker_its_card(walker_s):
    p = steps((0, 0.50), (222, 0.65), (300, 0.53), (walker_s + 2, 0.45))
    swings = cards(
        p,
        stop=470,
        changes={**killed(220), walker_s: {"walkers_1": 1}},
        mid_bosses=boss(220, pickups_s=221, window_end_s=400),
    )

    assert (walker_s + 10, "Walker", 0.53, 0.45) in named(swings)


def test_a_recap_that_airs_only_from_the_boss_card_does_not_stand_for_the_walker_of_its_second():
    p = steps((0, 0.50), (222, 0.65), (300, 0.60), (392, 0.56), (405, 0.45))
    swings = cards(
        p,
        stop=450,
        changes={**killed(220), 390: {"walkers_1": 1}},
        mid_bosses=boss(220, pickups_s=221, window_end_s=400),
    )

    assert named(swings) == [
        (226, "Mid Boss", 0.50, 0.65),
        (410, "Walker", 0.60, 0.45),
        (425, "Rejuv push", 0.65, 0.45),
    ]


def test_a_comeback_goes_before_a_recap_that_airs_only_from_the_boss_card():
    p = steps((0, 0.50), (222, 0.70), (300, 0.75), (390, 0.52))
    swings = cards(
        p, stop=450, events=(390,), changes=killed(220), mid_bosses=boss(220, pickups_s=221, window_end_s=400)
    )

    assert named(swings) == [
        (226, "Mid Boss", 0.50, 0.70),
        (410, "Comeback", 0.75, 0.52),
        (425, "Rejuv push", 0.70, 0.52),
    ]


# The recap of every Rejuvenator buff


BUFF = {"changes": killed(220), "mid_bosses": boss(220, pickups_s=221, window_end_s=400)}


@pytest.mark.parametrize("team", [0, 1])
@pytest.mark.parametrize("end", [0.50, 0.52, 0.44])
def test_a_recap_airs_even_when_nothing_changed_or_the_other_team_gained(end, team):
    p = steps((0, flip(0.50, team)), (300, flip(end, team)))
    match = {"changes": killed(220, team), "mid_bosses": boss(220, team, pickups_s=221, window_end_s=400)}
    [swing] = cards(p, stop=450, **match)
    message = swing_message(swing, MODEL, CONFIG, ("Leviathan", "Cloud9"))

    assert (swing.end_s, swing.on_air, swing.trigger, swing.before, swing.after) == (
        400,
        True,
        "Rejuv push",
        flip(0.50, team),
        flip(end, team),
    )
    assert (message["card"]["header"], message["card"]["header_team"], message["flat"]) == (
        "Rejuvenator Buff Recap",
        team,
        end != 0.44,
    )


@pytest.mark.parametrize("end", [0.56, 0.62])
def test_a_recap_shows_no_change_when_the_pre_game_edge_hid_it(end):
    # The game moved towards Amber while the % on screen went down with the fading edge.
    made = [
        {**r, "p_shown": 0.70 if r["t_s"] < 300 else 0.68} for r in rows(steps((0, 0.50), (300, end)), stop=450, **BUFF)
    ]
    [swing] = detect_cards(made, CONFIG, cause)

    assert swing.on_air and swing_message(swing, MODEL, CONFIG, DEFAULT_NAMES)["flat"] is True


@pytest.mark.parametrize(("second_walker", "recap_s"), [({}, 410), ({408: {"walkers_0": 1}}, 418)])
def test_a_late_recap_waits_15_seconds_and_for_a_walker_about_to_be_decided(second_walker, recap_s):
    p = steps((0, 0.50), (386, 0.60))
    swings = cards(
        p,
        stop=450,
        changes={**BUFF["changes"], 385: {"walkers_0": 1}, **second_walker},
        mid_bosses=boss(220, pickups_s=221, window_end_s=390),
    )

    assert named(swings) == [(395, "Walker", 0.50, 0.60), (recap_s, "Rejuv push", 0.50, 0.60)]


def test_a_late_recap_leaves_a_rift_its_card_first():
    p = steps((0, 0.62), (300, 0.54), (396, 0.66))
    swings = cards(p, stop=450, rifts=rift(395, 0), **BUFF)

    assert named(swings) == [(405, "Rift", 0.54, 0.66), (420, "Rejuv push", 0.62, 0.66)]


def test_no_card_waits_for_a_late_recap():
    p = steps((0, 0.50), (402, 0.65), (430, 0.75))
    swings = cards(
        p,
        stop=470,
        changes={**BUFF["changes"], **both_died(1, 402), 428: {"walkers_0": 1}},
        mid_bosses=BUFF["mid_bosses"],
    )

    assert named(swings) == [
        (400, "Rejuv push", 0.50, 0.50),
        (422, "Wins the fight", 0.50, 0.65),
        (438, "Walker", 0.65, 0.75),
    ]


def test_a_recap_still_waiting_when_the_game_ends_stays_on_the_panel():
    made = rows(
        steps((0, 0.50), (380, 0.62)),
        stop=404,
        changes={**BUFF["changes"], 380: {"walkers_0": 1}},
        mid_bosses=boss(220, pickups_s=221, window_end_s=392),
    )
    swings = detect_cards([*made, {"end": True, "winner": 0}], CONFIG, cause)

    assert named(swings) == [(390, "Walker", 0.50, 0.62)]
    assert [(s.trigger, s.held) for s in swings if not s.on_air] == [("Rejuv push", "cooldown")]


WAITING = {
    "changes": {**BUFF["changes"], 380: {"walkers_0": 1}},
    "mid_bosses": boss(220, pickups_s=221, window_end_s=392),
}  # a Walker card at 390, the recap at 405


@pytest.mark.parametrize("what", ["a hole", "a player's rating known late", "a lost feed"])
def test_a_waiting_recap_is_not_counted_over_seconds_that_say_nothing_of_the_buff(what):
    made = rows(steps((0, 0.50), (380, 0.62), (402, 0.80)), stop=600, **WAITING)
    if what == "a hole":
        made = (
            [r for r in made if r["t_s"] < 402]
            + [{"gap_from_s": 402, "gap_to_s": 520}]
            + [r for r in made if r["t_s"] > 520]
        )
    elif what == "a lost feed":
        made = [r for r in made if r["t_s"] < 402] + [{"end": True, "error": "live feed lost"}]
    else:
        made = [{**r, "night_shift": {"edge": 0.3 if r["t_s"] < 402 else 0.6}} for r in made]
    swings = detect_cards(made, CONFIG, cause)

    assert named(swings) == [(390, "Walker", 0.50, 0.62)]
    assert [(s.trigger, s.end_s, s.after, s.held) for s in swings if not s.on_air] == [
        ("Rejuv push", 400, 0.62, "cooldown")
    ]


def test_a_late_recap_has_every_second_up_to_its_own():
    recap = cards(steps((0, 0.50), (380, 0.62)), stop=450, **WAITING)[-1]

    assert (recap.trigger, recap.end_s) == ("Rejuv push", 405)
    assert [r["t_s"] for r in recap.rows] == list(range(recap.start_s - 1, 406))


def test_a_late_recap_does_not_wait_for_a_mid_boss_whose_card_comes_later():
    def bosses(t: int) -> list[dict]:
        return [*WAITING["mid_bosses"](t), *boss(402, pickups_s=417, window_end_s=580)(t)]

    changes = {**WAITING["changes"], 402: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}}
    swings = cards(steps((0, 0.50), (380, 0.62), (402, 0.75)), stop=470, changes=changes, mid_bosses=bosses)

    assert [(s.end_s, cause(s)) for s in swings if s.on_air] == [
        (390, "Walker"),
        (405, "Rejuv push"),
        (430, "Mid Boss"),
    ]


def test_a_recap_that_does_not_air_makes_no_card_wait():
    p = steps((0, 0.50), (222, 0.65), (300, 0.70), (412, 0.82))
    changes = {**killed(220), 410: {"walkers_0": 1}}
    swings = cards(p, stop=450, changes=changes, mid_bosses=boss(220, pickups_s=221, window_end_s=400))

    assert (420, "Walker", 0.70, 0.82) in named(swings)


# A big fight


@pytest.mark.parametrize("team", [0, 1])
def test_a_big_fight_airs_under_the_name_of_the_team_that_won_it(team):
    p = steps((0, flip(0.60, team)), (200, flip(0.73, team)))
    [swing] = cards(p, changes=both_died(1 - team, 200))
    card = swing_message(swing, MODEL, CONFIG, ("Leviathan", "Cloud9"))["card"]

    assert (swing.end_s, swing.on_air, swing.held) == (220, True, None)
    assert (card["cause"], card["header"], card["header_team"], card["team"]) == (
        "Wins the fight",
        "Wins the Fight",
        team,
        team,
    )
    assert card["lines"][1] == ("Leviathan", "Cloud9")[team] + " wins the fight"


def test_a_smaller_fight_stays_on_the_panel():
    [swing] = cards(steps((0, 0.60), (200, 0.71)), changes=both_died(1, 200))

    assert (swing.on_air, swing.held) == (False, "no objective")


@pytest.mark.parametrize("team", [0, 1])
@pytest.mark.parametrize("lost", [(), (205, 206)])
def test_one_player_caught_is_not_a_fight_won(team, lost):
    """Match 160014645, 24:38: one kill, then souls, for 13 points. The team's own deaths do not count."""
    p = steps((0, flip(0.60, team)), (200, flip(0.68, team)), (210, flip(0.73, team)))
    [swing] = cards(p, changes={**died(1 - team, 200), **died(team, *lost)})

    assert (swing.on_air, swing.held) == (False, "no objective")


def test_an_objective_after_one_player_caught_tells_the_kill_too():
    """The Walker counts from before the kill, which had no card."""
    p = steps((0, 0.34), (200, 0.47), (230, 0.62))
    swings = cards(p, changes={**died(1, 200), 230: {"walkers_0": 1}})

    assert named(swings) == [(240, "Walker", 0.34, 0.62)]


def test_one_kill_is_enough_to_take_the_lead():
    assert named(cards(steps((0, 0.42), (200, 0.55)), changes=died(1, 200))) == [(220, "Takes the lead", 0.42, 0.55)]


def test_a_fight_the_shown_percent_hardly_moved_in_gets_no_card():
    made = [
        {**r, "p_shown": 0.60 + (0.09 if r["t_s"] >= 200 else 0)}
        for r in rows(steps((0, 0.60), (200, 0.75)), events=(200,))
    ]

    assert [s.on_air for s in detect_cards(made, CONFIG, cause)] == [False]


@pytest.mark.parametrize(
    ("config", "more"),
    [
        (replace(CONFIG, lanes_end_cap_s=840), {}),
        (CONFIG, {"mid_bosses": buff(150, 390)}),
        (CONFIG, {"rifts": rift(210, None)}),
    ],
)
def test_no_fight_or_comeback_airs_before_the_end_of_lanes_or_during_a_buff_or_a_rift(config, more):
    match = {"events": (200,), "stop": 225}  # the rift's own card comes at 230

    assert named(cards(steps((0, 0.20), (200, 0.45)), config, **match, **more)) == []
    assert named(cards(steps((0, 0.20), (200, 0.45)), **match)) == [(220, "Comeback", 0.20, 0.45)]


def test_a_fight_told_by_its_card_is_not_listed_as_held_too():
    p = steps((0, 0.33), (200, 0.44), (260, 0.53))

    assert [(s.end_s, s.held, s.lead) for s in cards(p, events=(200, 260))] == [
        (220, "no objective", False),
        (280, None, True),
    ]


# A base defense


def died(team: int, *at_s: int) -> dict[int, dict[str, int]]:
    return {t: {f"heroes_alive_{team}": -1} for t in at_s}


def siege(
    team: int,
    fell_s: int = 200,
    building: str = "shrines",
    lost: tuple[int, ...] = (),
    killed_s: tuple[int, ...] = (215, 220, 225),
) -> dict:
    """The other team takes a building of `team`'s base, then three of its heroes die."""
    return {fell_s: {f"{building}_{1 - team}": 1}, **died(1 - team, *killed_s), **died(team, *lost)}


HELD = ((0, 0.12), (200, 0.06), (215, 0.10), (225, 0.20))  # the chance of the team that holds


def held_base(jumps=HELD, team: int = 0, stop: int = 400, more: dict | None = None, **changes) -> list[Swing]:
    p = steps(*[(at, flip(value, team)) for at, value in jumps])
    return cards(p, stop=stop, changes=siege(team, **changes), **(more or {}))


@pytest.mark.parametrize("team", [0, 1])
@pytest.mark.parametrize("building", ["shrines", "barrack_bosses", "patrons"])
def test_a_team_that_kills_the_attackers_in_its_base_holds_it(team, building):
    [card] = [s for s in held_base(team=team, building=building) if s.on_air and s.trigger != "Patron"]
    told = swing_message(card, MODEL, CONFIG, ("Leviathan", "Cloud9"))["card"]

    assert (card.end_s, card.before, card.after) == (235, flip(0.06, team), flip(0.20, team))
    assert (told["cause"], told["header"], told["header_team"], told["team"]) == (
        "Holds the base",
        "Holds the Base",
        team,
        team,
    )
    assert told["lines"][1] == ("Leviathan", "Cloud9")[team] + " holds the base"


@pytest.mark.parametrize(
    "what",
    [
        {"killed_s": (215, 220)},
        {"lost": (218, 222)},  # three for two
        {"lost": (203, 205)},  # the same, the defenders first
        {"building": "walkers"},
        {"killed_s": (246, 247, 248)},  # the attackers died too long after it
        {"killed_s": (205, 230, 266)},  # not one fight
        {"jumps": ((0, 0.34), (200, 0.28), (225, 0.36))},  # not nearly beaten
        {"jumps": ((0, 0.32), (200, 0.26), (225, 0.36))},  # the least not nearly beaten
        {"jumps": ((0, 0.34), (200, 0.28), (218, 0.10), (222, 0.33))},  # under 25% for 4 seconds only
        {"jumps": ((0, 0.12), (200, 0.06), (225, 0.08))},  # nothing gained
    ],
)
def test_less_than_that_is_no_base_defense(what):
    assert "Holds the base" not in [s.trigger for s in held_base(**what)]


@pytest.mark.parametrize(
    "what",
    [
        {"killed_s": (245, 246, 247)},  # 45 seconds after the building
        {"killed_s": (205, 230, 265)},  # 60 seconds from first to last
        {"lost": (195, 198)},  # they died before the building fell
        {"jumps": ((0, 0.31), (200, 0.25), (225, 0.28))},  # 25%, and 3 points
    ],
)
def test_just_enough_is_a_base_defense(what):
    assert "Holds the base" in [s.trigger for s in held_base(**what)]


@pytest.mark.parametrize("second_s", [212, 217, 222])
def test_a_second_building_that_falls_does_not_hide_the_defense(second_s):
    changes = {**siege(0, killed_s=(205, 210, 215)), second_s: {"barrack_bosses_1": 1}}

    assert [s.start_s for s in cards(steps(*HELD), changes=changes) if s.trigger == "Holds the base"] == [215]


def test_a_defense_counts_from_the_building_it_answers():
    """Three for three after the first building, then three for none after the second."""
    changes = {**siege(0, fell_s=170, killed_s=(214, 216, 218)), **died(0, 172, 174, 176), 200: {"barrack_bosses_1": 1}}

    assert [
        s.end_s
        for s in cards(steps((0, 0.12), (200, 0.06), (215, 0.20)), changes=changes)
        if s.trigger == "Holds the base"
    ] == [228]


def test_a_death_in_the_second_of_a_respawn_counts():
    changes = siege(0, killed_s=(215, 220))  # at 225 one attacker dies as another comes back

    assert [
        s.end_s for s in cards(steps(*HELD), events=(215, 220, 225), changes=changes) if s.trigger == "Holds the base"
    ] == [235]


def test_a_kill_seen_a_second_after_the_death_is_not_a_second_one():
    swings = cards(steps(*HELD), events=(216, 221), changes=siege(0, killed_s=(215, 220)))

    assert "Holds the base" not in [s.trigger for s in swings]


def test_a_defender_who_died_long_before_the_last_attacker_counts():
    assert "Holds the base" not in [s.trigger for s in held_base(lost=(201, 202), killed_s=(245, 255, 265))]


def test_a_hero_who_dies_later_keeps_the_card_waiting():
    assert [s.end_s for s in held_base(killed_s=(215, 220, 225, 233)) if s.on_air] == [243]


def test_a_defense_that_takes_the_lead_says_so_once():
    swings = held_base(((0, 0.24), (200, 0.18), (225, 0.60)))

    assert named(swings) == [(235, "Takes the lead", 0.18, 0.60)]
    assert [(s.end_s, s.start_s, s.held) for s in swings if not s.on_air] == [(245, 236, TOLD_DEFENSE)]


def test_a_defense_is_not_told_again_as_a_fight_or_a_comeback():
    assert named(held_base(((0, 0.12), (200, 0.06), (225, 0.38)))) == [(235, "Holds the base", 0.06, 0.38)]


@pytest.mark.parametrize("team", [0, 1])
@pytest.mark.parametrize(
    ("fight_s", "then", "next_card"),
    [
        (238, 0.36, (258, "Wins the fight", 0.20, 0.36)),  # not from 12%, before the defense
        (238, 0.31, None),  # 19 points from 12%, but 11 from the defense
        (238, 0.02, (258, "Shrine", 0.12, 0.02)),  # the card of what the attackers took stays as it is
        (238, 0.55, (258, "Takes the lead", 0.20, 0.55)),
        (252, 0.36, (272, "Wins the fight", 0.20, 0.36)),  # a fight of its own, less than 40 seconds later
    ],
)
def test_a_fight_that_goes_on_after_a_defense_counts_from_it(fight_s, then, next_card, team):
    made = steps(*[(at, flip(value, team)) for at, value in (*HELD, (fight_s, then))])
    changes = {**siege(team), **both_died(1 - team, fight_s)}
    expected = [(235, "Holds the base", 0.06, 0.20), *([next_card] if next_card else [])]
    swings = cards(made, changes=changes)

    assert named(swings) == [(at, name, flip(before, team), flip(after, team)) for at, name, before, after in expected]
    assert len({(s.end_s, s.trigger) for s in swings}) == len(swings)


@pytest.mark.parametrize(("low", "airs"), [(0.45, True), (0.46, False)])
def test_the_lead_right_after_a_defense_needs_10_points_of_its_own(low, airs):
    swings = held_base(((0, 0.12), (200, 0.06), (225, low), (237, 0.55)))

    assert named(swings) == [
        (235, "Holds the base", 0.06, low),
        *([(245, "Takes the lead", low, 0.55)] if airs else []),
    ]


def test_a_lead_held_back_after_a_defense_makes_no_walker_wait():
    p = steps((0, 0.24), (200, 0.18), (225, 0.60), (262, 0.75))
    swings = cards(p, changes={**siege(0), 262: {"walkers_0": 1}})

    assert named(swings) == [(235, "Takes the lead", 0.18, 0.60), (272, "Walker", 0.60, 0.75)]


def test_what_a_team_gains_once_a_defense_put_it_ahead_is_a_big_fight():
    p = steps((0, 0.12), (200, 0.06), (225, 0.52), (237, 0.66))
    swings = cards(p, changes={**siege(0), **both_died(1, 237)})

    assert named(swings) == [(235, "Takes the lead", 0.06, 0.52), (257, "Wins the fight", 0.52, 0.66)]


@pytest.mark.parametrize("team", [0, 1])
@pytest.mark.parametrize(
    ("jumps", "expected"),
    [
        (
            ((0, 0.30), (200, 0.06), (225, 0.20), (238, 0.36)),
            [(235, "Holds the base", 0.06, 0.20), (258, "Wins the fight", 0.20, 0.36)],
        ),
        (
            ((0, 0.47), (200, 0.06), (225, 0.40), (238, 0.51)),
            [(235, "Holds the base", 0.06, 0.40), (258, "Takes the lead", 0.40, 0.51)],
        ),
        (((0, 0.30), (200, 0.06), (225, 0.20), (238, 0.31)), [(235, "Holds the base", 0.06, 0.20)]),
        (
            ((0, 0.40), (200, 0.06), (225, 0.40), (238, 0.54)),
            [(235, "Holds the base", 0.06, 0.40), (258, "Takes the lead", 0.40, 0.54)],
        ),
    ],
)
def test_points_lost_before_a_defense_do_not_hide_those_gained_after_it(jumps, expected, team):
    changes = {**siege(team, building="barrack_bosses"), **both_died(1 - team, 238)}
    swings = cards(steps(*[(at, flip(value, team)) for at, value in jumps]), changes=changes)

    assert named(swings) == [(at, name, flip(before, team), flip(after, team)) for at, name, before, after in expected]


def test_a_fight_that_moved_nothing_since_the_defense_is_not_listed():
    swings = held_base(((0, 0.20), (200, 0.06), (225, 0.20)), building="barrack_bosses")

    assert [s.end_s for s in swings] == [235]


def test_a_small_fight_of_its_own_does_not_count_from_a_defense_before_it():
    p = steps(*HELD, (280, 0.31), (300, 0.36))

    assert named(cards(p, changes={**siege(0), 300: {"heroes_alive_1": -1}})) == [(235, "Holds the base", 0.06, 0.20)]


def test_what_is_left_after_a_defense_waits_for_the_recap_of_a_buff():
    changes = {**siege(0, building="barrack_bosses"), 238: {"heroes_alive_0": -1}}
    swings = cards(steps((0, 0.30), (200, 0.06), (225, 0.20), (238, 0.36)), changes=changes, mid_bosses=buff(150, 390))

    assert [s.end_s for s in swings if s.on_air and s.trigger is None or s.trigger == "Wins the fight"] == []


def test_a_big_fight_made_from_a_held_lead_makes_no_walker_wait():
    p = steps((0, 0.12), (200, 0.06), (225, 0.52), (237, 0.66), (262, 0.80))
    swings = cards(p, changes={**siege(0), **both_died(1, 237), 262: {"walkers_0": 1}})

    assert named(swings)[1:] == [(257, "Wins the fight", 0.52, 0.66), (272, "Walker", 0.66, 0.80)]


def test_the_lead_after_a_mid_boss_card_counts_from_the_defense_too():
    changes = {**killed(170), **siege(0, fell_s=208, building="barrack_bosses", killed_s=(212, 214, 216))}
    p = steps((0, 0.30), (165, 0.10), (171, 0.20), (208, 0.12), (216, 0.45), (231, 0.52))
    swings = cards(p, events=(165, 185, 200), changes=changes, mid_bosses=boss(170))

    assert "Mid Boss" in [name for _, name, *_ in named(swings)]
    assert "Takes the lead" not in [name for _, name, *_ in named(swings)]


def test_a_patron_taken_after_a_defense_keeps_its_own_card():
    swings = cards(steps(*HELD, (236, 0.60)), changes={**siege(0), 244: {"patrons_0": 1}})

    assert [(s.end_s, s.trigger, s.before) for s in swings if s.on_air] == [
        (235, "Holds the base", 0.06),
        (244, "Patron", 0.20),
    ]


def test_a_fight_held_for_the_recap_of_a_buff_still_says_so_after_a_defense():
    swings = held_base(more={"mid_bosses": buff(150, 390)})

    assert [(s.end_s, s.held) for s in swings if cause(s) == "Team fight"] == [(245, "in Rejuv push")]


def test_a_lead_held_for_less_than_5_seconds_after_a_defense_does_not_air():
    assert named(held_base(((0, 0.12), (200, 0.06), (225, 0.40), (242, 0.55)))) == [(235, "Holds the base", 0.06, 0.40)]


def test_a_small_defense_does_not_cost_a_bigger_fight_its_card():
    swings = cards(steps((0, 0.12), (200, 0.06), (225, 0.10), (248, 0.26)), changes={**siege(0), **both_died(1, 248)})

    assert named(swings) == [(235, "Holds the base", 0.06, 0.10), (268, "Wins the fight", 0.10, 0.26)]


@pytest.mark.parametrize("end", [0.30, 0.25])
def test_a_walker_of_the_same_fight_counts_from_the_defense_and_is_never_lost(end):
    changes = {**siege(0), 230: {"walkers_0": 1}}
    [_, walker] = named(cards(steps(*HELD, (238, end)), changes={**changes, 240: {"walkers_0": 1}}))

    assert walker == (250, "Walker", 0.20, end)


def test_a_walker_tells_no_fight_the_defense_told():
    """The fight just before a Walker is told with it: here only what came after the defense."""
    swings = cards(
        steps(*HELD, (240, 0.30), (270, 0.40)), changes={**siege(0), 240: {"heroes_alive_1": -1}, 270: {"walkers_0": 1}}
    )

    assert named(swings) == [(235, "Holds the base", 0.06, 0.20), (280, "Walker", 0.20, 0.40)]


def test_a_defense_counts_from_a_late_recap():
    jumps = ((0, 0.12), (200, 0.06), (212, 0.10), (228, 0.20))

    assert named(held_base(jumps, killed_s=(224, 226, 228), more={"mid_bosses": buff(150, 205)})) == [
        (220, "Rejuv push", 0.12, 0.10),
        (238, "Holds the base", 0.10, 0.20),
    ]


def test_a_defense_waits_15_seconds_after_a_card_and_counts_from_it():
    jumps = ((0, 0.40), (200, 0.12), (212, 0.10), (222, 0.24))

    assert named(held_base(jumps, killed_s=(212, 214, 216))) == [
        (210, "Shrine", 0.40, 0.12),
        (226, "Holds the base", 0.10, 0.24),
    ]


def test_a_defense_counts_from_what_the_card_before_it_said():
    jumps = ((0, 0.40), (200, 0.06), (206, 0.12), (222, 0.24))

    assert named(held_base(jumps)) == [(210, "Shrine", 0.40, 0.12), (235, "Holds the base", 0.12, 0.24)]


def test_what_follows_a_defense_counts_from_its_card():
    comeback = cards(steps(*HELD, (240, 0.45)), events=(240,), changes=siege(0))
    walker = cards(steps(*HELD, (262, 0.35)), changes={**siege(0), 262: {"walkers_0": 1}})

    assert named(comeback) == [(235, "Holds the base", 0.06, 0.20), (260, "Comeback", 0.20, 0.45)]
    assert named(walker) == [(235, "Holds the base", 0.06, 0.20), (272, "Walker", 0.20, 0.35)]


def test_a_defense_airs_during_a_buff():
    assert named(held_base(more={"mid_bosses": buff(150, 390)}))[0] == (235, "Holds the base", 0.06, 0.20)


def test_a_mid_boss_does_not_wait_for_a_defense():
    changes = {**siege(0), 236: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}}
    swings = cards(steps((0, 0.20), (200, 0.06), (225, 0.20), (236, 0.26)), changes=changes, mid_bosses=boss(236))

    assert named(swings) == [
        (210, "Shrine", 0.20, 0.06),
        (235, "Holds the base", 0.06, 0.20),
        (266, "Mid Boss", 0.20, 0.26),
    ]


def test_a_second_defense_needs_another_building():
    again = died(1, 240, 243, 246)
    jumps = (*HELD, (246, 0.33))

    assert [s.end_s for s in cards(steps(*jumps), changes={**siege(0), **again}) if s.trigger == "Holds the base"] == [
        235
    ]
    assert [
        s.end_s
        for s in cards(steps(*jumps), changes={**siege(0), **again, 238: {"barrack_bosses_1": 1}})
        if s.trigger == "Holds the base"
    ] == [235, 256]


def test_no_defense_is_told_over_seconds_that_were_not_seen():
    made = rows(steps(*HELD), changes=siege(0))
    holed = [{"gap_from_s": 210, "gap_to_s": 212} if r["t_s"] == 210 else r for r in made]

    assert "Holds the base" not in [s.trigger for s in detect_cards(holed, CONFIG, cause)]


@pytest.mark.parametrize(("gap_s", "at_s"), [(40, [250]), (50, [])])
def test_a_defense_that_waited_too_long_is_not_told(gap_s, at_s):
    swings = cards(steps((0, 0.40), (200, 0.12), (225, 0.24)), replace(CONFIG, recap_gap_s=gap_s), changes=siege(0))

    assert named(swings)[0] == (210, "Shrine", 0.40, 0.12)
    assert [s.end_s for s in swings if s.trigger == "Holds the base"] == at_s


# A comeback


def test_a_comeback_over_two_fights_is_one_card():
    p = steps((0, 0.20), (200, 0.29), (260, 0.42))
    swings = cards(p, events=(200, 260))

    assert named(swings) == [(280, "Comeback", 0.20, 0.42)]
    assert (
        swings[-1].team == 0 and swing_message(swings[-1], MODEL, CONFIG, DEFAULT_NAMES)["card"]["header"] == "Comeback"
    )


def test_a_comeback_that_ends_ahead_takes_the_lead():
    assert named(cards(steps((0, 0.33), (200, 0.44), (260, 0.53)), events=(200, 260))) == [
        (280, "Takes the lead", 0.33, 0.53)
    ]


@pytest.mark.parametrize(
    ("low", "card"), [(0.44, ("Takes the lead", 0.44, 0.64)), (0.46, ("Wins the fight", 0.54, 0.66))]
)
def test_a_team_at_45_percent_or_more_was_not_behind_enough_for_a_comeback(low, card):
    p = steps((0, low), (200, low + 0.08), (250, low + 0.20))

    assert named(cards(p, events=(200,), changes=both_died(1, 250))) == [(270, *card)]


def test_a_drop_of_two_seconds_is_not_the_low_point():
    p = lambda t: 0.15 if t in (190, 191) else 0.30 if t < 200 else 0.41

    assert named(cards(p, events=(200,))) == []


def test_a_climb_counts_from_the_last_card_and_150_seconds_back_at_most():
    slow = steps((0, 0.20), (150, 0.29), (330, 0.41))
    assert "Comeback" not in [name for _, name, *_ in named(cards(slow, events=(150, 330)))]

    told = steps((0, 0.15), (200, 0.28), (260, 0.36))  # a Walker's card told the first 13 points
    assert named(cards(told, events=(260,), changes={200: {"walkers_0": 1}})) == [(210, "Walker", 0.15, 0.28)]


@pytest.mark.parametrize("next_fight", [(), (244,)])
def test_a_comeback_that_ends_too_soon_after_a_card_airs_when_the_wait_is_over(next_fight):
    # The Shrine of 200 gets its card at 210; the other team then wins the fight, which is quiet at 239.
    p = steps((0, 0.50), (200, 0.35), (215, 0.80))
    swings = cards(p, events=(219, *next_fight), changes={200: {"shrines_1": 1}})

    assert named(swings) == [(210, "Shrine", 0.50, 0.35), (250, "Takes the lead", 0.35, 0.80)]


def test_a_comeback_counts_from_what_the_last_card_said():
    p = steps((0, 0.50), (200, 0.35), (213, 0.50), (222, 0.62))  # at 35% for 3 seconds only after the card
    swings = cards(p, events=(219, 222), changes={200: {"shrines_1": 1}})

    assert named(swings)[-1] == (250, "Takes the lead", 0.35, 0.62)


def test_a_comeback_is_not_told_while_another_fight_moves_the_odds():
    p = steps((0, 0.50), (200, 0.35), (215, 0.80), (244, 0.60))
    swings = cards(p, events=(219, 244), changes={200: {"shrines_1": 1}})

    assert 250 not in [s.end_s for s in swings]


@pytest.mark.parametrize("team", [0, 1])
@pytest.mark.parametrize(
    ("jumps", "expected"),
    [
        (((0, 0.15), (160, 0.29), (212, 0.58)), ("Takes the lead", 0.15, 0.58)),  # match 159751302
        (((0, 0.15), (160, 0.29), (212, 0.40)), ("Comeback", 0.15, 0.40)),
        (((0, 0.46), (212, 0.58)), ("Takes the lead", 0.46, 0.58)),  # not behind enough for a comeback
        (((0, 0.15), (212, 0.29)), ("Rift", 0.15, 0.29)),
        (((0, 0.60), (212, 0.72)), ("Rift", 0.60, 0.72)),
    ],
)
def test_a_comeback_or_a_lead_names_the_card_of_its_rift(jumps, expected, team):
    p = steps(*[(at, flip(value, team)) for at, value in jumps])
    swings = cards(p, events=(200, 210), rifts=rift(210, team))
    name, before, after = expected

    assert named(swings) == [(220, name, flip(before, team), flip(after, team))]
    assert swing_message(swings[-1], MODEL, CONFIG, DEFAULT_NAMES)["card"]["credit"] == {
        "team": team,
        "text": "took the rift",
        "pickups": None,
    }


def test_a_comeback_with_a_rift_counts_from_the_last_card():
    p = steps((0, 0.36), (160, 0.26), (252, 0.58))
    swings = cards(p, events=(160, 245), changes={160: {"walkers_1": 1}}, rifts=rift(250, 0))

    assert named(swings) == [(170, "Walker", 0.36, 0.26), (260, "Takes the lead", 0.26, 0.58)]


# No card starts before what the last one told


@pytest.mark.parametrize("team", [0, 1])
def test_a_walker_right_after_a_mid_boss_card_counts_from_it(team):
    p = steps(*[(at, flip(value, team)) for at, value in ((0, 0.52), (200, 0.48), (222, 0.57), (240, 0.61))])
    changes = {**killed(220, team), 240: {f"walkers_{team}": 1}}
    swings = cards(p, events=(200, 210), changes=changes, mid_bosses=boss(220, team))

    assert named(swings) == [
        (226, "Mid Boss", flip(0.48, team), flip(0.57, team)),
        (250, "Walker", flip(0.57, team), flip(0.61, team)),
    ]


def test_a_mid_boss_that_died_just_before_a_card_counts_from_that_card():
    # The fight lasts 2 minutes, so the Walker of the other team is told once the Mid Boss is settled.
    p = steps((0, 0.50), (120, 0.45), (190, 0.38), (226, 0.34), (231, 0.40), (250, 0.55))
    changes = {120: {"walkers_1": 1}, **killed(227)}
    swings = cards(p, events=tuple(range(110, 227, 10)), changes=changes, mid_bosses=boss(227))

    assert named(swings) == [(232, "Walker", 0.50, 0.40), (272, "Mid Boss", 0.40, 0.55)]


def test_a_comeback_counts_from_the_recap_told_meanwhile():
    p = steps((0, 0.50), (222, 0.12), (390, 0.16), (440, 0.36))
    swings = cards(
        p, stop=480, events=(390, 440), changes=killed(220, 1), mid_bosses=boss(220, 1, pickups_s=221, window_end_s=400)
    )

    assert named(swings)[-2:] == [(410, "Rejuv push", 0.12, 0.16), (460, "Comeback", 0.16, 0.36)]


# Beside the other cards


def test_an_added_card_waits_40_seconds_after_any_card():
    p = steps((0, 0.70), (200, 0.80), (222, 0.93))
    swings = cards(p, events=(222,), changes={200: {"walkers_0": 1}})

    assert named(swings) == [(210, "Walker", 0.70, 0.80)]


def test_a_walker_right_after_an_added_card_is_not_held_back():
    p = steps((0, 0.60), (200, 0.73), (225, 0.85))
    swings = cards(p, changes={**both_died(1, 200), 225: {"walkers_0": 1}})

    assert named(swings) == [(220, "Wins the fight", 0.60, 0.73), (235, "Walker", 0.73, 0.85)]


def test_an_objective_tells_the_untold_fight_just_before_it_too():
    p = steps((0, 0.31), (200, 0.42), (232, 0.59))
    swings = cards(p, events=(200,), changes={230: {"walkers_0": 1}})

    assert named(swings) == [(240, "Walker", 0.31, 0.59)]
    assert swings[-1].start_s == 200 and swings[-1].rows[0]["t_s"] == 199


def test_a_card_that_would_change_its_name_with_the_fight_before_it_stays_as_it_is():
    # Alone the Guardian gave the most points; with the kills before it, the fight would.
    made = rows(steps((0, 0.31), (200, 0.42), (232, 0.59)), events=(200,), changes={230: {"guardians_0": 1}})
    swings = detect_cards(made, CONFIG, lambda swing: "Guardian" if swing.start_s == 230 else "Team fight")

    assert [(s.end_s, s.before, s.after) for s in swings if s.on_air] == [(250, 0.42, 0.59)]


@pytest.mark.parametrize(("first", "walker_s"), [(0.51, 230), (0.31, 262)])
def test_a_fight_the_other_way_or_long_before_is_left_out(first, walker_s):
    p = steps((0, first), (200, 0.42), (walker_s, 0.59))
    swings = cards(p, events=(200,), changes={walker_s: {"walkers_0": 1}})

    assert named(swings)[-1] == (walker_s + 10, "Walker", 0.42, 0.59)


@pytest.mark.parametrize(("dip", "before"), [(0.42, 0.42), (0.57, 0.55)])
def test_the_fight_before_is_told_too_only_if_the_change_gets_no_smaller(dip, before):
    # Between the two fights the odds fell with no event. From 55% the card would name the wrong team.
    p = steps((0, 0.55), (200, 0.65), (225, dip), (232, dip + 0.12))
    swings = cards(p, events=(200,), changes={230: {"walkers_0": 1}})

    assert named(swings) == [(240, "Walker", before, round(dip + 0.12, 2))]


def test_a_team_that_just_lost_a_fight_makes_no_comeback():
    p = steps((0, 0.35), (200, 0.20), (225, 0.70), (250, 0.57))
    swings = cards(p, events=(225, 250), changes={200: {"walkers_1": 1}})

    assert (270, "Takes the lead", 0.20, 0.57) not in named(swings)
    assert [(s.before, s.after) for s in swings if s.end_s == 270] == [(0.70, 0.57)]


def test_nothing_is_measured_across_seconds_that_were_not_seen():
    seen = rows(steps((0, 0.20), (200, 0.29), (260, 0.42)), events=(200, 260))
    holed = [{"gap_from_s": 240, "gap_to_s": 242} if r["t_s"] == 241 else r for r in seen]

    assert "Comeback" not in [name for _, name, *_ in named(detect_cards(holed, CONFIG, cause))]


@pytest.mark.parametrize("seed", range(40))
def test_no_card_of_an_objective_is_lost_later_or_renamed(seed):
    """Made-up matches with a kill or an objective every few seconds, where the odds jump about."""
    rng = random.Random(seed)
    jumps, events, changes, bosses, p, t = [(0, 0.5)], [], {}, [], 0.5, 130
    while t < 1100:
        p = min(0.95, max(0.05, p + rng.uniform(-0.16, 0.16)))
        jumps.append((t + rng.randint(0, 8), p))
        what, team = (
            rng.choice(["kill", "kill", "kill", "walkers", "shrines", "barrack_bosses", "boss"]),
            rng.randint(0, 1),
        )
        if what == "kill":
            events.append(t)
        elif what == "boss" and (not bosses or t > bosses[-1][0] + 200):
            bosses.append((t, team))
            changes[t] = {f"mid_boss_kills_{team}": 1, f"mid_boss_claims_{team}": 1}
        elif what != "boss":
            changes[t] = {f"{what}_{team}": 1}
        if rng.random() < 0.5:
            for at_s in (t + 1, t + 2, t + 3):  # three die, and are back 30 s later
                changes[at_s] = {f"heroes_alive_{1 - team}": -1}
                changes[at_s + 30] = {**changes.get(at_s + 30, {}), f"heroes_alive_{1 - team}": 1}
        t += rng.choice([4, 9, 15, 25, 45, 70])
    jumps.sort()
    all_bosses = lambda t: [b for at, team in bosses for b in boss(at, team, window_end_s=at + 150)(t)]
    match = rows(steps(*jumps), events=tuple(events), changes=changes, mid_bosses=all_bosses, stop=1200)

    before, now = detect_swings(match, CONFIG, cause), detect_cards(match, CONFIG, cause)

    assert len({(s.end_s, s.trigger) for s in now}) == len(now)  # each has its own id
    name = lambda s: "lead" if s.lead else cause(s)
    kept = [(s.end_s, name(s)) for s in now if s.on_air]
    for s in before:
        if s.on_air and cause(s) not in ("Mid Boss", "Rejuv push"):  # sooner is fine: fewer recaps make it wait
            assert any(s.start_s <= end_s <= s.end_s and told == name(s) for end_s, told in kept)
