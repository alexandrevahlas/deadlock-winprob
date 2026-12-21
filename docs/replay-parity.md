# Replay parity

Full match replays, read through the live code, against the training rows built from the dump for
the same matches. Regenerate with `uv run python -m deadlock_winprob.replay_parity`.

- Matches: 5,897, with 46,793 rows compared. Another 9 rows have no replay row at their second.
- The replay's winner agrees with the dump in all of them; a match where it does not is dropped and counted below.
- All counts equal (heroes alive, buildings, Mid Boss kills and claims): 45,979 rows (98.3%),
  and 46,640 (99.7%) within one second, since the dump keeps whole seconds.
- Clock: the souls fit best at the same second in 92.7% of matches, and within one second in 98.9%.

| gap at a row, replay against dump | mean | median | 95% | 99% | max |
|---|---|---|---|---|---|
| probability, points | 0.33 | 0.16 | 1.15 | 2.11 | 17.31 |
| probability from kills alone, points | 0.27 | 0.00 | 1.10 | 1.71 | 3.90 |
| net worth difference, souls | 28 | 0 | 103 | 454 | 4,227 |
| kill difference | 0.9 | 1.0 | 3.0 | 5.0 | 13.0 |

| input | rows that differ |
|---|---|
| heroes_alive | 715 |
| guardians | 16 |
| walkers | 13 |
| barrack_bosses | 6 |
| shrines | 4 |
| patrons | 3 |
| mid_boss_claims | 66 |
| mid_boss_kills | 2 |
| respawn_wait_s | 3,074 |
| since_mid_boss_claim_s | 1,187 |

## Known differences

- Kills: the dump's per-player kills do not always add up to the other team's deaths, while live kills
  do, so the kill difference is the input that differs most often.
- Mid Boss steals: the dump dates every claim at the kill. Live gives the claim to the team that made
  the kill and moves it when the other team picks up the last Rejuvenator, a few seconds later. Live is
  right for the second it shows. A training row that falls between the kill and the pickup already knows
  about the steal, a small look-ahead. The claims differ in the number of rows shown above.
- Whole seconds: the dump keeps whole seconds, so a death, respawn or building close to a second
  boundary can land one second apart.

| matches not compared | number |
|---|---|
| no longer on Valve's servers | 1,200 |
| no winner | 5 |
