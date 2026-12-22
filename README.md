# deadlock-winprob

Live win probability for Deadlock esports broadcasts, built for Deadlock Night Shift.

A calibrated model reads the game state every second from Valve's spectator feed and estimates the probability that each team wins. When an objective or a Mid Boss moves that probability by 10 points or more, or a fight changes the favourite, a small card appears on stream ("Walker Down", 56% to 44%, up from 32%) and the caster panel shows why, split into causes with their points. Before the first fight, Night Shift games can also start from each roster's tournament history instead of 50/50.

<img src="docs/images/swing-cards.png" width="720" alt="Eight cards, each a half circle split between the two teams with both win probabilities under it: Walker Down, Takes the Lead, Patron Down, Mid Boss Down, two Rejuvenator Buff Recaps, Unstable Rift and End of Lanes">

The cards come from three recorded matches, shown under example team names; Leviathan and Buff Enjoyers did not play them. The Deadlock pictures belong to Valve and the team logos to their teams.

The model is judged on calibration as well as accuracy: a team shown at 70% should win about 70% of the time. Training, live and replay all go through one feature function, and a parity check compares live states with the official match data second by second.

## Results

All numbers come from the reports in `docs/`, with 95% intervals from match-level bootstrap resamples.

| | |
|---|---|
| Training data | 17,015 Ascendant+ ranked matches since the newest big patch (134,063 game-state rows); test is the newest 4,254 matches |
| Test log loss | 0.550 [0.543, 0.558], vs 0.693 for 50/50 and 0.575 for net worth alone |
| Test calibration (ECE) | 0.013 [0.009, 0.024] |
| Fresh matches (1,441, newer than any used) | log loss 0.562 [0.548, 0.575], ECE 0.021, AUC 0.769 |
| Favourite wins | 61% of the time at 0 to 10 min, 69% at 10 to 20, 78% at 20 to 30, 83% after 30 |
| Night Shift games (56) | log loss 0.512 [0.451, 0.577], favourite wins 77% |
| Pre-game odds (111 Night Shift games after 2026-10-01) | favourite wins 68.5% with player ratings vs 53.2% from heroes alone; log loss gain 0.095 [0.008, 0.175] |
| Swing cards (8 recorded matches) | all 33 causes the match data can confirm match it (10 cards on air, 23 held back); 0.5 to 2.5 cards on air per 10 minutes |
| Live parity (8 recorded matches) | at most 2.3 points of probability between live and official states at stats snapshots; winner right in 8 of 8 |

The ranking of the models holds on the fresh matches: the model with heroes beats the game state alone, which beats net worth alone (log loss 0.562, 0.573, 0.584).

Details: [model report](docs/model-report.md), [fresh test](docs/fresh-test.md), [swings report](docs/swings-report.md), [pre-game report](docs/pregame-report.md), [Night Shift calibration](docs/night-shift-calibration.md), [live parity](docs/live-parity.md), [replay parity](docs/replay-parity.md), [training data](docs/training-data.md).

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

### Model

- **Data.** One row per match and stats snapshot from the deadlock-api dumps: Ranked matches where both teams average Ascendant I or higher, every game update since the newest big patch, abandons and unscored games removed. The dump's last snapshot is dropped because it sits on the Core's death. Train and test are split by match, test being the newest 20%.
- **Features.** Net worth difference and ratio, kills, Guardians, Walkers, Base Guardians, Shrines, Patron phases, Mid Boss claims and time since the last one, heroes alive, the respawn wait of each team's dead heroes, and the twelve heroes. Each weight is a curve over game time, so a Walker can be worth more at 15 minutes than at 35. Every input flips sign when the teams are swapped, so the model has no side bias and the two teams always sum to 100%.
- **Heroes.** Each hero has its own weight at each time knot, measured at equal souls, objectives and time: what the hero adds beyond the game state, not its raw win rate. The model report has the table for every hero at 10, 20, 30 and 40 minutes.
- **Choice and calibration.** A logistic model beat LightGBM on validation (LightGBM gain -0.0048 [-0.0079, -0.0017]), so the logistic is used. Every feature group is kept only if its own validation gain has a bootstrap interval fully above 0: heroes (+0.017) and respawn wait (+0.0007) passed, soul spread within a team and souls by hero did not. Platt scaling is chosen by cross-fitting on validation halves.
- **Leakage.** Stats snapshots are stamped 2 s before the game state they hold, so training reads buildings, deaths and Mid Bosses at the same moment. Late respawns follow the Last Stand rule, which the dump's death durations leave out. Tests check that a row never changes when later events or the winner change.

### Swing cards and causes

The logistic's change in logit between two moments splits exactly into one term per input plus a time term ([attribution.py](src/deadlock_winprob/attribution.py)). Terms are grouped into causes: Mid Boss, Shrine, Walker, Guardian, Base Guardians, Patron, Team fight, Respawns, Rift, Soul lead and Time, with each second's souls credited to that second's kills and buildings. The causes add up to the printed change.

- A fight makes one card, 20 seconds after its last kill or objective or once it has lasted 2 minutes, if it moved the probability by 10 points or more. The card covers the whole fight and names the objective that gave the most points, or the Patron if it fell, so a base push is one card and two traded Walkers are none.
- A fight that took no objective (lane Guardians do not count) goes on air only if it changed the favourite by 20 points or more: "Buff Enjoyers Takes the Lead". The panel lists the others.
- A Mid Boss makes its own card once its Rejuvenators are picked up, so a steal is credited to the team that stole it. "Stolen" means the other team killed it and got fewer of the Rejuvenators. What starts while the buff runs is covered by its recap.
- Nothing goes on air before the End of lanes card, and two cards are at least 60 seconds apart. The caster panel still lists the cards held back, with the reason.
- An End of lanes card sums up the laning phase, a Rejuvenator Buff Recap card what happened during the buff (with the count when both teams got Rejuvenators), and an Unstable Rift card the fight around a secured rift.
- The card names the event and shows both teams' probability, what it was before, and the kills and souls of the fight; the caster panel shows the three largest causes in the team's favour with their points; causes against it are not listed, so they can add up to more than the swing. It also has a timeline of every kill and objective.

Thresholds, hold and cooldown times are in `config/swings.toml`; how long a card stays on screen (8 seconds) and where it stands are in `config/stream.toml`.

### Night Shift odds

At 0:00 the model already knows the heroes. Player ratings add who plays them: every player has a rating, in logit units, learned from the Night Shift history, game by game, so a game is only rated from the games before it. A side's strength is the mean of its six players' ratings by account id, so renamed teams, roster changes and stand-ins need no manual input. The rating difference is added to the model's logit at 0:00 and fades out linearly by 10:00, as the game state takes over. Cards are detected on the game state alone, so the fading edge never makes a card.

The model learned from ranked matches and is too cautious on Night Shift games, where a lead is turned into a win more often. There its logit, the player ratings included, is multiplied by 1.20 at 3 minutes, 1.42 at 10, 1.29 at 20, 1.32 at 30 and 1 from 40 minutes on, linear in between ([how it was measured](docs/night-shift-calibration.md)).

Both are on only with `--pregame`, and only for a match that is not in the public list and has at least 6 players with a Night Shift rating. The list holds only the top 200 matches, so the match mode in the feed counts too: anything but a private lobby turns them off. A live server built before this was added sends no mode, and then the list alone decides. Once on, they stay on through a reconnect. A recording gets them only if it was watched with them, or is in the Night Shift history. A private scrim with 6 rated players would still get them: use `--pregame` for Night Shift games only.

### Live feed

The feed comes from the [deadlock-live-events](https://github.com/deadlock-api/deadlock-api/tree/master/live-events) server, built with `server/live-events.patch`. The patch makes the server forward four game messages it otherwise drops: `boss_killed` (the final hit on every boss, including the Base Guardians, which are not sent as entities), `rejuv_status` (who picked up each Rejuvenator), `hud_announcement` (a rift appearing) and `team_msg` (a team securing a rift, or the Soul Urn). The first two feed the model; the last two only feed the Rift card and the panel. It also adds the match mode to the game rules, for the Night Shift odds. When Valve's servers stop answering, the patched server gives up on a request after 5 seconds without data, asks again for the same piece for about 10 minutes, so no second of the match is lost, and never takes a cut for the end of the match.

The client spectates a match once and connects and reconnects through its broadcast URL, holds the clock during pauses, and marks gaps instead of guessing through them. Every session is recorded, and a recording replays through the same code, so a broadcast can be rehearsed and every number reproduced.

## Running a broadcast

Clone this repository with git, or download it as a zip, then double-click `Start.command` on a Mac, or `Start.bat` on Windows. It asks before it installs [uv](https://docs.astral.sh/uv/), the only thing it needs, and opens the start page. A line there says what is missing before a live match, with a button that gets it: [Docker](https://www.docker.com/products/docker-desktop/), the live feed (built once from `server/Dockerfile`, in about 5 minutes) and the past Night Shift results.

- **On a Mac**, a file that was downloaded is blocked the first time: open System Settings, Privacy & Security, and press Open Anyway.
- **On Windows** it was not tried yet.
- **A new version** gets an Update button in a clone on its `main` branch, as long as no file was changed by hand. A copy from a zip has no such button: download it again, and copy over `data`, `recordings` and the `team-` pictures of `frontend/assets` from the old one.

From a terminal, the same is:

```
uv run winprob start                        # http://localhost:8765
```

The live feed runs in a container that only this computer can reach.

The start page opens a match by its id, goes from one match to the next, and has the teams, the stream delay, the link for OBS, a test card and a recorded match to try everything with. When the players last played for the other side's team, or for a team that is not picked, the start page and the panel say so; nothing changes on stream by itself. The panel, the overlay and the match viewer below run with it.

The same from the terminal, one match at a time:

```
uv run winprob doctor                       # Docker, image, model, hero names, spectates left, disk
uv run winprob find --top                   # the live matches with the highest match score
uv run winprob find --player <name>         # Steam id, profile URL, vanity name or a name in streamers.toml
uv run winprob watch <match_id>             # add --pregame for Night Shift games
uv run winprob session-report <match_id>    # cards, notes, stream offset and the official result
```

`watch` starts the live-events container if needed, spectates the match, records it to `recordings/<match_id>.jsonl.gz`, and serves two pages. It opens the panel only, because a browser tab with the overlay would count as the stream:

- `overlay.html`, a transparent OBS browser source showing swing cards or a one-line odds bar. Set the source to 1920x1080: cards are placed for that size. Cards can be held back to match the broadcast delay. If the broadcast runs ahead of Valve's spectator feed, cards arrive late, and the panel shows by how much.
- `panel.html`, the private caster panel: live probability and curve, swings with their causes and what happened to each card (goes out in, on air, aired, held, not shown or not sent), in how many places the overlay is open, a warning when the feed is late, each team's Rejuvenator buff, Soul Urn, stream delay, auto or manual sending, display mode and team names. Typing the clock seen on stream gives how far Valve's spectator feed is behind the broadcast.

Team names, logos, card pictures, delay and display mode are in `config/stream.toml`. Logos and pictures are in `frontend/assets/`; without them a card shows the team's name alone, and the time in place of the picture. Teams are picked for each side on the start page or the panel. Three come with the repo (`config/teams.json`); others are added once on the start page, with a logo, and the changed list is kept in `data/teams.json`. Anonymous spectating is limited to 6 matches per hour per IP; `doctor` shows how many are left.

To rehearse on a recording:

```
uv run python -m deadlock_winprob.stream_server --recording <recording> --speed 4
```

## Match viewer

An optional page for a caster to follow one match by its id, with nothing on stream. It runs with `start`, or beside `watch`.

```
uv run winprob viewer                       # http://localhost:8780
uv run winprob viewer --recording <recording> --speed 4
```

<img src="docs/images/viewer.png" width="720" alt="The match viewer on the sample match: both teams' odds and heroes, the win probability curve with a mark for every kill, building and Mid Boss, and the list of swings with their causes">

The picture shows the sample match under example team names; Leviathan and Cloud9 did not play it.

- **Sample match.** The page lists a recorded ranked match, without player names, that opens with no Docker, no spectate and no network.
- **Following a match.** Type its id for the odds, the curve with every kill, objective and swing, and the causes of each swing. Point at a mark to read what happened. This needs the live-events server above; the viewer starts its container if needed and never stops it.
- **Spectates.** If the match's broadcast is already open for somebody else, following it is free. Otherwise it takes one of the 6 an hour, counted together with `watch`, and the last two ask first. A match listed as Street Brawl or another mode the model does not know is refused.
- **Spoiler delay.** Holds back the whole page, the result included. It can be set before the match is opened, and is kept after a restart.
- **Night Shift odds.** Player ratings and the Night Shift correction. Off unless ticked, and never applied to a live match in the public list, to one that is not a private lobby, or to one with fewer than 6 rated players.
- **Teams.** Picked for each side from the same list.

Matches are saved in `recordings/viewer/` and can be opened again from the page. Hero portraits are fetched once each from the deadlock-api assets; without a connection the page shows initials.

## Pre-game ratings

```
uv run python -m deadlock_winprob.pregame fetch     # data/pregame/dlns_games.json from dlns-stats.co.uk
uv run python -m deadlock_winprob.pregame ratings   # data/pregame/ratings.json
uv run python -m deadlock_winprob.pregame_report    # docs/pregame-report.md
uv run python -m deadlock_winprob.night_shift_report   # docs/night-shift-calibration.md, after build_training_data
```

Fetch before a broadcast, never during a game. A player new to Night Shift rates 0.

## Reproducing the model

The trained model comes with the repository (`models/model.json`), so none of this is needed to run a broadcast or the viewer. On macOS, LightGBM needs the OpenMP runtime: `brew install libomp`.

```
uv run python -m deadlock_winprob.build_training_data   # data/ from the deadlock-api dump
uv run python -m deadlock_winprob.train_model           # models/ and docs/model-report.md
uv run python -m deadlock_winprob.fresh_test            # saved models on newer matches, no refit
uv run pytest -q
```

The dump is in Vortex format, read with DuckDB's `httpfs` and `vortex` extensions (tested with DuckDB 2.0.1). DuckDB downloads them on the first run, which needs the network; offline before that, the tests that read Vortex files are skipped.

The other reports:

```
uv run python -m deadlock_winprob.live_runner record <match_id>     # recordings/<match_id>.jsonl.gz
uv run python -m deadlock_winprob.live_runner replay <recording> --fast
uv run python -m deadlock_winprob.live_parity recordings/<match_id>.jsonl.gz --metadata-dir <dir>   # docs/live-parity.md
uv run python -m deadlock_winprob.swings_report recordings/*.jsonl.gz --metadata-dir <dir>          # docs/swings-report.md
uv run python -m deadlock_winprob.replay_parity --new 10             # docs/replay-parity.md
```

`live_runner` prints one JSON line per second: game time, features, `p_team0`, and the Mid Boss, rift and Soul Urn state shown on stream. Missing ticks give a gap row, and the last row holds the winner once a Core falls. The parity and swings reports read official match data from the dump, or from `/v1/matches/<match_id>/metadata` responses saved as `<dir>/<match_id>.json` for matches the dump does not have yet.

`replay_parity` reads full match replays, which Valve deletes after about 30 days, through the live code and compares them with the training rows. It needs a second build of the live-events server that can read replay files. In a checkout of deadlock-api:

```
git clone https://github.com/deadlock-api/deadlock-api.git && cd deadlock-api
git checkout ac4ed357cb99c5efacb77c0f114c5cfe7bd8a1bf
git apply /path/to/deadlock-winprob/server/live-events.patch
git apply /path/to/deadlock-winprob/server/replay-events.patch
docker build -f live-events/Dockerfile -t live-events-replay:local .
```

Then, from this repository:

```
mkdir -p data/replay/files
docker run -d --name live-events-replay -p 127.0.0.1:3100:3000 -v "$PWD/data/replay/files:/replays:ro" live-events-replay:local
```

## Repository layout

| path | what |
|---|---|
| `src/deadlock_winprob/features.py` | `GameState` and `features()`, the one feature function for training, live and replay |
| `dump.py`, `training_data.py`, `build_training_data.py` | reading the dumps, filters, split, training rows |
| `model.py`, `train_model.py`, `metrics.py`, `fresh_test.py` | time-varying logistic, LightGBM baseline, calibration, bootstrap metrics, model report |
| `live_events.py`, `live_state.py`, `live_runner.py`, `live_parity.py` | live feed client, game state from events, recording and replay, parity check |
| `swings.py`, `attribution.py`, `cards.py` | swing detection, exact cause split, card text |
| `delivery.py`, `stream_server.py`, `card_log.py`, `feed_clock.py`, `frontend/` | messages, stream delay and manual gate, what happened to each card, how late the feed is, overlay and caster panel |
| `viewer.py`, `viewer_session.py`, `broadcasts.py`, `portraits.py`, `frontend/viewer/`, `samples/` | the match viewer and its sample match |
| `pregame.py`, `pregame_report.py`, `night_shift_report.py` | player ratings, the pre-game edge and the Night Shift correction |
| `cli.py`, `watch.py`, `find_match.py`, `doctor.py`, `session_report.py` | the `winprob` command for live sessions |
| `replays.py`, `replay_parity.py` | full match replays through the live code, and their parity check |
| `Start.command`, `Start.bat`, `first_run.py` | the files to double-click, and what is missing before a live match |
| `server/` | the live-events server: its Dockerfile and patch, and `replay-events.patch`, which adds a route that reads replay files |
| `docs/` | reports, the README picture and the Night Shift match ids |

## Known limits

- The test set was seen once before the calibration rule was final, so it is no longer untouched. On test, Platt scaling slightly worsens ECE (0.013 vs 0.009 uncalibrated), which the report flags.
- On matches newer than any used, the model loses 0.012 log loss against the test set. Part of the calibration gap (ECE 0.021 vs 0.013) is side imbalance: Team0 won 52.1% of these matches, and even a constant 50% has an ECE of 0.021 there. The model treats both sides the same by design, so it cannot follow that.
- The % is calibrated on ranked games. On Night Shift games it was too cautious: favourites above 60% between 10 and 30 minutes were shown at 78% and won 84%. A correction for those games alone was fitted on 512 of them and gains 0.015 [0.005, 0.025] log loss on 125 newer ones. Its values are frozen until the first events of January 2027 check them. Other organised games get no correction.
- The player ratings were checked on 111 games before the start and 45 during the game: intervals are wide. Their fade time (10 minutes) has no held-out check.
- Training rows exist only at the dump's stats snapshots (every 3 minutes, then 5). Training on every second of full match replays, and five inputs meant for fights (health, Rejuvenator, rift, urn, souls on living heroes), did not beat the current model on validation matches.
- Rifts are not a model input: the training dump has no rift data. A rift moves the probability only through the souls it gives, which the panel credits to the Rift cause.
- A stream joined late misses Mid Boss and Base Guardian kills that happened before the join. Spectating is rate limited to 6 matches per hour per IP.
- The logistic sees team differences, so it cannot tell six alive against five from two against one; LightGBM can, but did not do better.

The full list is kept with each report.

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
