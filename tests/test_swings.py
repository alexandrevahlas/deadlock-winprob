"""Swing detection on synthetic probability series (brief test 1)."""

from deadlock_winprob.swings import SwingConfig, detect_swings, load_config
from swing_fixtures import rows, step

CONFIG = SwingConfig(threshold_pts=8, hold_s=5, quiet_s=20, cooldown_s=30, first_card_s=120, mid_boss_settle_s=20)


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
    p = lambda t: 0.50 if t < 200 else (0.60 if t < 240 else 0.70)

    swings = detect_swings(rows(p, events=(200, 240)), CONFIG)

    assert [(s.end_s, s.on_air) for s in swings] == [(220, True), (260, True)]


def test_a_held_card_does_not_start_a_new_cooldown():
    p = lambda t: 0.50 if t < 200 else (0.60 if t < 225 else (0.70 if t < 251 else 0.80))

    swings = detect_swings(rows(p, events=(200, 225, 251)), CONFIG)

    assert [(s.end_s, s.on_air) for s in swings] == [(220, True), (245, False), (271, True)]


# First two minutes


def test_a_fight_that_starts_before_two_minutes_never_goes_on_air():
    swings = detect_swings(rows(step(0.50, 0.62, 110), events=(110,)), CONFIG)

    assert [(s.start_s, s.on_air, s.held) for s in swings] == [(110, False, "early")]


def test_a_fight_that_starts_after_two_minutes_goes_on_air():
    assert len(on_air(detect_swings(rows(step(0.50, 0.62, 125), events=(125,)), CONFIG))) == 1


# Config


def test_every_default_comes_from_the_config_file():
    config = load_config()

    assert config == SwingConfig(threshold_pts=10, hold_s=5, quiet_s=20, cooldown_s=30, first_card_s=120, mid_boss_settle_s=20)


def test_a_higher_threshold_from_the_config_drops_the_card():
    strict = SwingConfig(threshold_pts=12, hold_s=5, quiet_s=20, cooldown_s=30, first_card_s=120, mid_boss_settle_s=20)

    assert detect_swings(rows(step(0.50, 0.60, 200), events=(200,)), strict) == []


def test_a_fight_does_not_carry_over_a_gap_in_the_stream():
    before = rows(step(0.50, 0.60, 200), events=(200,), stop=205)
    after = rows(lambda t: 0.60, start=230, stop=300)
    gap = {"gap_from_s": 205, "gap_to_s": 230}

    assert detect_swings(before + [gap] + after, CONFIG) == []


# Building and Mid Boss cards fire at their moment (decided 2026-12-20).


def steps(*points: tuple[int, float]):
    """P(Team0 wins) that steps to each value at its second."""
    return lambda t: [p for at, p in ((0, points[0][1]), *points) if at <= t][-1]


def test_a_walker_fires_a_card_in_the_second_it_falls():
    swings = detect_swings(rows(steps((0, 0.50), (200, 0.60)), changes={200: {"walkers_0": 1}}), CONFIG)

    assert [(s.end_s, s.trigger, s.team, s.before, s.after) for s in swings] == [(200, "Walker", 0, 0.50, 0.60)]


def test_kills_after_a_building_card_do_not_fire_another_card():
    p = steps((0, 0.50), (200, 0.60), (205, 0.63), (210, 0.66))

    swings = detect_swings(rows(p, events=(205, 210), changes={200: {"walkers_0": 1}}), CONFIG)

    assert [(s.end_s, s.trigger) for s in swings] == [(200, "Walker")]


def test_a_second_building_in_the_same_fight_fires_a_new_card_even_inside_the_cooldown():
    p = steps((0, 0.50), (200, 0.60), (210, 0.70))

    swings = detect_swings(rows(p, changes={200: {"walkers_0": 1}, 210: {"shrines_0": 1}}), CONFIG)

    assert [(s.end_s, s.trigger, s.before, s.after, s.on_air) for s in swings] == [
        (200, "Walker", 0.50, 0.60, True),
        (210, "Shrine", 0.60, 0.70, True),
    ]


def test_a_building_below_the_threshold_waits_for_the_end_of_the_fight():
    p = steps((0, 0.50), (200, 0.53), (205, 0.62))

    swings = detect_swings(rows(p, events=(205,), changes={200: {"walkers_0": 1}}), CONFIG)

    assert [(s.end_s, s.trigger, s.before, s.after) for s in swings] == [(225, None, 0.50, 0.62)]


def test_a_building_taken_by_the_team_that_lost_the_fight_fires_no_building_card():
    p = steps((0, 0.50), (195, 0.38))

    swings = detect_swings(rows(p, events=(195,), changes={200: {"walkers_0": 1}}), CONFIG)

    assert [(s.end_s, s.trigger) for s in swings] == [(220, None)]


def mid_boss_info(killed_s: int, pickups: dict[int, list[int]], claimed_by: dict[int, int]):
    """Mid Boss info at second t: pickups[t] and claimed_by[t] apply from second t on."""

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
                "window_end_s": None,
            }
        ]

    return info


def test_a_stolen_mid_boss_fires_for_the_claiming_team_once_all_rejuvenators_are_picked_up():
    p = steps((0, 0.50), (200, 0.60), (207, 0.38))
    changes = {200: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}, 207: {"mid_boss_claims_0": -1, "mid_boss_claims_1": 1}}
    info = mid_boss_info(200, {204: [1, 0], 207: [1, 1], 209: [1, 2]}, {200: 0, 207: 1})

    swings = detect_swings(rows(p, changes=changes, mid_bosses=info), CONFIG)

    assert [(s.end_s, s.trigger, s.team, s.after) for s in swings] == [(209, "Mid Boss", 1, 0.38)]


def test_a_mid_boss_without_rejuvenator_info_fires_after_the_settle_time():
    p = steps((0, 0.50), (200, 0.62))

    swings = detect_swings(rows(p, changes={200: {"mid_boss_kills_0": 1, "mid_boss_claims_0": 1}}), CONFIG)

    assert [(s.end_s, s.trigger, s.team) for s in swings] == [(220, "Mid Boss", 0)]


def test_a_building_in_the_first_two_minutes_is_held():
    swings = detect_swings(rows(steps((0, 0.50), (110, 0.60)), changes={110: {"guardians_0": 1}}), CONFIG)

    assert [(s.trigger, s.on_air, s.held) for s in swings] == [("Guardian", False, "early")]
