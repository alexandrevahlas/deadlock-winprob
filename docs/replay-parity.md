# Replay parity

Full match replays, read through the live code, against the training rows built from the dump, at
every training row of the same matches. Regenerate with `uv run python -m deadlock_winprob.replay_parity`.

- Matches: 5,889, with 46,741 rows compared. The replay's winner agrees with the dump in all of them;
  a match where it does not is dropped and counted below.
- All counts equal (heroes alive, buildings, Mid Boss kills and claims): 45,764 rows (97.9%),
  and 46,421 (99.3%) within one second, since the dump keeps whole seconds.
- Clock: the souls fit best at the same second in 92.8% of matches, and within one second in 98.9%.

| gap at a row, replay against dump | mean | median | 95% | 99% | max |
|---|---|---|---|---|---|
| probability, points | 0.34 | 0.16 | 1.16 | 2.28 | 17.31 |
| probability from kills alone, points | 0.27 | 0.00 | 1.10 | 1.71 | 3.90 |
| net worth difference, souls | 28 | 0 | 103 | 450 | 4,227 |
| kill difference | 0.9 | 1.0 | 3.0 | 5.0 | 13.0 |

The dump's per-player kills do not add up to the other team's deaths, while live kills do, so the
kill difference is the input that differs most often (see docs/live-parity.md).

| count | rows that differ |
|---|---|
| heroes_alive | 715 |
| guardians | 16 |
| walkers | 13 |
| barrack_bosses | 6 |
| shrines | 4 |
| patrons | 170 |
| mid_boss_claims | 65 |
| mid_boss_kills | 2 |

| matches not compared | number |
|---|---|
| no longer on Valve's servers | 1,194 |
| no winner | 19 |
