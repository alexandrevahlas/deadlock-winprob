# Night Shift calibration

Built by `uv run python -m deadlock_winprob.night_shift_report`, which also states the rules, fixed before any
slope was seen. A slope of 1 is right; above 1 means the % should be further from 50.

- Night Shift: 707 games on the three-lane map, 16 of them without a control in their dump file and left out of the comparison.
- Control: 13,557 public matches, both teams Ascendant or higher, Unranked until 2026-07-30 and Ranked from 2026-08-13.
- Dropped, night shift: 3 abandons, 93 patch; control: 1,034 patch, 46 four lanes.

## Slope at 10-30 min

| months | games | Night Shift | control | difference |
|---|---|---|---|---|
| all months (decides) | 691 | 1.49 [1.32, 1.68] | 1.08 [1.05, 1.11] | +0.40 [+0.24, +0.60] |
| before Ranked | 512 | 1.45 [1.27, 1.67] | 1.08 [1.04, 1.11] | +0.38 [+0.19, +0.59] |
| Ranked | 179 | 1.59 [1.28, 2.01] | 1.10 [1.04, 1.17] | +0.49 [+0.17, +0.91] |

In those minutes, favourites above 60% were shown at 77.8% on average and won 83.9% on Night Shift. In the control they were shown at 77.4% on average and won 78.6%.

All months, by game time, with the player ratings that a Night Shift game shows until 10:00:

| game time | Night Shift | control | difference |
|---|---|---|---|
| 0-10 min | 1.24 [1.02, 1.46] | 0.94 [0.89, 0.99] | +0.29 [+0.07, +0.52] |
| 10-20 min | 1.45 [1.26, 1.67] | 1.04 [1.00, 1.08] | +0.42 [+0.22, +0.64] |
| 20-30 min | 1.52 [1.34, 1.73] | 1.12 [1.08, 1.15] | +0.40 [+0.22, +0.62] |
| 30+ min | 1.37 [1.16, 1.72] | 1.02 [0.98, 1.07] | +0.35 [+0.13, +0.71] |

Where the control goes from Unranked to Ranked, its slope goes from 1.09 (2026-05 to 2026-07) to 1.12 (2026-08 to 2026-10). The gap, 0.03, is under half of the difference (0.20).

## Test of the correction

Fitted on the 512 games before Ranked, as Night Shift over control: 1.20 at 3 min, 1.42 at 10 min, 1.29 at 20 min, 1.32 at 30 min, and 1 from 40 min. In use: 1.20, 1.42, 1.29, 1.32.

| games | series | log loss before | gain [95% interval] | ECE before | ECE after |
|---|---|---|---|---|---|
| 125 newer games (decides) | 74 | 0.4799 | +0.0153 [+0.005, +0.025] | 0.069 | 0.033 |
| 56 known games, looked at before | 32 | 0.5092 | +0.0061 [-0.010, +0.023] | 0.067 | 0.047 |

The favourite on the 125 newer games:

| shown | before: mean %, won (rows) | corrected: mean %, won (rows) |
|---|---|---|
| 50 to 60% | 55.1%, 58.4% (274) | 54.9%, 58.5% (205) |
| 60 to 70% | 64.9%, 74.1% (274) | 64.9%, 69.1% (220) |
| 70 to 80% | 74.4%, 82.3% (186) | 74.6%, 75.9% (212) |
| 80 to 90% | 84.6%, 96.1% (128) | 84.6%, 88.5% (157) |
| 90 to 100% | 94.8%, 98.6% (138) | 95.6%, 98.5% (206) |

## Limits

- The size comes from games on older patches and has a wide interval. A gain on the newer games says that it helps, not that it is the best size.
- Slopes go back to 1 at 40 min because very few games last that long; the odds stay somewhat cautious there.
- The values are frozen. The next check is on the first events of January 2027.
