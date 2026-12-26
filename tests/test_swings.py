"""Swing detection on synthetic probability series."""

from dataclasses import replace

import pytest

from deadlock_winprob.swings import SwingConfig, detect_swings, load_config
from swing_fixtures import rows, step

# lanes_end_cap_s=0: the stream is joined after the end of lanes, so nothing is held as laning.
# objective_settle_s=999: every card waits for the end of its fight. The quick ones are in test_quick_cards.py.
CONFIG = SwingConfig(
    threshold_pts=8,
    hold_s=5,
    quiet_s=20,
    cooldown_s=60,
    max_fight_s=120,
    mid_boss_settle_s=20,
    objective_settle_s=999,
    lanes_end_cap_s=0,
)
LANING = replace(CONFIG, lanes_end_cap_s=840)


def on_air(swings):
    return [s for s in swings if s.on_air]


# Threshold


def test_a_fight_that_moves_the_probability_by_the_threshold_fires_once_it_is_over():
    swings = detect_swings(rows(step(0.50, 0.60, 200), events=(200,)), CONFIG)

    assert [(s.start_s, s.end_s, s.before, s.after) for s in swings] == [(200, 220, 0.50, 0.60)]
    assert swings[0].on_air


def test_a_fight_below_the_threshold_does_not_fire():
    assert detect_swings(rows(step(0.50, 0.57, 200), events=(200,)), CONFIG) == []


def test_a_drift_without_any_fight_does_not_fire():
    drift = lambda t: 0.40 + 0.002 * (t - 100)  # 60 points over 300 s, no event

    assert detect_swings(rows(drift), CONFIG) == []


# Hold


def test_a_change_that_reaches_the_threshold_less_than_hold_seconds_before_the_card_does_not_fire():
    p = lambda t: 0.50 if t < 200 else (0.55 if t < 217 else 0.60)  # 10 points only from 217, card at 220

    assert detect_swings(rows(p, events=(200,)), CONFIG) == []


def test_a_change_that_holds_for_the_last_hold_seconds_fires():
    p = lambda t: 0.50 if t < 200 else (0.55 if t < 215 else 0.60)

    assert [s.after for s in detect_swings(rows(p, events=(200,)), CONFIG)] == [0.60]


# Fight merging


def test_events_less_than_quiet_seconds_apart_are_one_fight_and_one_card():
    p = lambda t: 0.50 if t < 200 else (0.58 if t < 210 else (0.45 if t < 225 else 0.65))

    swings = detect_swings(rows(p, events=(200, 210, 225)), CONFIG)

    assert [(s.start_s, s.end_s, s.before, s.after) for s in swings] == [(200, 245, 0.50, 0.65)]


def test_a_fight_that_swings_both_ways_and_ends_even_does_not_fire():
    p = lambda t: 0.50 if t < 200 else (0.65 if t < 210 else 0.52)

    assert detect_swings(rows(p, events=(200, 210)), CONFIG) == []


def test_events_quiet_seconds_apart_are_two_fights():
    p = lambda t: 0.50 if t < 200 else (0.60 if t < 260 else 0.72)

    swings = detect_swings(rows(p, events=(200, 260)), CONFIG)

    assert [(s.start_s, s.end_s) for s in swings] == [(200, 220), (260, 280)]


# Cooldown


def test_a_card_within_the_cooldown_is_held_off_the_overlay_but_kept_for_the_panel():
    p = lambda t: 0.50 if t < 200 else (0.60 if t < 225 else 0.70)

    swings = detect_swings(rows(p, events=(200, 225)), CONFIG)

    assert [(s.end_s, s.on_air, s.held) for s in swings] == [(220, True, None), (245, False, "cooldown")]


def test_a_card_after_the_cooldown_goes_on_air():
    p = lambda t: 0.50 if t < 200 else (0.60 if t < 260 else 0.70)

    swings = detect_swings(rows(p, events=(200, 260)), CONFIG)

    assert [(s.end_s, s.on_air) for s in swings] == [(220, True), (280, True)]


def test_a_held_card_does_not_start_a_new_cooldown():
    p = lambda t: 0.50 if t < 200 else (0.60 if t < 225 else (0.70 if t < 260 else 0.80))

    swings = detect_swings(rows(p, events=(200, 225, 260)), CONFIG)

    assert [(s.end_s, s.on_air) for s in swings] == [(220, True), (245, False), (280, True)]


# Nothing on air before the end of lanes


def test_nothing_goes_on_air_before_the_end_of_lanes_card():
    p = steps((0, 0.50), (300, 0.62), (820, 0.40), (900, 0.60))
    changes = {100: NO_GUARDIANS}

    swings = detect_swings(rows(p, events=(300, 820, 900), changes=changes, stop=1000), LANING)

    assert [(s.end_s, s.trigger, s.on_air, s.held) for s in swings] == [
        (320, None, False, "laning"),
        (840, None, False, "laning"),  # over in the same second as the lanes
        (840, "End of lanes", True, None),
        (920, None, True, None),
    ]


def test_a_stream_joined_after_the_lanes_ended_airs_its_first_fight():
    swings = detect_swings(rows(step(0.50, 0.62, 870), events=(870,), start=850, stop=950), LANING)

    assert [(s.end_s, s.on_air) for s in swings] == [(890, True)]


# Config


def test_every_default_comes_from_the_config_file():
    config = load_config()

    assert config == SwingConfig(
        threshold_pts=8,
        hold_s=5,
        quiet_s=20,
        max_fight_s=120,
        cooldown_s=40,
        mid_boss_settle_s=20,
        objective_settle_s=10,
        lanes_end_guardians=3,
        lanes_end_floor_s=360,
        lanes_end_cap_s=840,
    )


def test_a_higher_threshold_from_the_config_drops_the_card():
    strict = SwingConfig(
        threshold_pts=12,
        hold_s=5,
        quiet_s=20,
        cooldown_s=60,
        max_fight_s=120,
        mid_boss_settle_s=20,
        objective_settle_s=999,
        lanes_end_cap_s=0,
    )

    assert detect_swings(rows(step(0.50, 0.60, 200), events=(200,)), strict) == []


def test_a_fight_does_not_carry_over_a_gap_in_the_stream():
    before = rows(step(0.50, 0.60, 200), events=(200,), stop=205)
    after = rows(lambda t: 0.60, start=230, stop=300)
    gap = {"gap_from_s": 205, "gap_to_s": 230}

    assert detect_swings(before + [gap] + after, CONFIG) == []


# One card per fight, once it is over; a Mid Boss keeps its own.


def steps(*points: tuple[int, float]):
    """P(Team0 wins) that steps to each value at its second."""
    return lambda t: [p for at, p in ((0, points[0][1]), *points) if at <= t][-1]


def test_a_walker_makes_its_card_once_the_fight_is_over():
    swings = detect_swings(rows(steps((0, 0.50), (200, 0.60)), changes={200: {"walkers_0": 1}}), CONFIG)

    assert [(s.end_s, s.trigger, s.before, s.after) for s in swings] == [(220, None, 0.50, 0.60)]


def test_kills_after_a_building_are_in_its_card():
    p = steps((0, 0.50), (200, 0.60), (205, 0.63), (210, 0.66))

    swings = detect_swings(rows(p, events=(205, 210), changes={200: {"walkers_0": 1}}), CONFIG)

    assert [(s.end_s, s.before, s.after) for s in swings] == [(230, 0.50, 0.66)]


def test_a_base_push_makes_one_card_for_the_whole_change():
    p = steps((0, 0.50), (200, 0.60), (210, 0.70), (225, 0.80), (240, 0.90))
    changes = {200: {"walkers_0": 1}, 210: {"shrines_0": 1}, 225: {"shrines_0": 1}, 240: {"patrons_0": 1}}

    swings = detect_swings(rows(p, changes=changes), CONFIG)

    assert [(s.end_s, s.trigger, s.before, s.after, s.on_air) for s in swings] == [(240, "Patron", 0.50, 0.90, True)]


def test_two_traded_walkers_make_no_card():
    p = steps((0, 0.49), (200, 0.39), (210, 0.52))

    assert detect_swings(rows(p, changes={200: {"walkers_1": 1}, 210: {"walkers_0": 1}}), CONFIG) == []


# A fight longer than max_fight_s


def test_a_fight_that_never_goes_quiet_makes_its_card_after_two_minutes():
    p = steps((0, 0.50), (210, 0.62))

    swings = detect_swings(rows(p, events=tuple(range(200, 400, 10))), CONFIG)

    assert [(s.start_s, s.end_s, s.on_air) for s in swings] == [(200, 319, True)]


def test_a_long_fight_under_the_threshold_is_closed_without_a_card():
    p = steps((0, 0.50), (210, 0.55), (350, 0.60))  # 10 points in all, 5 on each side of the limit

    assert detect_swings(rows(p, events=tuple(range(200, 390, 10))), CONFIG) == []


def test_what_follows_a_long_fight_is_measured_from_where_it_was_closed():
    p = steps((0, 0.50), (210, 0.55), (350, 0.67))

    swings = detect_swings(rows(p, events=tuple(range(200, 390, 10)), stop=450), CONFIG)

    assert [(s.start_s, s.end_s, s.before, s.after) for s in swings] == [(320, 400, 0.55, 0.67)]


def test_a_change_just_before_the_limit_still_makes_its_card():
    p = steps((0, 0.50), (317, 0.62))

    swings = detect_swings(rows(p, events=tuple(range(200, 390, 10))), CONFIG)

    assert [(s.start_s, s.end_s, s.before, s.after) for s in swings] == [(200, 321, 0.50, 0.62)]  # once held for hold_s


def test_a_building_below_the_threshold_waits_for_the_end_of_the_fight():
    p = steps((0, 0.50), (200, 0.53), (205, 0.62))

    swings = detect_swings(rows(p, events=(205,), changes={200: {"walkers_0": 1}}), CONFIG)

    assert [(s.end_s, s.trigger, s.before, s.after) for s in swings] == [(225, None, 0.50, 0.62)]


def test_a_building_taken_by_the_team_that_lost_the_fight_fires_no_building_card():
    p = steps((0, 0.50), (195, 0.38))

    swings = detect_swings(rows(p, events=(195,), changes={200: {"walkers_0": 1}}), CONFIG)

    assert [(s.end_s, s.trigger) for s in swings] == [(220, None)]


def mid_boss_info(
    killed_s: int, pickups: dict[int, list[int]], claimed_by: dict[int, int], window_end_s: int | None = None
):
    """Mid Boss info at second t: pickups[t] and claimed_by[t] apply from second t on; the buff
    window end is known from the first pickup on."""

    def info(t: int) -> list[dict]:
        if t < killed_s:
            return []
        latest = max(s for s in pickups if s <= t) if any(s <= t for s in pickups) else None
        owner = max(s for s in claimed_by if s <= t)
        return [
            {
                "killed_s": killed_s,
                "killed_by": 0,
                "pickups": pickups[latest] if latest is not None else [0, 0],
                "claimed_by": claimed_by[owner],
                "revives_used": 0,
                "window_end_s": window_end_s if latest is not None else None,
            }
        ]

    return info


def test_a_stolen_mid_boss_fires_for_the_claiming_team_once_all_rejuvenators_are_picked_up():
    p = steps((0, 0.50), (200, 0.60), (207, 0.38))
    changes = {
        200: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1},
        207: {"mid_boss_claims_0": -1, "mid_boss_claims_1": 1},
    }
    info = mid_boss_info(200, {204: [1, 0], 207: [1, 1], 209: [1, 2]}, {200: 0, 207: 1})

    swings = detect_swings(rows(p, changes=changes, mid_bosses=info), CONFIG)

    assert [(s.end_s, s.trigger, s.team, s.after) for s in swings] == [(209, "Mid Boss", 1, 0.38)]


def test_a_mid_boss_without_rejuvenator_info_fires_after_the_settle_time():
    p = steps((0, 0.50), (200, 0.62))

    swings = detect_swings(rows(p, changes={200: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}}), CONFIG)

    assert [(s.end_s, s.trigger, s.team) for s in swings] == [(220, "Mid Boss", 0)]


def test_a_building_before_the_end_of_lanes_is_held():
    swings = detect_swings(rows(steps((0, 0.50), (110, 0.60)), changes={110: {"walkers_0": 1}}, stop=350), LANING)

    assert [(s.end_s, s.on_air, s.held) for s in swings] == [(130, False, "laning")]


def test_a_lane_guardian_makes_no_card_of_its_own_and_counts_in_its_fight():
    swings = detect_swings(rows(steps((0, 0.50), (300, 0.62)), changes={300: {"guardians_0": 1}}), CONFIG)

    assert [(s.end_s, s.trigger) for s in swings] == [(320, None)]


# The Rejuv push recap


def test_a_rejuv_push_recaps_the_buff_when_it_ends():
    p = steps((0, 0.50), (200, 0.62), (300, 0.80))
    changes = {200: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}, 300: {"walkers_0": 1}}
    info = mid_boss_info(200, {204: [3, 0]}, {200: 0}, window_end_s=384)

    swings = detect_swings(rows(p, changes=changes, mid_bosses=info, stop=450), CONFIG)

    push = [s for s in swings if s.trigger == "Rejuv push"]
    assert [(s.start_s, s.end_s, s.team, s.before, s.after, s.on_air) for s in push] == [
        (204, 384, 0, 0.62, 0.80, True)
    ]


def test_a_rejuv_push_waits_for_the_fight_going_on_when_the_buff_ends():
    p = steps((0, 0.50), (200, 0.62), (380, 0.70))
    changes = {200: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}}
    info = mid_boss_info(200, {204: [3, 0]}, {200: 0}, window_end_s=384)

    swings = detect_swings(rows(p, events=(378, 380), changes=changes, mid_bosses=info, stop=450), CONFIG)

    assert [(s.end_s, s.after) for s in swings if s.trigger == "Rejuv push"] == [(400, 0.70)]


def test_a_rejuv_push_is_sent_once_and_never_without_a_pickup():
    p = steps((0, 0.50), (200, 0.62))
    changes = {200: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}}
    picked = mid_boss_info(200, {204: [3, 0]}, {200: 0}, window_end_s=384)
    unpicked = mid_boss_info(200, {}, {200: 0}, window_end_s=384)

    assert (
        len(
            [
                s
                for s in detect_swings(rows(p, changes=changes, mid_bosses=picked, stop=500), CONFIG)
                if s.trigger == "Rejuv push"
            ]
        )
        == 1
    )
    assert [
        s
        for s in detect_swings(rows(p, changes=changes, mid_bosses=unpicked, stop=500), CONFIG)
        if s.trigger == "Rejuv push"
    ] == []


def test_only_the_recap_airs_while_a_rejuvenator_buff_runs():
    p = steps((0, 0.50), (200, 0.62), (300, 0.75), (500, 0.60))
    changes = {200: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}, 300: {"walkers_0": 1}}
    info = mid_boss_info(200, {204: [3, 0]}, {200: 0}, window_end_s=384)

    swings = detect_swings(rows(p, events=(500,), changes=changes, mid_bosses=info, stop=550), CONFIG)

    assert [(s.end_s, s.trigger, s.on_air, s.held) for s in swings] == [
        (204, "Mid Boss", True, None),
        (320, None, False, "in Rejuv push"),  # no cause is given here, so nothing says it is a Walker
        (384, "Rejuv push", True, None),
        (520, None, True, None),
    ]


def test_the_mid_boss_card_airs_although_its_buff_began_with_the_first_pickup():
    changes = {200: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}}
    info = mid_boss_info(200, {202: [1, 0], 209: [3, 0]}, {200: 0}, window_end_s=384)

    p = steps((0, 0.50), (200, 0.62), (300, 0.75))  # the buff moves enough for its recap to air

    swings = detect_swings(rows(p, changes=changes, mid_bosses=info), CONFIG)

    assert [(s.end_s, s.trigger, s.on_air) for s in swings] == [(209, "Mid Boss", True), (384, "Rejuv push", True)]


def test_a_recap_within_the_cooldown_is_held():
    changes = {200: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}}
    info = mid_boss_info(200, {204: [3, 0]}, {200: 0}, window_end_s=240)  # both revives used at once

    p = steps((0, 0.50), (200, 0.62), (230, 0.75))  # the buff moves enough for its recap to air but for the cooldown

    swings = detect_swings(rows(p, changes=changes, mid_bosses=info), CONFIG)

    assert [(s.end_s, s.trigger, s.held) for s in swings] == [(204, "Mid Boss", None), (240, "Rejuv push", "cooldown")]


def test_a_buff_that_ran_out_in_a_gap_lets_the_next_fight_on_air():
    p = steps((0, 0.50), (300, 0.65))
    info = mid_boss_info(200, {204: [3, 0]}, {200: 0}, window_end_s=252)
    feed = rows(p, events=(300,), mid_bosses=info)
    gap_at = next(i for i, r in enumerate(feed) if r["t_s"] == 250)
    feed = [*feed[:gap_at], {"gap_from_s": 249, "gap_to_s": 255}, *feed[gap_at + 6 :]]

    assert [(s.end_s, s.trigger, s.on_air) for s in detect_swings(feed, CONFIG)] == [(320, None, True)]


# The end of the game


def test_a_fight_and_a_buff_the_game_ends_in_stay_on_the_panel():
    p = steps((0, 0.50), (290, 0.70))
    info = mid_boss_info(200, {204: [3, 0]}, {200: 0}, window_end_s=384)
    feed = rows(p, events=(290,), mid_bosses=info, stop=300)

    ended = detect_swings([*feed, {"end": True, "winner": 0}], CONFIG)
    lost = detect_swings([*feed, {"end": True, "error": "feed lost"}], CONFIG)

    assert [(s.end_s, s.trigger, s.after, s.on_air, s.held) for s in ended] == [
        (300, None, 0.70, False, "game over"),
        (300, "Rejuv push", 0.70, False, "game over"),
    ]
    assert lost == []


# The end-of-lanes card


NO_GUARDIANS = {"guardians_0": -1, "guardians_1": -1}  # the fixture state starts with one each


def lanes(swings):
    return [(s.end_s, s.team, s.before, s.after) for s in swings if s.trigger == "End of lanes"]


def test_lanes_end_when_the_third_lane_guardian_falls_after_nine_minutes():
    p = steps((0, 0.50), (600, 0.40), (700, 0.30))
    changes = {100: NO_GUARDIANS, 560: {"guardians_0": 1}, 600: {"guardians_1": 1}, 700: {"guardians_1": 1}}

    swings = detect_swings(rows(p, changes=changes, start=100, stop=900), LANING)

    assert lanes(swings) == [(700, 1, 0.50, 0.30)]  # in that second, though the Guardian started a fight


def test_the_fight_the_lanes_end_in_is_cut_at_their_card():
    # Two Guardians, kills, then a Walker, never 20 s apart.
    p = steps((0, 0.56), (602, 0.65), (604, 0.75), (650, 0.90))
    changes = {
        100: NO_GUARDIANS,
        300: {"guardians_1": 1},
        602: {"guardians_0": 1},
        604: {"guardians_0": 1},
        650: {"walkers_0": 1},
    }

    swings = detect_swings(rows(p, events=(612, 630), changes=changes, stop=750), LANING)

    assert [(s.end_s, s.trigger, s.before, s.after, s.held) for s in swings] == [
        (604, None, 0.56, 0.75, "laning"),  # for the panel
        (604, "End of lanes", 0.56, 0.75, None),
        (670, None, 0.75, 0.90, None),  # the Walker, without what came before the card
    ]


def test_lanes_end_when_a_walker_falls_first_and_it_keeps_its_own_card():
    p = steps((0, 0.35), (711, 0.43), (731, 0.56))
    changes = {100: NO_GUARDIANS, 300: {"guardians_0": 1}, 711: {"guardians_1": 1}, 731: {"walkers_0": 1}}

    swings = detect_swings(rows(p, changes=changes, stop=900), replace(LANING, objective_settle_s=10))

    assert [(s.end_s, s.trigger, s.before, s.after) for s in swings if s.on_air] == [
        (731, "End of lanes", 0.35, 0.43),
        (741, None, 0.43, 0.56),
    ]


@pytest.mark.parametrize(("walker_s", "card_s"), [(350, 360), (500, 500)])
def test_a_walker_ends_the_lanes_but_not_before_six_minutes(walker_s, card_s):
    changes = {100: NO_GUARDIANS, 300: {"guardians_0": 1}, walker_s: {"walkers_0": 1}}

    assert lanes(detect_swings(rows(steps((0, 0.60)), changes=changes, stop=700), LANING)) == [(card_s, 0, 0.60, 0.60)]


def test_a_rift_in_the_fight_the_lanes_ended_in_does_not_tell_them_again():
    # Match 159604333: the third Guardian at 11:51, the Walker at 12:11 and a rift in between.
    p = steps((0, 0.35), (711, 0.43), (731, 0.54))
    changes = {100: NO_GUARDIANS, 300: {"guardians_0": 2}, 711: {"guardians_1": 1}, 731: {"walkers_0": 1}}
    taken = lambda t: [
        {"appeared_s": 650, "secured_s": 720 if t >= 720 else None, "secured_by": 0 if t >= 720 else None}
    ]

    swings = detect_swings(rows(p, changes=changes, rifts=taken, stop=900), replace(LANING, objective_settle_s=10))

    assert [(s.end_s, s.trigger, s.before, s.after) for s in swings if s.on_air] == [
        (711, "End of lanes", 0.35, 0.43),
        (741, None, 0.43, 0.54),
    ]


def test_a_walker_right_after_the_end_of_lanes_does_not_wait():
    p = steps((0, 0.50), (711, 0.43), (731, 0.56))
    changes = {100: NO_GUARDIANS, 300: {"guardians_0": 2}, 711: {"guardians_1": 1}, 731: {"walkers_0": 1}}

    swings = detect_swings(rows(p, changes=changes, stop=900), replace(LANING, objective_settle_s=10))

    assert [(s.end_s, s.before, s.after) for s in swings if s.on_air] == [(711, 0.50, 0.43), (741, 0.43, 0.56)]


@pytest.mark.parametrize(("third_s", "card_s"), [(300, 360), (480, 480)])
def test_lanes_end_with_the_third_guardian_but_not_before_six_minutes(third_s, card_s):
    changes = {100: NO_GUARDIANS, 200: {"guardians_0": 2}, third_s: {"guardians_0": 1}}

    swings = detect_swings(rows(steps((0, 0.60)), changes=changes, start=100, stop=700), LANING)

    assert lanes(swings) == [(card_s, 0, 0.60, 0.60)]


def test_a_stream_joined_at_seven_minutes_after_the_third_guardian_has_no_end_of_lanes():
    swings = detect_swings(rows(steps((0, 0.60)), changes={420: {"guardians_0": 3}}, start=420, stop=700), LANING)

    assert lanes(swings) == []


def test_lanes_end_at_fourteen_minutes_at_the_latest_and_never_on_a_late_join():
    early = detect_swings(rows(steps((0, 0.55)), changes={100: NO_GUARDIANS}, start=100, stop=900), LANING)
    late = detect_swings(rows(steps((0, 0.55)), changes={850: NO_GUARDIANS}, start=850, stop=1000), LANING)

    assert lanes(early) == [(840, 0, 0.55, 0.55)]
    assert lanes(late) == []


def test_a_stream_joined_after_the_lanes_ended_has_no_end_of_lanes_card():
    swings = detect_swings(rows(steps((0, 0.55)), changes={700: {"guardians_0": 3}}, start=700, stop=830), LANING)

    assert lanes(swings) == []


def test_the_fight_that_ends_a_rejuv_push_stays_off_air_and_the_recap_goes_out():
    p = steps((0, 0.50), (200, 0.62), (380, 0.75))
    changes = {200: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}}
    info = mid_boss_info(200, {204: [3, 0]}, {200: 0}, window_end_s=384)

    swings = detect_swings(rows(p, events=(378, 380), changes=changes, mid_bosses=info, stop=450), CONFIG)

    assert [(s.end_s, s.trigger, s.on_air, s.held) for s in swings if s.end_s == 400] == [
        (400, None, False, "in Rejuv push"),
        (400, "Rejuv push", True, None),
    ]


# The rift recap


def rift_info(appeared_s: int | None, secured_s: int, team: int, souls: list[int]):
    """Rift info at second t: the rift from its announcement, secured by `team` from secured_s on."""

    def info(t: int) -> list[dict]:
        if t < (appeared_s if appeared_s is not None else secured_s):
            return []
        secured = t >= secured_s
        return [
            {
                "appeared_s": appeared_s,
                "secured_s": secured_s if secured else None,
                "secured_by": team if secured else None,
                "souls": souls if secured else [0, 0],
            }
        ]

    return info


def rift_cards(swings):
    return [(s.start_s, s.end_s, s.team, s.before, s.after, s.on_air) for s in swings if s.trigger == "Rift"]


def test_a_rift_secured_without_a_fight_is_recapped_quiet_seconds_later():
    p = steps((0, 0.50), (250, 0.40))  # enough for a card

    swings = detect_swings(rows(p, rifts=rift_info(200, 250, 1, [0, 1512])), CONFIG)

    assert rift_cards(swings) == [(250, 270, 1, 0.50, 0.40, True)]


def test_a_rift_recap_covers_the_fight_around_it_and_holds_that_fight_card():
    p = steps((0, 0.50), (240, 0.40), (250, 0.36))

    swings = detect_swings(rows(p, events=(240, 245, 262), rifts=rift_info(200, 250, 1, [0, 2814])), CONFIG)

    assert rift_cards(swings) == [(240, 282, 1, 0.50, 0.36, True)]
    assert [(s.end_s, s.on_air, s.held) for s in swings if s.trigger is None] == [(282, False, "in Rift")]


def test_a_building_inside_the_rift_fight_is_covered_by_the_recap():
    p = steps((0, 0.50), (240, 0.40), (250, 0.36), (255, 0.20))

    swings = detect_swings(
        rows(p, events=(240, 255), changes={255: {"walkers_1": 1}}, rifts=rift_info(200, 250, 1, [0, 2814])), CONFIG
    )

    assert [(s.trigger, s.end_s, s.on_air, s.held) for s in swings] == [
        (None, 275, False, "in Rift"),
        ("Rift", 275, True, None),
    ]


def test_a_rift_card_goes_to_the_team_the_runner_credits_with_the_rift():
    swings = detect_swings(rows(steps((0, 0.50)), rifts=rift_info(200, 250, 0, [900, 600])), CONFIG)

    assert [s.team for s in swings if s.trigger == "Rift"] == [0]


def test_a_fight_that_ends_as_a_quiet_rift_is_secured_keeps_its_own_card():
    p = steps((0, 0.50), (220, 0.40), (255, 0.30))  # the rift moves enough for a card but for the cooldown

    swings = detect_swings(rows(p, events=(220, 230), rifts=rift_info(200, 250, 1, [0, 1512])), CONFIG)

    assert [(s.trigger, s.start_s, s.end_s, s.on_air, s.held) for s in swings] == [
        (None, 220, 250, True, None),
        ("Rift", 250, 270, False, "cooldown"),
    ]


def test_a_rift_secured_before_the_stream_was_joined_has_no_recap():
    swings = detect_swings(rows(steps((0, 0.50)), start=260, rifts=rift_info(200, 250, 1, [0, 1512])), CONFIG)

    assert rift_cards(swings) == []


def test_a_gap_before_the_rift_recap_drops_it():
    feed = rows(steps((0, 0.50)), rifts=rift_info(200, 250, 1, [0, 1512]))
    gap_at = next(i for i, r in enumerate(feed) if r["t_s"] == 260)
    feed = [*feed[:gap_at], {"gap_from_s": 259, "gap_to_s": 262}, *feed[gap_at + 3 :]]

    assert rift_cards(detect_swings(feed, CONFIG)) == []


def test_a_rift_is_recapped_once():
    swings = detect_swings(rows(steps((0, 0.50)), stop=600, rifts=rift_info(200, 250, 1, [0, 1512])), CONFIG)

    assert len(rift_cards(swings)) == 1


def test_a_quiet_capture_is_recapped_quiet_seconds_later_and_a_later_fight_makes_its_own_card():
    p = steps((0, 0.50), (250, 0.46), (260, 0.30))

    swings = detect_swings(rows(p, events=(260, 279, 282), rifts=rift_info(200, 250, 1, [0, 1512])), CONFIG)

    assert [(s.trigger, s.start_s, s.end_s, s.on_air, s.held) for s in swings] == [
        ("Rift", 250, 270, True, None),
        (None, 260, 302, False, "cooldown"),
    ]


# Edge cases of the rules above


def test_a_card_held_for_the_pre_game_edge_does_not_start_the_cooldown():
    p = steps((0, 0.50), (200, 0.60), (230, 0.75))
    feed = [{**r, "p_shown": 0.50 if r["t_s"] < 230 else 0.75} for r in rows(p, events=(200, 230))]
    feed[0]["p_shown"] = 0.51  # the fading edge hid the first change from viewers

    swings = detect_swings(feed, CONFIG)

    assert [(s.end_s, s.held) for s in swings] == [(220, "pre-game edge"), (250, None)]


def test_a_rift_recap_does_not_wait_for_the_fight_after_the_one_it_was_secured_in():
    p = steps((0, 0.50), (210, 0.65))

    swings = detect_swings(rows(p, events=tuple(range(200, 390, 10)), rifts=rift_info(200, 310, 0, [2814, 0])), CONFIG)

    assert [(s.trigger, s.end_s, s.held) for s in swings] == [(None, 319, "in Rift"), ("Rift", 330, None)]


def test_a_buff_recap_waits_for_the_fight_the_buff_ended_in_but_not_for_the_next():
    p = steps((0, 0.50), (600, 0.70))
    info = mid_boss_info(200, {204: [3, 0]}, {200: 0}, window_end_s=384)

    swings = detect_swings(rows(p, events=tuple(range(370, 620, 10)), mid_bosses=info, stop=700), CONFIG)

    assert [(s.trigger, s.end_s, s.before, s.after) for s in swings] == [
        ("Rejuv push", 489, 0.50, 0.50),
        (None, 609, 0.50, 0.70),
    ]


def test_the_end_of_lanes_card_does_not_wait_for_the_fight_going_on():
    feed = rows(lambda t: 0.50, events=tuple(range(830, 1100, 10)), start=700, stop=1150)

    assert [(s.trigger, s.end_s) for s in detect_swings(feed, LANING)] == [("End of lanes", 840)]


def test_a_rift_recap_the_game_ends_before_stays_on_the_panel():
    feed = rows(step(0.50, 0.70, 295), rifts=rift_info(200, 290, 0, [2814, 0]), stop=300)

    swings = detect_swings([*feed, {"end": True, "winner": 0}], CONFIG)

    assert [(s.trigger, s.end_s, s.team, s.on_air, s.held) for s in swings] == [("Rift", 300, 0, False, "game over")]


def test_a_rift_recap_during_a_rejuvenator_buff_is_held():
    info = mid_boss_info(200, {204: [3, 0]}, {200: 0}, window_end_s=384)

    p = steps((0, 0.50), (300, 0.62))  # the buff moves enough for its recap to air

    swings = detect_swings(rows(p, mid_bosses=info, rifts=rift_info(200, 250, 0, [2814, 0])), CONFIG)

    assert [(s.trigger, s.end_s, s.held) for s in swings] == [("Rift", 270, "in Rejuv push"), ("Rejuv push", 384, None)]


def test_two_minutes_run_from_a_mid_boss_card_and_never_cut_its_settle_wait():
    p = steps((0, 0.50), (310, 0.62), (340, 0.75))
    changes = {310: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}}

    swings = detect_swings(rows(p, events=tuple(range(200, 460, 10)), changes=changes, stop=520), CONFIG)

    assert [(s.trigger, s.start_s, s.end_s) for s in swings] == [("Mid Boss", 200, 330), (None, 331, 450)]


def test_a_fight_that_began_before_the_first_pickup_keeps_its_card_during_the_buff():
    p = steps((0, 0.50), (210, 0.65), (300, 0.80))  # the buff moves enough for its recap to air
    info = mid_boss_info(180, {215: [3, 0]}, {180: 0}, window_end_s=395)

    swings = detect_swings(rows(p, events=(200, 210, 220), mid_bosses=info), CONFIG)

    assert [(s.trigger, s.start_s, s.end_s, s.held) for s in swings] == [
        (None, 200, 240, None),
        ("Rejuv push", 215, 395, None),
    ]


def test_a_fight_over_in_the_recaps_second_is_covered_by_it_whenever_it_began():
    p = steps((0, 0.50), (210, 0.60), (220, 0.72))  # a recap that airs: a small one covers nothing (test_what_airs)
    info = mid_boss_info(180, {215: [3, 0]}, {180: 0}, window_end_s=225)  # both revives used at once

    swings = detect_swings(rows(p, events=(200, 210, 220), mid_bosses=info), CONFIG)

    assert [(s.trigger, s.start_s, s.end_s, s.held) for s in swings] == [
        (None, 200, 240, "in Rejuv push"),
        ("Rejuv push", 215, 240, None),
    ]
