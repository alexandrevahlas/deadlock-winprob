"""Which swings go on air: a fight that names an objective, or a recap."""

from dataclasses import replace

import pytest

from deadlock_winprob import delivery
from deadlock_winprob.cards import make_card, swing_cause
from deadlock_winprob.delivery import swing_message
from deadlock_winprob.live_runner import DEFAULT_MODEL
from deadlock_winprob.model import load
from deadlock_winprob.pregame import night_shift_model
from deadlock_winprob.swings import OBJECTIVES, Swing, SwingConfig, detect_swings, load_config
from swing_fixtures import rows

MODEL = load(DEFAULT_MODEL)
# lanes_end_cap_s=0: the stream is joined after the end of lanes, so nothing is held as laning.
CONFIG = SwingConfig(threshold_pts=10, hold_s=5, quiet_s=20, cooldown_s=60, max_fight_s=120, mid_boss_settle_s=20, lanes_end_cap_s=0)


def cause(swing: Swing) -> str:
    return swing_cause(MODEL, swing)


def steps(*points: tuple[int, float]):
    """P(Team0 wins) that takes each value from its second on."""
    return lambda t: [p for at, p in points if at <= t][-1]


def seen(swings: list[Swing]) -> list[tuple]:
    return [(s.end_s, s.on_air, s.held) for s in swings]


# A fight's card needs an objective


def test_a_fight_with_no_objective_stays_on_the_panel():
    swings = detect_swings(rows(steps((0, 0.60), (200, 0.75)), events=(200,)), CONFIG, cause)

    assert seen(swings) == [(220, False, "no objective")]


def test_a_held_fight_does_not_block_the_walker_30_seconds_later():
    p = steps((0, 0.55), (200, 0.67), (230, 0.80))

    swings = detect_swings(rows(p, events=(200,), changes={230: {"walkers_0": 1}}), CONFIG, cause)

    assert seen(swings) == [(220, False, "no objective"), (250, True, None)]


def test_a_fight_where_the_other_team_took_the_building_is_held():
    p = steps((0, 0.60), (200, 0.75))

    swings = detect_swings(rows(p, events=(200, 202, 204), changes={205: {"walkers_1": 1}}), CONFIG, cause)

    assert seen(swings) == [(225, False, "no objective")]


@pytest.mark.parametrize("feature", ["walkers", "barrack_bosses", "shrines", "patrons"])
@pytest.mark.parametrize("team", [0, 1])
def test_a_fight_that_took_an_objective_airs(feature, team):
    p = steps((0, 0.50), (200, 0.65 if team == 0 else 0.35))

    swings = detect_swings(rows(p, changes={200: {f"{feature}_{team}": 1}}), CONFIG, cause)

    assert seen(swings) == [(220, True, None)]


def test_a_recap_airs_whatever_it_names():
    boss = {"killed_s": 195, "killed_by": 0, "pickups": [3, 0], "claimed_by": 0, "revives_used": 0, "window_end_s": 260}
    bosses = lambda t: [{**boss, "pickups": [3, 0] if t >= 200 else [0, 0]}] if t >= 195 else []

    swings = detect_swings(rows(steps((0, 0.50)), mid_bosses=bosses), CONFIG, cause)

    assert [(s.trigger, s.on_air) for s in swings] == [("Rejuv push", True)]


def test_the_older_reasons_come_before_no_objective():
    p = steps((0, 0.40), (200, 0.52), (230, 0.65))
    walker_then_kill = rows(p, events=(230,), changes={200: {"walkers_0": 1}})

    assert [s.held for s in detect_swings(walker_then_kill, CONFIG, cause)] == [None, "cooldown"]

    laning = replace(CONFIG, lanes_end_cap_s=840)
    assert [s.held for s in detect_swings(rows(steps((0, 0.60), (200, 0.75)), events=(200,)), laning, cause)] == ["laning"]


def test_what_airs_is_decided_by_the_cause_the_card_prints():
    for changes in ({"walkers_0": 1}, {"walkers_1": 1}, {"guardians_0": 2}, {"shrines_0": 1, "walkers_1": 1}, {}):
        swings = detect_swings(rows(steps((0, 0.60), (200, 0.75)), events=(200,), changes={201: changes}), CONFIG, cause)
        [swing] = swings
        card = make_card(MODEL, swing.before_row, swing.after_row, swing.start_s, trigger=swing.trigger, rows=swing.rows)

        assert cause(swing) == card["cause"]
        assert swing.on_air == (card["cause"] in OBJECTIVES)


def test_a_night_shift_swing_is_decided_and_named_with_the_same_model():
    changes = {200: {"walkers_0": 1}}
    made = [{**r, "night_shift": 12} for r in rows(steps((0, 0.60), (200, 0.75)), events=(200,), changes=changes)]
    [swing] = detect_swings(made, CONFIG, cause)

    assert swing.on_air and swing_message(swing, MODEL, CONFIG, ("Amber", "Sapphire"))["card"]["cause"] == "Walker"


def test_the_live_program_decides_what_airs_with_the_model_that_splits_the_card(monkeypatch):
    changes = {200: {"walkers_0": 1}}
    made = [{**r, "night_shift": 12, "urns": []} for r in rows(steps((0, 0.60), (200, 0.75)), events=(200,), changes=changes)]
    monkeypatch.setattr(delivery, "run", lambda events, model, ratings: made)
    used = []
    monkeypatch.setattr(delivery, "swing_cause", lambda model, swing: used.append(model) or swing_cause(model, swing))

    [swing] = [m for m in delivery.pipeline([], MODEL, CONFIG) if m["type"] == "swing"]

    assert swing["on_air"] and used
    assert all(model == night_shift_model(MODEL) != MODEL for model in used)
