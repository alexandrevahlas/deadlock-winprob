# Pre-game odds

DLNS history: 775 games from dlns-stats.co.uk, 2024-10-09 to 2026-12-11.

## Ratings

Chosen on 279 games from 2026-03-01 to 2026-10-01 (walk-forward, earlier games warm up): K 0.3, half-life inf days, log loss 0.6444. In use: K 0.3, half-life inf days.

| K | half-life (days) | log loss |
|---|---|---|
| 0.3 | inf | 0.6444 |
| 0.2 | inf | 0.6456 |
| 0.4 | inf | 0.6472 |
| 0.15 | inf | 0.6486 |
| 0.3 | 365 | 0.6490 |
| 0.4 | 365 | 0.6502 |
| 0.2 | 365 | 0.6516 |
| 0.3 | 180 | 0.6530 |

## Pre-game, 111 games from 2026-10-01 (62 series)

| prior | log loss | Brier | favourite wins | gain vs 50/50 |
|---|---|---|---|---|
| 50/50 | 0.6931 | 0.2500 | 0.500 | +0.0000 [+0.0000, +0.0000] |
| model at 0:00 (heroes) | 0.6919 | 0.2492 | 0.532 | +0.0013 [-0.0303, +0.0313] |
| ratings only | 0.6051 | 0.2080 | 0.676 | +0.0880 [-0.0005, +0.1708] |
| model at 0:00 + ratings | 0.5969 | 0.2062 | 0.685 | +0.0963 [+0.0120, +0.1792] |

Model + ratings vs model at 0:00 (what the overlay shows today): +0.0950 [+0.0078, +0.1750].

Games with 2 or more players new to DLNS on one side: 8 of 111. Log loss there: model at 0:00 0.6473, with ratings 0.5170.


| model + ratings | games | mean p | Team0 won |
|---|---|---|---|
| under 35% | 30 | 0.229 | 0.200 |
| 35-50% | 26 | 0.432 | 0.385 |
| 50-65% | 28 | 0.587 | 0.571 |
| 65% and over | 27 | 0.808 | 0.741 |

## Experiment: DLNS hero win rates

Each hero's DLNS win rate from earlier games in the last 60 days, shrunk by 100 pseudo games, weight 0.25 (chosen before 2026-10-01). On top of model at 0:00 + ratings, after 2026-10-01: -0.0003 [-0.0070, +0.0060]. Not kept: the interval is not fully above 0.

## Fade, 45 DLNS games with game-state rows (360 rows)

11 more DLNS games in the dump have no dlns-stats roster and are left out. The fade is a judgment call: the halves disagree, so the value in use is the best on all of these games and has no held-out check.

Best fade on the older 22 games: 1200 s; on the newer 23: 300 s; on all of them: 600 s. In use: 600 s.

| fade (s) | log loss, older half | log loss, newer half | log loss, all |
|---|---|---|---|
| 0 | 0.5003 | 0.4652 | 0.4827 |
| 300 | 0.4947 | 0.4645 | 0.4795 |
| 600 | 0.4886 | 0.4694 | 0.4790 |
| 900 | 0.4842 | 0.4779 | 0.4810 |
| 1200 | 0.4817 | 0.4887 | 0.4852 |
| 1500 | 0.4818 | 0.4998 | 0.4909 |
| 1800 | 0.4842 | 0.5111 | 0.4977 |
| 2400 | 0.4894 | 0.5297 | 0.5097 |
| 3000 | 0.4934 | 0.5427 | 0.5182 |
| 3600 | 0.4964 | 0.5520 | 0.5244 |

All 45 games, model + prior (fade 600 s) vs model: +0.0037 [-0.0157, +0.0220].

| phase | rows | model | model + prior |
|---|---|---|---|
| 0-10 min | 135 | 0.6055 | 0.5956 |
| 10-20 min | 90 | 0.5448 | 0.5448 |
| 20-30 min | 86 | 0.3813 | 0.3813 |
| 30+ min | 49 | 0.2079 | 0.2079 |
