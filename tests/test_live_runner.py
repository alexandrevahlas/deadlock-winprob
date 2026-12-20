import json
from pathlib import Path

import pytest

import deadlock_winprob.features
from deadlock_winprob import live_runner
from deadlock_winprob.features import GameState
from deadlock_winprob.live_events import write_recording
from deadlock_winprob.live_state import timeline
from deadlock_winprob.model import save, train
from live_fixtures import building, buildings, controller, end, hero_killed, pawn, snapshot, stream, ticks
from model_fixtures import synthetic_rows



LIVE_MODULES = ("live_events.py", "live_state.py", "live_runner.py")
SRC = Path(deadlock_winprob.features.__file__).parent


@pytest.fixture(scope="module")
def model():
    return train(synthetic_rows(200, seed=1), "logistic")


def busy_stream():
    kind, index, lane = buildings(3)[0]
    return stream(
        {
            5.0: [controller(5.0, 1, 2, kills=2, net_worth=3000)],
            20.0: [building(kind, 20.0, index, 3, lane, 0)],
            30.5: [pawn(30.5, 101, 2, health=0), hero_killed(30.5, victim=101, attacker=107, victim_team=2)],
        }
    )


# 3. Replaying the same recording twice gives byte-identical output.


def test_replaying_a_recording_twice_gives_byte_identical_output(tmp_path: Path, model):
    recording = tmp_path / "1.jsonl.gz"
    write_recording(busy_stream(), recording)
    model_path = tmp_path / "model.json"
    save(model, model_path)

    live_runner.replay(recording, model_path, tmp_path / "a.jsonl", fast=True)
    live_runner.replay(recording, model_path, tmp_path / "b.jsonl", fast=True)

    first = (tmp_path / "a.jsonl").read_bytes()
    assert first
    assert first == (tmp_path / "b.jsonl").read_bytes()


# 6. The runner's features come from features() in features.py, never a copy.


def test_the_runner_uses_the_shared_feature_function():
    assert live_runner.features is deadlock_winprob.features.features


def test_every_row_holds_features_of_the_tracked_state_and_the_model_probability(model):
    events = busy_stream()
    expected = [s for s in timeline(events) if isinstance(s, GameState)]

    rows = [r for r in live_runner.run(events, model) if "p_team0" in r]

    assert len(rows) == len(expected)
    for row, state in zip(rows, expected):
        features = deadlock_winprob.features.features(state)
        assert row["t_s"] == state.t_s
        assert row["features"] == features
        assert row["p_team0"] == round(model.predict(features), 6)


def test_no_live_module_computes_a_feature_itself():
    # t_s is the time of a row, not a computed feature.
    feature_names = set(deadlock_winprob.features.features(next(s for s in timeline(stream(until=1.0)))))
    for name in LIVE_MODULES:
        source = (SRC / name).read_text()
        named = sorted(n for n in feature_names - {"t_s"} if f'"{n}"' in source or f"'{n}'" in source)
        assert named == [], f"{name} names feature keys {named}"


def test_a_gap_and_the_end_are_written_as_rows(model):
    events = snapshot(0.0) + ticks(0.25, 20.0) + ticks(31.0, 40.0) + stream(until=0.0)[-1:]
    rows = list(live_runner.run(events, model))

    assert {"gap_from_s": 20, "gap_to_s": 31} in rows
    assert rows[-1] == {"end": True}
    assert all(json.loads(json.dumps(r)) == r for r in rows)


def test_every_second_row_says_when_the_stream_was_joined(model):
    events = snapshot(12.0) + ticks(12.25, 20.0) + [end()]
    rows = [r for r in live_runner.run(events, model) if "p_team0" in r]

    assert rows[0]["t_s"] == 12
    assert {r["joined_at_s"] for r in rows} == {12}


def test_the_last_row_gives_the_winner_or_the_stream_error(model):
    patron = next(b for b in buildings(3) if b[0] == "boss_tier3")
    phases = [building("boss_tier3", t, patron[1], 3, None, h) for t, h in ((40.0, 1), (50.25, 0))]
    won = stream({40.0: phases[:1], 50.25: phases[1:]}, until=60.0)
    cut = stream(until=10.0)[:-1]

    assert list(live_runner.run(won, model))[-1] == {"end": True, "winner": 0}
    assert list(live_runner.run(cut, model))[-1] == {"end": True, "error": "the stream stopped before end"}
