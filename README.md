# deadlock-winprob

Live win probability for Deadlock esports broadcasts, built for Deadlock Night Shift.

<img src="docs/images/swing-cards.png" width="720" alt="Eight cards, each a half circle split between the two teams with both win probabilities under it: Walker Down, Takes the Lead, Wins the Fight, Comeback, Mid Boss Down, Patron Down, Rejuvenator Buff Recap and Unstable Rift">

- **On stream:** a card when a fight or an objective moves the odds. The dial and both % move from the odds before to the odds after.
- **For the caster:** a private page with the live odds and the reasons behind each swing.
- **Behind it:** a model trained on 17,015 ranked matches that reads the game every second. A team shown at 70% should win about 70% of the time.

The cards come from three recorded matches, under example team names; Leviathan and Buff Enjoyers did not play them.

## Start

1. Download this repository as a zip and open it, or clone it with git.
2. On a Mac, double-click `Start.command`. macOS blocks a downloaded file the first time: open System Settings, Privacy & Security, and press **Open Anyway**. `Start.bat` is the same for Windows, not tried yet.
3. The start page opens. Before a live match, it says what is missing, with a button for each: [Docker](https://www.docker.com/products/docker-desktop/), the live feed (about 5 minutes and 4 GB of free disk, once) and the past Night Shift results.

The program runs with [uv](https://docs.astral.sh/uv/), and `Start.command` asks before it installs it.

### For each match

<img src="docs/images/start-page.png" width="720" alt="The start page before a match: the two teams with their logos, the match id with the Open button between them, and under them the Night Shift switch, the stream delay, the link for OBS, a test card and a recorded match">

1. Pick the two teams. Amber is on the left.
2. Copy the overlay link into OBS as a browser source, 1920 by 1080, and press **Show a test card** to see where it lands.
3. Type the match id and press **Open the match**.
4. For the next match, type its id and press **Switch**. The delay and the OBS link stay.

- **No match to try it on?** Press **Play it**: a recorded match runs on the overlay and the panel, marked TEST. It needs no Docker and no network.
- **Night Shift game:** on by default. It adds the players' past results and corrects the odds. Public matches are never changed. Turn it off for a private match that is not Night Shift.
- **Stream delay:** the seconds your broadcast runs behind Valve's spectator feed, not behind the game. To find it during a match, type a game time a few seconds ahead and press **Match** when the stream shows it. If the broadcast is ahead of the feed, cards come late.
- **New matches:** 6 an hour from one connection.
- **A new version:** download the zip again, and copy over `data`, `recordings` and the `team-` pictures of `frontend/assets` from the old folder.

## What it shows

### Cards on stream

A card airs when a fight that took an objective moved the odds by 8 points or more: 10 seconds after a Walker, a Shrine or a rift, at the end of the fight for the rest. A fight without an objective airs if it changed the favourite and moved the odds by 10, or if it moved them by 12. A team that was under 45% and climbs 20 points over several fights gets a comeback card, and a Mid Boss gets one from 5 points, or from 8 counting the fight that won it. A team at 25% or less that loses a building of its base and then kills the attackers holds the base, from 3 points. One card sums up the lanes when the third Guardian or the first Walker falls, from 6:00 on, even after a small change; a Rejuvenator buff always gets one when it ends, counted from its Mid Boss card if there was one, and a rift gets one if its team gained 8, under the team's name if it came back or takes the lead with it. A Patron always gets its card, in the second it falls. What else starts while a buff runs waits for its recap, except a Walker or a Shrine. Two cards are at least 40 seconds apart, except that an objective never waits for a fight, a comeback or an early Mid Boss card, and a base defense or a buff's recap waits only 15 after another card. Nothing airs before the end of lanes. In 8 recorded matches that gave 3.6 cards on air per 10 minutes, up to 8.

The live odds can stay on screen instead: one line under the prize pool of the Night Shift stream, or a small dial above the minimap. They hide by themselves while the feed is late, so an old % does not stay on stream.

### Caster panel

The live odds and their curve, each swing with its causes in points, and what happened to every card: going out, on air, aired or held, and why. Cards go out by themselves, or wait for a click. The panel has no stream delay, but it follows Valve's spectator feed: casters who watch from inside the lobby see a fight before the panel does. The game clock in the dial says which moment the odds are for.

### Match viewer

<img src="docs/images/viewer.png" width="720" alt="The match viewer on the sample match: both teams' odds and heroes, the win probability curve with a mark for every kill, building and Mid Boss, and the list of swings with their causes">

One match on a page of its own, with nothing on stream: the curve with every kill, building and Mid Boss, and the causes of each swing. Click a hero to see what it adds to its team at 10, 20, 30 and 40 minutes. A spoiler delay holds everything back, the result included. A sample match opens with no network. The picture shows it under example team names; Leviathan and Cloud9 did not play it.

## How good is the %

On 4,254 matches it had not learned from, the favourite won 61% of the time before 10 minutes and 83% after 30. The % shown was on average about 1 point away from how often teams really won, and 2 points on the newest matches.

All numbers come from the reports in `docs/`, with 95% intervals.

| | |
|---|---|
| Training data | 17,015 Ascendant+ ranked matches since the newest big patch (134,063 game-state rows); test is the newest 4,254 matches |
| Test log loss | 0.550 [0.543, 0.558], vs 0.693 for 50/50 and 0.575 for net worth alone |
| Test calibration (ECE) | 0.013 [0.009, 0.024] |
| Fresh matches (1,441, newer than any used) | log loss 0.562 [0.548, 0.575], ECE 0.021, AUC 0.769 |
| Favourite wins | 61% of the time at 0 to 10 min, 69% at 10 to 20, 78% at 20 to 30, 83% after 30 |
| Night Shift games (56) | log loss 0.512 [0.451, 0.577], favourite wins 77% |
| Pre-game odds (111 Night Shift games after 2026-10-01) | favourite wins 68.5% with player ratings vs 53.2% from heroes alone; log loss gain 0.095 [0.008, 0.175] |
| Swing cards (8 recorded matches) | 50 of the 51 causes the match data can check match it (58 cards on air, 22 held back); 3.6 cards on air per 10 minutes, up to 8 |
| Live parity (8 recorded matches) | at most 2.3 points of probability between live and official states at stats snapshots; winner right in 8 of 8 |

What to know before trusting a number:

- **It learned from ranked games.** On Night Shift games it was too cautious: between 10 and 30 minutes, favourites above 60% were shown at 78% and won 84%. A correction for those games gains 0.015 [0.005, 0.025] log loss on 125 newer ones. Its values are frozen until the first events of January 2027 check them. Other organised games get no correction.
- **Night Shift samples are small:** 56 games for the model, 111 for the odds before the game. The intervals are wide.
- **The test set was seen once** before the calibration rule was final. On matches newer than any used, the log loss is 0.012 worse.
- **Joined late,** a match misses the Mid Boss and Base Guardian kills from before.
- **Two weights changed after these numbers were measured:** a Walker before 12:00 and a lane Guardian still up after 30:00. That touches 11 of the 134,063 training rows, and the log loss on the validation matches stays the same (0.5639 before, 0.5637 after). The test matches were not used again.

More in [how it works](docs/how-it-works.md#known-limits).

## How it works

```
training:  deadlock-api match dumps ─────────────────────> GameState ─┐
                                                                      ├─> features() ─> model ─> P(Team0 wins)
live:      spectator feed ─> patched live-events server ─> GameState ─┘                            │
                                                                                                   v
           Night Shift history ─> player ratings ─> pre-game edge (first 10 min) ──────────> shown %
                                                                                                   │
                                           swing detector (game-state %), causes ─> overlay.html, panel.html
```

One feature function serves training, live and replay, and a parity check compares live states with the official match data second by second. The model is a logistic whose weights change over game time, so a change in the odds splits exactly into causes: a Walker, a team fight, the soul lead. It beat LightGBM on validation.

[How it works](docs/how-it-works.md) has the model, the causes, the rules for cards, the Night Shift odds and the live feed. The reports: [model](docs/model-report.md), [fresh test](docs/fresh-test.md), [swings](docs/swings-report.md), [pre-game](docs/pregame-report.md), [Night Shift calibration](docs/night-shift-calibration.md), [live parity](docs/live-parity.md), [replay parity](docs/replay-parity.md), [training data](docs/training-data.md).

## For developers

The live feed is a Docker image built from `server/Dockerfile`. The start page builds it, and `uv run winprob doctor` prints the command when it is missing. It runs in a container that only this computer can reach.

### Commands

```
uv run winprob start                        # the start page, http://localhost:8765
uv run winprob doctor                       # Docker, image, model, hero names, new matches left, disk
uv run winprob find --top                   # the live matches with the highest match score
uv run winprob find --player <name>         # Steam id, profile URL, vanity name or a name in streamers.toml
uv run winprob watch <match_id>             # one match with its panel; --pregame for Night Shift games
uv run winprob viewer                       # the match viewer alone, http://localhost:8780
uv run winprob session-report <match_id>    # cards, notes, stream offset and the official result
uv run pytest -q
```

Every broadcast is recorded in `recordings/`, and a recording plays through the same code:

```
uv run python -m deadlock_winprob.stream_server --recording <recording> --speed 4   # --from 12:34 starts at that game time
uv run winprob viewer --recording <recording> --speed 4
```

Thresholds and times for cards are in `config/swings.toml`; the look of the cards is in `config/stream.toml`. The delay, the display and the teams in that file count only for the very first start: after that, what is set on the pages is kept in `data/`.

### Pre-game ratings

```
uv run python -m deadlock_winprob.pregame fetch     # data/pregame/dlns_games.json from dlns-stats.co.uk
uv run python -m deadlock_winprob.pregame ratings   # data/pregame/ratings.json
```

Fetch before a broadcast, never during a game. A player new to Night Shift rates 0.

### Making the model and the reports again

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

### Repository layout

| path | what |
|---|---|
| `src/deadlock_winprob/features.py` | `GameState` and `features()`, the one feature function for training, live and replay |
| `dump.py`, `training_data.py`, `build_training_data.py` | reading the dumps, filters, split, training rows |
| `model.py`, `train_model.py`, `metrics.py`, `fresh_test.py` | time-varying logistic, LightGBM baseline, calibration, bootstrap metrics, model report |
| `live_events.py`, `live_state.py`, `live_runner.py`, `live_parity.py` | live feed client, game state from events, recording and replay, parity check |
| `swings.py`, `attribution.py`, `cards.py` | swing detection, exact cause split, card text |
| `delivery.py`, `stream_server.py`, `card_log.py`, `feed_clock.py`, `frontend/` | messages, stream delay and manual gate, what happened to each card, how late the feed is, overlay and caster panel |
| `start.py`, `sides.py`, `teams.py` | the start page, one program for the whole evening, and the check that the teams are on the right sides |
| `viewer.py`, `viewer_session.py`, `broadcasts.py`, `portraits.py`, `frontend/viewer/`, `samples/` | the match viewer and its sample match |
| `pregame.py`, `pregame_report.py`, `night_shift_report.py` | player ratings, the pre-game edge and the Night Shift correction |
| `cli.py`, `watch.py`, `find_match.py`, `doctor.py`, `session_report.py` | the `winprob` command for live sessions |
| `replays.py`, `replay_parity.py` | full match replays through the live code, and their parity check |
| `Start.command`, `Start.bat`, `first_run.py` | the files to double-click, and what is missing before a live match |
| `server/` | the live-events server: its Dockerfile and patch, and `replay-events.patch`, which adds a route that reads replay files |
| `docs/` | how it works, the reports, the README pictures and the Night Shift match ids |

## Data sources

- Match data: the [deadlock-api](https://deadlock-api.com) match dumps and patch list.
- Live feed: [deadlock-live-events](https://github.com/deadlock-api/deadlock-api/tree/master/live-events), MIT licensed, with the patch in `server/`.
- Night Shift match ids (`docs/dlns-match-ids.csv`): [edl.gg](https://edl.gg) event pages, cross-checked with [dlns-stats.co.uk](https://dlns-stats.co.uk).
- Night Shift history for the player ratings (teams, rosters, results): [dlns-stats.co.uk](https://dlns-stats.co.uk).
- Card icons: Valve's, from Deadlock, copied from the deadlock-api assets and the [Deadlock wiki](https://deadlock.wiki).
- Hero portraits in the viewer: Valve's, fetched from the deadlock-api assets when a match is shown.
- Team logos: each team's own, from its page on [edl.gg](https://edl.gg).
- Fonts: Poppins and Barlow Condensed, under the SIL Open Font License (`frontend/fonts/`).

## License

MIT, see [LICENSE](LICENSE). The bundled fonts keep their own SIL Open Font License. The license does not cover the Deadlock icons, which belong to Valve, or the team logos, which belong to their teams.
