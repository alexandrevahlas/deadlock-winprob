"""What airs on the recorded matches. They stay out of git and take 7 minutes to replay, so this only runs
when asked: REPLAY_RECORDINGS=1 uv run pytest tests/test_dial_recordings.py"""

import os
from pathlib import Path

import pytest

from deadlock_winprob.cards import swing_cause
from deadlock_winprob.delivery import swing_message
from deadlock_winprob.live_events import read_recording
from deadlock_winprob.live_runner import DEFAULT_MODEL, run
from deadlock_winprob.model import load
from deadlock_winprob.swings import OBJECTIVES, detect_swings, load_config

pytestmark = pytest.mark.skipif(not os.environ.get("REPLAY_RECORDINGS"), reason="set REPLAY_RECORDINGS=1")
RECORDINGS = Path(__file__).parent.parent / "recordings"
ON_AIR = {  # match -> cards on air
    157245594: 3, 157278939: 4, 157279687: 1, 157279879: 2, 157312094: 3, 157312444: 1, 157337251: 8, 157348296: 5,
    157734009: 3, 157778559: 8, 157786858: 0,
}  # fmt: skip


@pytest.mark.parametrize("match_id", ON_AIR)
def test_every_card_on_air_names_an_objective_a_recap_or_a_team_that_takes_the_lead(match_id):
    recording = RECORDINGS / f"{match_id}.jsonl.gz"
    if not recording.exists():
        pytest.skip("no recording")
    model, config = load(DEFAULT_MODEL), load_config()
    swings = detect_swings(list(run(read_recording(recording), model)), config, lambda swing: swing_cause(model, swing))
    on_air = [s for s in swings if s.on_air]
    cards = [swing_message(s, model, config, ("Amber", "Sapphire"))["card"] for s in on_air]

    assert len(on_air) == ON_AIR[match_id]
    assert {c["cause"] for c in cards} <= OBJECTIVES | {"End of lanes", "Rejuv push", "Rift", "Takes the lead"}
    leads = [(s.end_s, c["team"]) for s, c in zip(on_air, cards) if c["cause"] == "Takes the lead"]
    assert leads == ([(33 * 60 + 11, 0), (35 * 60 + 17, 1)] if match_id == 157337251 else [])
    if match_id == 157278939:
        assert [c["credit"]["pickups"] for s, c in zip(on_air, cards) if s.end_s == 28 * 60 + 1] == [[2, 1]]
    if match_id == 157778559:
        assert [(c["header"], c["icon"]) for s, c in zip(on_air, cards) if s.end_s == 29 * 60 + 51] == [("Patron Down", "Hidden King Down")]
