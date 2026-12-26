"""What airs on the recorded matches. They stay out of git and take 7 minutes to replay, so this only runs
when asked: REPLAY_RECORDINGS=1 uv run pytest tests/test_dial_recordings.py"""

import os
from pathlib import Path

import pytest

from deadlock_winprob.big_moments import detect_cards
from deadlock_winprob.cards import TEAM_CAUSES, swing_cause
from deadlock_winprob.delivery import swing_message
from deadlock_winprob.live_events import read_recording
from deadlock_winprob.live_runner import DEFAULT_MODEL, run
from deadlock_winprob.model import load
from deadlock_winprob.swings import OBJECTIVES, load_config

pytestmark = pytest.mark.skipif(not os.environ.get("REPLAY_RECORDINGS"), reason="set REPLAY_RECORDINGS=1")
RECORDINGS = Path(__file__).parent.parent / "recordings"
ON_AIR = {  # match -> cards on air
    157245594: 10, 157278939: 8, 157279687: 2, 157279879: 6, 157312094: 5, 157312444: 2, 157337251: 18, 157348296: 7,
    157734009: 7, 157778559: 11, 157786858: 0,
}  # fmt: skip
LEADS = {  # match -> (second, team) of each Takes the Lead card
    157245594: [(19 * 60 + 32, 1)],
    157312094: [(10 * 60 + 46, 0)],
    157337251: [(23 * 60 + 25, 0), (31 * 60 + 17, 1), (33 * 60 + 11, 0), (35 * 60 + 7, 1)],
    157778559: [(12 * 60 + 7, 1)],
}


@pytest.mark.parametrize("match_id", ON_AIR)
def test_every_card_on_air_names_an_objective_a_recap_or_a_team(match_id):
    recording = RECORDINGS / f"{match_id}.jsonl.gz"
    if not recording.exists():
        pytest.skip("no recording")
    model, config = load(DEFAULT_MODEL), load_config()
    swings = detect_cards(list(run(read_recording(recording), model)), config, lambda swing: swing_cause(model, swing))
    on_air = [s for s in swings if s.on_air]
    cards = [swing_message(s, model, config, ("Amber", "Sapphire"))["card"] for s in on_air]

    assert len(on_air) == ON_AIR[match_id]
    assert {c["cause"] for c in cards} <= OBJECTIVES | {"End of lanes", "Rejuv push", "Rift", *TEAM_CAUSES}
    leads = [(s.end_s, c["team"]) for s, c in zip(on_air, cards) if c["cause"] == "Takes the lead"]
    assert leads == LEADS.get(match_id, [])
    if match_id == 157278939:
        [recap] = [s for s in swings if s.end_s == 28 * 60 + 1 and s.trigger == "Rejuv push"]
        assert recap.on_air  # though the Patron card went out 27 s before
        assert swing_message(recap, model, config, ("Amber", "Sapphire"))["card"]["credit"]["pickups"] == [2, 1]
    if match_id == 157778559:
        assert [(c["header"], c["icon"]) for s, c in zip(on_air, cards) if s.end_s == 29 * 60 + 31] == [
            ("Patron Down", "Hidden King Down")
        ]
