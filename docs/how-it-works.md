# How it works

The short version is in the [README](../README.md).

```
training:  deadlock-api match dumps ─────────────────────> GameState ─┐
                                                                      ├─> features() ─> model ─> P(Team0 wins)
live:      spectator feed ─> patched live-events server ─> GameState ─┘                            │
                                                                                                   v
           Night Shift history ─> player ratings ─> pre-game edge (first 10 min) ──────────> shown %
                                                                                                   │
                                           swing detector (game-state %), causes ─> overlay.html, panel.html
```

One feature function serves training, live and replay, and a parity check compares live states with the official match data second by second.

## Model

- **Data.** One row per match and stats snapshot from the deadlock-api dumps: Ranked matches where both teams average Ascendant I or higher, every game update since the newest big patch, abandons and unscored games removed. The dump's last snapshot is dropped because it sits on the Core's death. Train and test are split by match, test being the newest 20%.
- **Features.** Net worth difference and ratio, kills, Guardians, Walkers, Base Guardians, Shrines, Patron phases, Mid Boss claims and time since the last one, heroes alive, the respawn wait of each team's dead heroes, and the twelve heroes. Each weight is a curve over game time, so a Walker can be worth more at 15 minutes than at 35. Almost no training match has a Walker down much before 9:00, or a lane Guardian still up long after 30:00, so there the curves would be guesses: before 9:00 a Walker keeps its 9:00 weight, from there it goes straight to its 12:00 weight, and after 30:00 a Guardian keeps its 30:00 weight. Every input flips sign when the teams are swapped, so the model has no side bias and the two teams always sum to 100%.
- **Heroes.** Each hero has its own weight at each time knot, measured at equal souls, objectives and time: what the hero adds beyond the game state, not its raw win rate. The model report has the table for every hero at 10, 20, 30 and 40 minutes.
- **Choice and calibration.** A logistic model beat LightGBM on validation (LightGBM gain -0.0048 [-0.0079, -0.0017]), so the logistic is used. Every feature group is kept only if its own validation gain has a bootstrap interval fully above 0: heroes (+0.017) and respawn wait (+0.0007) passed, soul spread within a team and souls by hero did not. Platt scaling is chosen by cross-fitting on validation halves.
- **Leakage.** Stats snapshots are stamped 2 s before the game state they hold, so training reads buildings, deaths and Mid Bosses at the same moment. Late respawns follow the Last Stand rule, which the dump's death durations leave out. Tests check that a row never changes when later events or the winner change.

## Swing cards and causes

The logistic's change in logit between two moments splits exactly into one term per input plus a time term ([attribution.py](../src/deadlock_winprob/attribution.py)). Terms are grouped into causes: Mid Boss, Shrine, Walker, Guardian, Base Guardians, Patron, Team fight, Respawns, Rift, Soul lead and Time, with each second's souls credited to that second's kills and buildings. The causes add up to the printed change.

- A fight makes one card, 20 seconds after its last kill or objective or once it has lasted 2 minutes, if it moved the probability by 8 points or more. The card covers the whole fight and names the objective that gave the most points, so a base push is one card. A lane Guardian names a card only when it gave the most points of all.
- A Patron always gets its card, in the second it falls: the match can end right after. It tells the fight up to there, even for a small change, during a Rejuvenator buff or just after another card. A card still on screen leaves at once to make room for it, and cards that were waiting come after it. The rest is measured from there.
- A Walker, a Shrine or a rift does not wait for the end of the fight. Its card goes out 10 seconds after it falls, if its team gained 8 points since the fight began, and the rest of the fight is measured from there. While a Mid Boss waits for its Rejuvenators, it waits too. Two Shrines that fall within 10 seconds share a card; one that falls later, but less than 40 seconds after a card, waits for the end of the fight.
- When the stream runs behind the feed, the program knows what comes next before the viewers see it. A card that would come 10 seconds after a Walker, a Shrine or a rift then shows 3 seconds after the last kill or objective, and one at the end of a fight 5 seconds after it, once the game is within a point of the probability on the card. It is never later than without a delay, and never before an earlier card. This takes about 7 seconds of delay for the first and 15 for the second; a shorter delay gives a part of it. It also takes a delay set with **Match** in this match: one typed by hand may be a few seconds too short, and a card must never come before what it tells. A shorter delay typed after that, or a feed that stops for 10 seconds, brings back the later times until **Match** is pressed again. The card and its probability stay those of the second it was decided in. A Patron, a Mid Boss, the end of lanes, a base defense and a Rejuvenator recap show as they are decided.
- A fight that names no objective goes on air only if it changed the favourite and moved the probability by 10 points or more, on the card too: "Buff Enjoyers Takes the Lead"; or if it moved it by 12 points or more and the team killed at least two heroes: "Buff Enjoyers Wins the Fight". The panel lists the others.
- A comeback over several fights gets one card, "Leviathan Comeback", when a fight ends with a team 20 points or more above its lowest since the last card, looking back 2 and a half minutes at most. If the fight ends less than 40 seconds after a card, the comeback goes out when they have passed. The team must have been under 45%. If it is now ahead, the card says "Takes the Lead". When an objective ends such a run within 30 seconds of a fight that had no card, its card counts from the start of that fight.
- A team that is nearly beaten and keeps its base gets one card, "Leviathan Holds the Base". It was at 25% or less, lost a Base Guardian, a Shrine or its Patron, and the first attacker died within 45 seconds of that. At least three attackers died within a minute, two more than the defenders who died since the building fell, and the team gained 3 points. The card goes out 10 seconds after the last death, also during a Rejuvenator buff, and counts from the team's lowest point since the building fell or the card before. It waits until no card aired for 15 seconds, and is dropped when that takes longer than 30 seconds after the last death. If the team is now ahead, the card says "Takes the Lead". A second one needs another building to fall. Only a late Rejuvenator recap waits for a base defense, 15 seconds. A fight still going on counts from it, so what it told is not told again, and a Walker or a Shrine taken in that fight counts from it too if its card still airs that way.
- A Mid Boss makes its own card once its Rejuvenators are picked up, so a steal is credited to the team that stole it. "Stolen" means the other team killed it and got fewer of the Rejuvenators. A Walker or a Shrine that falls while the buff runs gets its card like at any other time; everything else that starts then waits for the recap.
- A Mid Boss is measured a second way too, from the second before it dies, because points the other team won earlier in the same fight can hide it. If its team is 8 points up from there, its card goes out at once; at 5 points it goes out 30 seconds after the kill, and never later than 45. If the kill alone gave less, the fight that won it can count from 30 seconds after the kill: from the team's lowest point in the minute before it, at 8 points or more. A recap that follows counts from that card.
- Nothing goes on air before the End of lanes card, and two cards are at least 40 seconds apart, except around a base defense and a Rejuvenator recap (see below); only End of lanes makes no fight or objective wait. The other kinds of card, a base defense, a big fight, a comeback and a Mid Boss measured from its own second, wait for these but never make them wait, so a Walker can follow one of them sooner. No card starts before what the last one said: one that began earlier shows what its team gained since then, even a little. Only a Rejuvenator recap sums up its whole buff. The caster panel still lists the cards held back, with the reason.
- An End of lanes card goes out in the second the third of the six lane Guardians or the first Walker falls, from 6:00 on and at 14:00 at the latest, even during a fight, and what follows is measured from it, a Walker that falls in that second too. It sums up the laning phase. A Rejuvenator Buff Recap card sums up what happened during the buff (with the count when both teams got Rejuvenators), and an Unstable Rift card the fight around a secured rift. End of lanes and the Rejuvenator recap need no minimum; under 4 points the card shows the probability without a change. A recap under 8 points, or due less than 40 seconds after a card, goes out once no card aired for 15 seconds, and no other card waits for it. If the game ends or the feed misses some seconds first, it stays on the panel. A rift card airs only if it moved the probability by 8 points or more, else it stays on the panel as "small change". A rift is worth only about 5 points: when its team takes the lead with it, or came back as above, the card is named after the team and says under it who took the rift. When the team that took the rift is not the one that gained, there is no rift card, and the fight is judged by the rules above.
- The card names the event or its team, with the picture of the objective or the logo of the team in its middle, or the emblem of its side when it has no logo. It shows both teams' probability, what it was before, and the kills and souls of the fight; the caster panel shows the three largest causes in the team's favour with their points; causes against it are not listed, so they can add up to more than the swing. It also has a timeline of every kill and objective.

Thresholds, hold and cooldown times are in `config/swings.toml`; how long a card stays on screen (8 seconds) and where it stands are in `config/stream.toml`.

## The numbers

All of them come from the reports in this folder, with 95% intervals.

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

Calibration error (ECE) is how far the % shown is, on average, from how often teams really won: 0.013 is 1.3 points.

Two weights were changed after these numbers were measured, for an early Walker and for a lane Guardian still up after 30:00. That touches 11 of the 134,063 rows, and the loss on validation matches went from 0.5639 to 0.5637. The test matches were not opened again.

## Night Shift odds

At 0:00 the model already knows the heroes. Player ratings add who plays them: every player has a rating, in logit units, learned from the Night Shift history, game by game, so a game is only rated from the games before it. A side's strength is the mean of its six players' ratings by account id, so renamed teams, roster changes and stand-ins need no manual input. The rating difference is added to the model's logit at 0:00 and fades out linearly by 10:00, as the game state takes over. Cards are detected on the game state alone, so the fading edge never makes a card.

The model learned from ranked matches and is too cautious on Night Shift games, where a lead is turned into a win more often. There its logit, the player ratings included, is multiplied by 1.20 at 3 minutes, 1.42 at 10, 1.29 at 20, 1.32 at 30 and 1 from 40 minutes on, linear in between ([how it was measured](night-shift-calibration.md)).

Both are on only with the Night Shift switch of the start page, or `--pregame` from the terminal, and only for a match that is not in the public list and has at least 6 players with a Night Shift rating. The list holds only the top 200 matches, so the match mode in the feed counts too: anything but a private lobby turns them off. A live server built before this was added sends no mode, and then the list alone decides. Once on, they stay on through a reconnect. A recording gets them only if it was watched with them, or is in the Night Shift history. A private scrim with 6 rated players would still get them: turn them off for a private match that is not Night Shift.

## Live feed

The feed comes from the [deadlock-live-events](https://github.com/deadlock-api/deadlock-api/tree/master/live-events) server, built from `server/Dockerfile` with `server/live-events.patch`. The patch makes the server forward four game messages it otherwise drops: `boss_killed` (the final hit on every boss, including the Base Guardians, which are not sent as entities), `rejuv_status` (who picked up each Rejuvenator), `hud_announcement` (a rift appearing) and `team_msg` (a team securing a rift, or the Soul Urn). The first two feed the model; the last two only feed the Rift card and the panel. It also adds the match mode to the game rules, for the Night Shift odds. When Valve's servers stop answering, the patched server gives up on a request after 5 seconds without data, asks again for the same piece for about 10 minutes, so no second of the match is lost, and never takes a cut for the end of the match.

The client spectates a match once and connects and reconnects through its broadcast URL, holds the clock during pauses, and marks gaps instead of guessing through them. Every session is recorded, and a recording replays through the same code, so a broadcast can be rehearsed and every number reproduced.

## Overlay and caster panel

- `overlay.html`, a transparent OBS browser source showing swing cards, or the live odds as one line or as a small dial. Set the source to 1920x1080: cards are placed for that size. Cards can be held back to match the broadcast delay. If the broadcast runs ahead of Valve's spectator feed, cards arrive late, and the panel shows by how much.
- `panel.html`, the private caster panel: live probability and curve, swings with their causes and what happened to each card (goes out in, on air, aired, held, not shown or not sent), in how many places the overlay is open, a warning when the feed is late, each team's Rejuvenator buff, Soul Urn, stream delay, auto or manual sending, display mode and team names. Typing the clock seen on stream gives how far Valve's spectator feed is behind the broadcast.

Card pictures and the look are in `config/stream.toml`, and so are the delay, the display and the teams for the very first start: after that, what is set on the pages is kept in `data/`. Logos and pictures are in `frontend/assets/`; without them a card shows the team's name alone, and the time in place of the picture. Teams are picked for each side on the start page or the panel. Three come with the repo (`config/teams.json`); others are added once on the start page, with a logo, and the changed list is kept in `data/teams.json`. Anonymous spectating is limited to 6 matches per hour per IP; `doctor` shows how many are left.

## Match viewer

- **Sample match.** The page lists a recorded ranked match, without player names, that opens with no Docker, no spectate and no network.
- **Following a match.** Type its id for the odds, the curve with every kill, objective and swing, and the causes of each swing. Point at a mark to read what happened. This needs the live-events server above; the viewer starts its container if needed and never stops it.
- **Spectates.** If the match's broadcast is already open for somebody else, following it is free. Otherwise it takes one of the 6 an hour, counted together with `watch`, and the last two ask first. A match listed as Street Brawl or another mode the model does not know is refused.
- **Spoiler delay.** Holds back the whole page, the result included. It can be set before the match is opened, and is kept after a restart.
- **Night Shift odds.** Player ratings and the Night Shift correction. Off unless ticked, and never applied to a live match in the public list, to one that is not a private lobby, or to one with fewer than 6 rated players.
- **Teams.** Picked for each side from the same list.

Matches are saved in `recordings/viewer/` and can be opened again from the page. Hero portraits are fetched once each from the deadlock-api assets; without a connection the page shows initials.

## Replays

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
