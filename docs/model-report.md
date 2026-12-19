# Model report

Built 2026-12-20 by `uv run python -m deadlock_winprob.train_model`.

## Data

| set | matches | rows |
|---|---|---|
| train | 17015 | 134171 |
| test | 4254 | 33216 |
| private lobby | 4555 | 36130 |
| DLNS | 56 | 447 |

Train is split by match: the newest 20% (3403 matches) is validation, the rest (13612 matches) is for fitting. Test is used once, for this report.

Side bias: Team0 wins 0.5051 [0.4971, 0.5124] of train matches. Every model is made symmetric anyway: P(Team0) + P(Team1) = 1 and no side advantage is assumed.

## Model choice (validation)

| model | validation log loss |
|---|---|
| constant | 0.6931 |
| net_worth_logistic | 0.5924 |
| logistic | 0.5828 |
| lightgbm | 0.5829 |

LightGBM gain over the logistic: -0.0000 [-0.0012, 0.0012] (95% match bootstrap). It is kept only if the gain is at least 0.005 and the whole interval is above 0. Picked: **logistic**.

Calibration: **platt**. Validation is split in two halves by match; each calibrator is fitted on one half and scored on the other, both ways, and is used only if its held-out log loss beats no calibration: none 0.5828, platt 0.5817, isotonic 0.5849.

This rule replaced an earlier one (Platt when validation ECE is above 0.01) after the first run of this report showed Platt making test calibration worse. The test set below was therefore seen once before the rule was final and is no longer untouched. `uv run python -m deadlock_winprob.fresh_test` scores the saved models on newer matches, without refitting.

## Test

Every metric with a 95% interval from 1,000 match-level bootstrap resamples. `picked` is the chosen model after calibration. ECE is biased upward on resamples, so an ECE interval can sit mostly above its point value.

### How often the favourite wins

Share of test snapshots where the team `picked` gives more than 50% wins the match.

| game time | favourite wins |
|---|---|
| all | 0.6838 [0.6760, 0.6918] |
| 0-10 min | 0.5916 [0.5798, 0.6027] |
| 10-20 min | 0.6696 [0.6578, 0.6810] |
| 20-30 min | 0.7737 [0.7637, 0.7845] |
| 30+ min | 0.8303 [0.8174, 0.8436] |

### All times

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0084 [0.0004, 0.0228] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.5751 [0.5680, 0.5820] | 0.1988 [0.1958, 0.2017] | 0.7553 [0.7471, 0.7637] | 0.0112 [0.0067, 0.0230] | 0.6769 [0.6689, 0.6846] |
| logistic | 0.5643 [0.5571, 0.5711] | 0.1948 [0.1918, 0.1978] | 0.7651 [0.7569, 0.7736] | 0.0098 [0.0061, 0.0210] | 0.6838 [0.6760, 0.6918] |
| lightgbm | 0.5650 [0.5580, 0.5717] | 0.1952 [0.1922, 0.1981] | 0.7641 [0.7559, 0.7724] | 0.0113 [0.0069, 0.0224] | 0.6819 [0.6743, 0.6898] |
| picked | 0.5653 [0.5589, 0.5715] | 0.1950 [0.1922, 0.1977] | 0.7651 [0.7569, 0.7736] | 0.0157 [0.0102, 0.0257] | 0.6838 [0.6760, 0.6918] |

### 0-10 min

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0119 [0.0008, 0.0270] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.6671 [0.6612, 0.6726] | 0.2373 [0.2346, 0.2399] | 0.6275 [0.6143, 0.6407] | 0.0142 [0.0086, 0.0287] | 0.5915 [0.5799, 0.6026] |
| logistic | 0.6664 [0.6605, 0.6721] | 0.2371 [0.2343, 0.2397] | 0.6287 [0.6152, 0.6422] | 0.0135 [0.0076, 0.0278] | 0.5916 [0.5798, 0.6027] |
| lightgbm | 0.6670 [0.6613, 0.6724] | 0.2373 [0.2347, 0.2399] | 0.6276 [0.6139, 0.6411] | 0.0137 [0.0078, 0.0276] | 0.5897 [0.5777, 0.6006] |
| picked | 0.6664 [0.6611, 0.6714] | 0.2370 [0.2345, 0.2394] | 0.6287 [0.6152, 0.6422] | 0.0136 [0.0073, 0.0275] | 0.5916 [0.5798, 0.6027] |

### 10-20 min

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0118 [0.0008, 0.0266] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.6053 [0.5959, 0.6152] | 0.2096 [0.2054, 0.2138] | 0.7307 [0.7177, 0.7432] | 0.0181 [0.0119, 0.0320] | 0.6696 [0.6579, 0.6819] |
| logistic | 0.6028 [0.5930, 0.6130] | 0.2085 [0.2042, 0.2130] | 0.7335 [0.7203, 0.7461] | 0.0134 [0.0094, 0.0289] | 0.6696 [0.6578, 0.6810] |
| lightgbm | 0.6039 [0.5944, 0.6139] | 0.2090 [0.2049, 0.2133] | 0.7325 [0.7197, 0.7452] | 0.0180 [0.0123, 0.0325] | 0.6691 [0.6571, 0.6808] |
| picked | 0.6039 [0.5954, 0.6129] | 0.2089 [0.2050, 0.2130] | 0.7335 [0.7203, 0.7461] | 0.0209 [0.0130, 0.0344] | 0.6696 [0.6578, 0.6810] |

### 20-30 min

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0076 [0.0004, 0.0224] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.4639 [0.4490, 0.4774] | 0.1534 [0.1478, 0.1586] | 0.8590 [0.8497, 0.8691] | 0.0174 [0.0128, 0.0281] | 0.7669 [0.7564, 0.7777] |
| logistic | 0.4552 [0.4403, 0.4692] | 0.1504 [0.1445, 0.1555] | 0.8645 [0.8554, 0.8746] | 0.0142 [0.0113, 0.0250] | 0.7737 [0.7637, 0.7845] |
| lightgbm | 0.4542 [0.4396, 0.4679] | 0.1500 [0.1444, 0.1551] | 0.8653 [0.8562, 0.8751] | 0.0171 [0.0138, 0.0279] | 0.7723 [0.7621, 0.7829] |
| picked | 0.4567 [0.4429, 0.4692] | 0.1505 [0.1450, 0.1553] | 0.8645 [0.8554, 0.8746] | 0.0173 [0.0140, 0.0283] | 0.7737 [0.7637, 0.7845] |

### 30+ min

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0084 [0.0004, 0.0289] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.4381 [0.4176, 0.4575] | 0.1431 [0.1353, 0.1506] | 0.8765 [0.8643, 0.8894] | 0.0133 [0.0119, 0.0298] | 0.7859 [0.7716, 0.8009] |
| logistic | 0.3722 [0.3530, 0.3909] | 0.1188 [0.1117, 0.1256] | 0.9137 [0.9040, 0.9234] | 0.0117 [0.0118, 0.0282] | 0.8303 [0.8174, 0.8436] |
| lightgbm | 0.3765 [0.3560, 0.3962] | 0.1206 [0.1130, 0.1279] | 0.9114 [0.9012, 0.9216] | 0.0153 [0.0124, 0.0307] | 0.8245 [0.8114, 0.8377] |
| picked | 0.3761 [0.3587, 0.3931] | 0.1195 [0.1128, 0.1259] | 0.9137 [0.9040, 0.9234] | 0.0270 [0.0222, 0.0406] | 0.8303 [0.8174, 0.8436] |

![Reliability on test](model-report/reliability-test.png)

## DLNS games

56 Night Shift matches (447 rows) from docs/dlns-match-ids.csv. This is a small sample: the intervals are wide and ECE with 10 bins on so few rows is mostly noise, so read these numbers as a sanity check, not a verdict.

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0839 [0.0034, 0.2076] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.5503 [0.4928, 0.6127] | 0.1882 [0.1639, 0.2139] | 0.7816 [0.7081, 0.8530] | 0.0679 [0.0549, 0.1519] | 0.7271 [0.6600, 0.7916] |
| logistic | 0.5506 [0.4940, 0.6126] | 0.1891 [0.1652, 0.2150] | 0.7771 [0.7051, 0.8514] | 0.0572 [0.0498, 0.1529] | 0.7181 [0.6487, 0.7894] |
| lightgbm | 0.5456 [0.4897, 0.6082] | 0.1875 [0.1630, 0.2135] | 0.7795 [0.7082, 0.8522] | 0.0657 [0.0531, 0.1509] | 0.7204 [0.6537, 0.7902] |
| picked | 0.5533 [0.5027, 0.6081] | 0.1900 [0.1681, 0.2136] | 0.7771 [0.7051, 0.8514] | 0.0624 [0.0465, 0.1551] | 0.7181 [0.6487, 0.7894] |

![Reliability on DLNS games](model-report/reliability-dlns.png)

## All private lobby games

4555 matches. No rank filter applies to private lobbies, so this mixes scrims, tournaments and casual custom games.

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0205 [0.0060, 0.0351] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.5235 [0.5163, 0.5306] | 0.1767 [0.1738, 0.1797] | 0.8163 [0.8084, 0.8242] | 0.0424 [0.0357, 0.0496] | 0.7338 [0.7260, 0.7413] |
| logistic | 0.5136 [0.5062, 0.5208] | 0.1732 [0.1701, 0.1762] | 0.8233 [0.8157, 0.8311] | 0.0379 [0.0319, 0.0453] | 0.7373 [0.7294, 0.7450] |
| lightgbm | 0.5155 [0.5082, 0.5228] | 0.1738 [0.1708, 0.1769] | 0.8219 [0.8142, 0.8296] | 0.0376 [0.0316, 0.0452] | 0.7369 [0.7291, 0.7446] |
| picked | 0.5190 [0.5123, 0.5254] | 0.1749 [0.1721, 0.1777] | 0.8233 [0.8157, 0.8311] | 0.0534 [0.0469, 0.0607] | 0.7373 [0.7294, 0.7450] |

## What is it worth

Change in Team0's win probability, in percentage points, when Team0 gets one more of each, starting from a typical even state at that time (both teams at the median of every count, equal net worth, and any mid boss claim more than 10 minutes old). Times are the snapshots closest to 10, 20 and 30 minutes. "not seen" means fewer than 1% of validation games at that time reach that state. Games is how many validation games at that time do. "all taken" means the typical team already destroyed every building of that kind. A Mid Boss is a kill and a claim by Team0. A steal (Team1 kills the Mid Boss, Team0 picks up the Rejuvenators) is compared with what it prevents, Team1 claiming the Mid Boss it killed; its games are those where a team claimed a Mid Boss it did not kill.

| event | 9:00 | 20:00 | 30:00 |
|---|---|---|---|
| Mid Boss | not seen (0 of 3399 games) | +3.3 (2009 of 3346 games) | +3.1 (836 of 2077 games) |
| Mid Boss steal vs enemy claim | not seen (0 of 3399 games) | +1.5 (320 of 3346 games) | +6.1 (581 of 2077 games) |
| Guardian | +1.4 (1047 of 3399 games) | all taken | all taken |
| Walker | not seen (31 of 3399 games) | +4.5 (2222 of 3346 games) | all taken |
| Shrine | not seen (0 of 3399 games) | +13.8 (193 of 3346 games) | +8.2 (1395 of 2077 games) |
| 5k soul lead | +12.7 (888 of 3399 games) | +8.2 (2547 of 3346 games) | +4.9 (1838 of 2077 games) |

Typical even state per team:

- 9:00: net worth 41336, heroes_alive 6, guardians 2, walkers 0, barrack_bosses 0, shrines 0, patrons 0, mid_boss_claims 0, mid_boss_kills 0
- 20:00: net worth 119053, heroes_alive 5, guardians 3, walkers 1, barrack_bosses 0, shrines 0, patrons 0, mid_boss_claims 0, mid_boss_kills 0
- 30:00: net worth 201374, heroes_alive 5, guardians 3, walkers 3, barrack_bosses 1, shrines 0, patrons 0, mid_boss_claims 1, mid_boss_kills 1

## Checks

- STOP: LightGBM gain over the logistic on validation log loss -0.0000 [-0.0012, 0.0012].
- OK: test ECE 0.0157 (limit 0.03).
- OK: test ECE 0-10 min 0.0136 (limit 0.05).
- OK: test ECE 10-20 min 0.0209 (limit 0.05).
- OK: test ECE 20-30 min 0.0173 (limit 0.05).
- OK: test ECE 30+ min 0.0270 (limit 0.05).
- STOP: platt calibration on test ECE 0.0157, uncalibrated 0.0098.
- OK: every event in the worth table raises Team0's probability.
