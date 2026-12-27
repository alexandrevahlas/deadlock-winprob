# Developing

How to use and install the program is in the [README](../README.md), the model and the rules in [how it works](how-it-works.md).

The live feed is a Docker image built from `server/Dockerfile`. The start page builds it, and `uv run winprob doctor` prints the command when it is missing. It runs in a container that only this computer can reach.

## Commands

```
uv run winprob start                        # the start page, http://localhost:8765
uv run winprob doctor                       # Docker, image, model, hero names, new matches left, disk
uv run winprob find --top                   # the live matches with the highest match score
uv run winprob find --player <name>         # Steam id, profile URL, vanity name or a name in streamers.toml
uv run winprob watch <match_id>             # one match with its panel; --pregame for Night Shift games
uv run winprob viewer                       # the match viewer alone, http://localhost:8780
uv run winprob session-report <match_id>    # cards, notes, stream offset and the official result
uv run pytest -q
uvx ruff check src tests && uvx ruff format src tests    # the settings are in pyproject.toml
```

Every broadcast is recorded in `recordings/`, and a recording plays through the same code:

```
uv run python -m deadlock_winprob.stream_server --recording <recording> --speed 4   # --from 12:34 starts at that game time
uv run winprob viewer --recording <recording> --speed 4
```

Thresholds and times for cards are in `config/swings.toml`; the look of the cards is in `config/stream.toml`. The delay, the display and the teams in that file count only for the very first start: after that, what is set on the pages is kept in `data/`.

## Updating by hand

A folder cloned with git shows an **Update** button on the start page. Without git, download the zip again, and copy `data`, `recordings` and the `team-` pictures of `frontend/assets` from the old folder to the new one.

## Pre-game ratings

```
uv run python -m deadlock_winprob.pregame fetch     # data/pregame/dlns_games.json from dlns-stats.co.uk
uv run python -m deadlock_winprob.pregame ratings   # data/pregame/ratings.json
```

Fetch before a broadcast, never during a game. A player new to Night Shift rates 0.

## Making the model and the reports again

The trained model comes with the repository (`models/model.json`), so none of this is needed to run a broadcast. On macOS, LightGBM needs the OpenMP runtime: `brew install libomp`.

```
uv run python -m deadlock_winprob.build_training_data   # data/ from the deadlock-api dump
uv run python -m deadlock_winprob.train_model           # models/ and docs/model-report.md
uv run python -m deadlock_winprob.fresh_test            # saved models on newer matches, no refit
uv run python -m deadlock_winprob.pregame_report        # docs/pregame-report.md
uv run python -m deadlock_winprob.night_shift_report    # docs/night-shift-calibration.md
uv run python -m deadlock_winprob.live_parity recordings/<match_id>.jsonl.gz --metadata-dir <dir>   # docs/live-parity.md
uv run python -m deadlock_winprob.swings_report recordings/*.jsonl.gz --metadata-dir <dir>          # docs/swings-report.md
uv run python -m deadlock_winprob.replay_parity --new 10   # docs/replay-parity.md, see Replays in how it works
```

The dump is in Vortex format, read with DuckDB's `httpfs` and `vortex` extensions (tested with DuckDB 2.0.1). DuckDB downloads them on the first run; offline before that, the tests that read Vortex files are skipped. The parity and swings reports read official match data from the dump, or from `/v1/matches/<match_id>/metadata` responses saved as `<dir>/<match_id>.json`.

## Repository layout

| path | what |
|---|---|
| `src/deadlock_winprob/features.py` | `GameState` and `features()`, the one feature function for training, live and replay |
| `dump.py`, `training_data.py`, `build_training_data.py` | reading the dumps, filters, split, training rows |
| `model.py`, `train_model.py`, `metrics.py`, `fresh_test.py` | time-varying logistic, LightGBM baseline, calibration, bootstrap metrics, model report |
| `live_events.py`, `live_state.py`, `live_runner.py`, `live_parity.py` | live feed client, game state from events, recording and replay, parity check |
| `swings.py`, `big_moments.py`, `card_timing.py`, `attribution.py`, `cards.py` | swing detection, the added cards, when a card may show on a delayed stream, exact cause split, card text |
| `delivery.py`, `stream_server.py`, `card_log.py`, `feed_clock.py`, `frontend/` | messages, stream delay and manual gate, what happened to each card, how late the feed is, overlay and caster panel |
| `start.py`, `sides.py`, `teams.py` | the start page, one program for the whole evening, and the check that the teams are on the right sides |
| `viewer.py`, `viewer_session.py`, `broadcasts.py`, `portraits.py`, `frontend/viewer/`, `samples/` | the match viewer and its sample match |
| `pregame.py`, `pregame_report.py`, `night_shift_report.py` | player ratings, the pre-game edge and the Night Shift correction |
| `cli.py`, `watch.py`, `find_match.py`, `doctor.py`, `session_report.py` | the `winprob` command for live sessions |
| `preflight.py`, `container.py`, `spectates.py`, `recorder.py` | opening a live match: the checks before it, the live-events container, the new matches of the hour, the recording |
| `files.py`, `web.py`, `static_files.py` | writing files whole, fetching web pages, serving our own |
| `replays.py`, `replay_parity.py` | full match replays through the live code, and their parity check |
| `Start.command`, `Start.bat`, `first_run.py` | the files to double-click, and what is missing before a live match |
| `server/` | the live-events server: its Dockerfile and patch, and `replay-events.patch`, which adds a route that reads replay files |
| `docs/` | how it works, this page, the reports, the README pictures and the Night Shift match ids (from the event pages of edl.gg, cross-checked with dlns-stats.co.uk) |
