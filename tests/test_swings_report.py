"""The report's check of a card against the official match data."""

from pathlib import Path

import pytest

from deadlock_winprob import swings_report
from deadlock_winprob.live_runner import DEFAULT_MODEL
from deadlock_winprob.model import load
from deadlock_winprob.swings import SwingConfig
from deadlock_winprob.swings_report import cause_matches, match_cards
from swing_fixtures import rows


@pytest.mark.parametrize(
    ("stolen", "killed_by", "claimed_by", "matches"),
    [
        (True, 0, 1, True),
        (True, 1, 1, False),
        (False, 1, 1, True),
        (False, 0, 1, True),  # the last pickup went to the other team, the others did not: not called stolen
        (False, 0, 0, False),
    ],
)
def test_a_card_that_says_stolen_must_be_a_steal_in_the_match_data(stolen, killed_by, claimed_by, matches):
    card = {"team": 1, "cause": "Mid Boss", "stolen": stolen}
    facts = {
        "kills": [0, 0],
        "buildings": [{}, {}],
        "mid_bosses": [{"killed_by": killed_by, "claimed_by": claimed_by, "t_s": 1000}],
    }

    assert cause_matches(card, facts) is matches


@pytest.mark.parametrize(
    ("before", "after", "on_air", "cause"),
    [(0.60, 0.71, False, "Team fight"), (0.60, 0.75, True, "Wins the fight"), (0.40, 0.65, True, "Takes the lead")],
)
def test_the_report_counts_what_really_airs(monkeypatch, before, after, on_air, cause):
    fight = rows(lambda t: before if t < 200 else after, events=(200, 200))
    monkeypatch.setattr(
        swings_report,
        "fight_facts",
        lambda players, start_s, end_s: {"kills": [2, 0], "buildings": [{}, {}], "mid_bosses": []},
    )
    monkeypatch.setattr(swings_report, "read_recording", lambda path: [])
    monkeypatch.setattr(swings_report, "run", lambda events, model: fight)
    config = SwingConfig(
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

    [made] = match_cards(Path("match"), [], load(DEFAULT_MODEL), config)["cards"]

    assert (made["swing"].on_air, made["card"]["cause"]) == (on_air, cause)
