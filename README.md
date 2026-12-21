# deadlock-winprob

A live win probability engine for Deadlock esports broadcasts. A model trained on match data from the deadlock-api dumps estimates, at any moment of a match, the probability that each team wins. It is evaluated on calibration as well as accuracy, so that a displayed 70% means the team wins about 70% of the time. During a broadcast the same feature code that was used for training reads the live event stream from the deadlock-api live-events server and updates the estimate as the match unfolds.

## Setup

Install [uv](https://docs.astral.sh/uv/). On macOS, LightGBM also needs the OpenMP runtime: `brew install libomp`.

```
uv run python -m deadlock_winprob.build_training_data   # data/ from the deadlock-api dump
uv run python -m deadlock_winprob.train_model           # models/ and docs/model-report.md
uv run pytest -q
```

The dump is in Vortex format, read with DuckDB's `httpfs` and `vortex` extensions (tested with DuckDB 2.0.1). DuckDB downloads them on the first run, which needs the network; offline before that, the tests that read Vortex files are skipped.

## Live feed

The live feed reads the [deadlock-live-events](https://github.com/deadlock-api/deadlock-api/tree/master/live-events) server, built with `server/live-events.patch`. The patch makes the server forward two game messages it otherwise drops: `boss_killed` (who landed the final hit on every boss, including the Base Guardians, which are not sent as entities) and `rejuv_status` (who picked up each Rejuvenator). The model needs both: Base Guardians are a feature, and a Mid Boss steal is a kill by one team and a claim by the other. It also forwards `hud_announcement` (HUD announcements, such as a rift appearing) and `team_msg` (team messages, such as a team securing a rift with its souls, or the Soul Urn), which feed the Rift card and never the model.

```
git clone https://github.com/deadlock-api/deadlock-api.git && cd deadlock-api
git checkout ac4ed357cb99c5efacb77c0f114c5cfe7bd8a1bf
git apply /path/to/deadlock-winprob/server/live-events.patch
docker build -f live-events/Dockerfile -t live-events-patched:local \
  --label winprob.patch=$(shasum -a 256 /path/to/deadlock-winprob/server/live-events.patch | cut -d" " -f1) .
docker run -d --name live-events-patched -p 3000:3000 live-events-patched:local
```

Then, from this repository:

```
uv run python -m deadlock_winprob.live_runner live <match_id>              # one JSON line per second
uv run python -m deadlock_winprob.live_runner record <match_id>            # recordings/<match_id>.jsonl.gz
uv run python -m deadlock_winprob.live_runner replay <recording> --fast    # same output from a recording
uv run python -m deadlock_winprob.live_parity recordings/<match_id>.jsonl.gz --metadata-dir <dir>   # docs/live-parity.md
```

Each row holds `t_s`, `joined_at_s` (Mid Boss and Base Guardian kills before it are unknown), the features, `p_team0` and `mid_bosses` (each Mid Boss's killer, Rejuvenator pickups per team, claimer, revives used and buff window end), `rifts` (when each appeared, when and by which team it was secured, and the rift souls per team) and `urns` (each Soul Urn's pickup, team, return and souls); these are shown on stream, never a model input. Missing ticks give a `gap_from_s` / `gap_to_s` row, and the last row is `{"end": true}` with the `winner` once a Core falls, or the `error` if the stream stopped early.

Live match ids come from `https://api.deadlock-api.com/v1/matches/active`. Anonymous spectating is limited to 6 matches per hour per IP, so the client spectates a match once and connects and reconnects through its broadcast URL; `--broadcast-url` skips spectating. The parity check reads official match data from the dump, or from `/v1/matches/<match_id>/metadata` responses saved as `<dir>/<match_id>.json` for matches the dump does not have yet.

## Swing cards

A building or Mid Boss makes a card the moment it falls if the team that took it gained at least 10 points since the fight began (a Mid Boss waits for its Rejuvenator pickups, so a steal is credited to the right team). A fight (kills, hero deaths, buildings, Mid Boss) that made no such card and moved the win probability by at least 10 points makes one card when it ends. Its change in the model's logit splits exactly into one term per input plus a time term, grouped into causes (Mid Boss, Shrine, Walker, Guardian, Base Guardians, Patron, Team fight, Respawns, Rift, Soul lead, Time). The card names what happened in the fight, and the caster panel shows the top 3 causes with their points, with each second's souls credited to that second's kills and buildings, plus a timeline of every kill and objective. A rift makes an Unstable Rift card for the team that secured it, covering the fight around it, once that fight is over. Defaults are in `config/swings.toml` and `config/stream.toml`.

```
uv run python -m deadlock_winprob.stream_server --match-id <match_id>
uv run python -m deadlock_winprob.stream_server --recording <recording> --speed 4
uv run python -m deadlock_winprob.swings_report recordings/*.jsonl.gz --metadata-dir <dir>   # docs/swings-report.md
```

The server prints two addresses: `overlay.html` is a transparent OBS browser source showing swing cards or a one-line odds bar, and `panel.html` is the private caster panel (live probability and curve, swings with their causes, Rejuvenator buff, Soul Urn, stream delay, auto or manual sending, display mode, team names). The panel gets every message at once; the overlay gets them after the stream delay.

## Pre-game odds

At 0:00 the model already knows the heroes. Pre-game odds add who plays them: every player has a rating learned from the Deadlock Night Shift history, game by game, so a game is only rated from the games before it (a replayed DLNS game too). A side's strength is the mean of its six players' ratings, by account id, so renamed teams, roster changes and stand-ins need nothing. The rating difference is added to the model's logit at 0:00 and fades out linearly by 10:00, as the game state takes over. Live rosters come from the feed's player accounts. It is on only with `--pregame` (for Night Shift games: the ratings come from tournament results, not public games), and the panel says whether it is on. Swings are detected on the game state alone, so the fading edge never makes a card; a card prints the probability on screen, and the panel lists the edge's change as the "Pre-game edge" cause.

```
uv run python -m deadlock_winprob.pregame fetch     # data/pregame/dlns_games.json from dlns-stats.co.uk
uv run python -m deadlock_winprob.pregame ratings   # data/pregame/ratings.json
uv run winprob watch <match_id> --pregame           # also --pregame on stream_server and live_runner
uv run python -m deadlock_winprob.pregame_report    # docs/pregame-report.md
```

## Live test kit

```
uv run winprob doctor                       # Docker, image, model, hero names, spectates left, disk
uv run winprob find --top                   # the live matches with the highest match score
uv run winprob find --player <steam id, profile URL, vanity name or a name in streamers.toml>
uv run winprob watch <match_id>             # or --player <name>
uv run winprob session-report <match_id>    # cards, notes, stream offset and the official result
```

`watch` starts the live-events container if needed, spectates the match once, records it to `recordings/<match_id>.jsonl.gz`, serves the overlay and the caster panel, and opens both. Ctrl-C stops it and keeps the recording. The panel shows our game clock: typing the clock seen on stream into "stream clock" gives how far our feed (Valve's spectator stream) is behind the stream. The note buttons save the game time, wall time, current probability and last card to `recordings/<match_id>.notes.jsonl`. `streamers.toml` (see `streamers.example.toml`, not committed) maps names to Steam accounts.

## Data sources

- Match data: the [deadlock-api](https://deadlock-api.com) match dumps and patch list.
- Deadlock Night Shift match ids (docs/dlns-match-ids.csv): [edl.gg](https://edl.gg) event pages, cross-checked with [dlns-stats.co.uk](https://dlns-stats.co.uk).
- Deadlock Night Shift history for the pre-game ratings (teams, rosters, results): [dlns-stats.co.uk](https://dlns-stats.co.uk).
