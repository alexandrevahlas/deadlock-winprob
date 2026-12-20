# Model report

Built 2026-12-20 by `uv run python -m deadlock_winprob.train_model`.

## Data

| set | matches | rows |
|---|---|---|
| train | 17015 | 134063 |
| test | 4254 | 33191 |
| private lobby | 4555 | 36095 |
| DLNS | 56 | 447 |

Train is split by match: the newest 20% (3403 matches) is validation, the rest (13612 matches) is for fitting. Test is used once, for this report.

Side bias: Team0 wins 0.5051 [0.4971, 0.5124] of train matches. Every model is made symmetric anyway: P(Team0) + P(Team1) = 1 and no side advantage is assumed.

## Model choice (validation)

| model | validation log loss |
|---|---|
| constant | 0.6931 |
| net_worth_logistic | 0.5927 |
| logistic | 0.5828 |
| lightgbm | 0.5827 |

LightGBM gain over the logistic: 0.0001 [-0.0011, 0.0013] (95% match bootstrap). It is kept only if the gain is at least 0.005 and the whole interval is above 0. Picked: **logistic**.

Calibration: **platt**. Validation is split in two halves by match; each calibrator is fitted on one half and scored on the other, both ways, and is used only if its held-out log loss beats no calibration: none 0.5828, platt 0.5817, isotonic 0.5884.

This rule replaced an earlier one (Platt when validation ECE is above 0.01) after the first run of this report showed Platt making test calibration worse. The test set below was therefore seen once before the rule was final and is no longer untouched. `uv run python -m deadlock_winprob.fresh_test` scores the saved models on newer matches, without refitting.

## Test

Every metric with a 95% interval from 1,000 match-level bootstrap resamples. `picked` is the chosen model after calibration. ECE is biased upward on resamples, so an ECE interval can sit mostly above its point value.

### How often the favourite wins

Share of test snapshots where the team `picked` gives more than 50% wins the match.

| game time | favourite wins |
|---|---|
| all | 0.6837 [0.6759, 0.6916] |
| 0-10 min | 0.5911 [0.5790, 0.6024] |
| 10-20 min | 0.6698 [0.6582, 0.6810] |
| 20-30 min | 0.7736 [0.7635, 0.7845] |
| 30+ min | 0.8314 [0.8179, 0.8448] |

### All times

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0085 [0.0003, 0.0229] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.5754 [0.5684, 0.5824] | 0.1989 [0.1960, 0.2018] | 0.7549 [0.7468, 0.7633] | 0.0112 [0.0067, 0.0230] | 0.6766 [0.6687, 0.6843] |
| logistic | 0.5644 [0.5573, 0.5713] | 0.1948 [0.1918, 0.1978] | 0.7650 [0.7567, 0.7734] | 0.0096 [0.0060, 0.0209] | 0.6837 [0.6759, 0.6916] |
| lightgbm | 0.5649 [0.5580, 0.5717] | 0.1951 [0.1922, 0.1980] | 0.7641 [0.7560, 0.7725] | 0.0104 [0.0065, 0.0219] | 0.6822 [0.6747, 0.6903] |
| picked | 0.5654 [0.5590, 0.5717] | 0.1950 [0.1923, 0.1978] | 0.7650 [0.7567, 0.7734] | 0.0151 [0.0098, 0.0252] | 0.6837 [0.6759, 0.6916] |

### 0-10 min

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0119 [0.0008, 0.0270] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.6671 [0.6612, 0.6726] | 0.2373 [0.2346, 0.2399] | 0.6275 [0.6143, 0.6407] | 0.0142 [0.0088, 0.0288] | 0.5915 [0.5799, 0.6026] |
| logistic | 0.6665 [0.6607, 0.6722] | 0.2371 [0.2344, 0.2398] | 0.6285 [0.6150, 0.6421] | 0.0135 [0.0074, 0.0280] | 0.5911 [0.5790, 0.6024] |
| lightgbm | 0.6670 [0.6613, 0.6723] | 0.2373 [0.2346, 0.2399] | 0.6276 [0.6141, 0.6411] | 0.0137 [0.0074, 0.0277] | 0.5906 [0.5784, 0.6017] |
| picked | 0.6665 [0.6612, 0.6715] | 0.2371 [0.2346, 0.2395] | 0.6285 [0.6150, 0.6421] | 0.0136 [0.0070, 0.0275] | 0.5911 [0.5790, 0.6024] |

### 10-20 min

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0118 [0.0008, 0.0266] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.6053 [0.5958, 0.6152] | 0.2096 [0.2054, 0.2138] | 0.7307 [0.7177, 0.7432] | 0.0181 [0.0118, 0.0319] | 0.6696 [0.6579, 0.6819] |
| logistic | 0.6029 [0.5931, 0.6132] | 0.2086 [0.2043, 0.2130] | 0.7334 [0.7202, 0.7459] | 0.0135 [0.0095, 0.0287] | 0.6698 [0.6582, 0.6810] |
| lightgbm | 0.6040 [0.5945, 0.6139] | 0.2090 [0.2049, 0.2134] | 0.7323 [0.7194, 0.7451] | 0.0168 [0.0107, 0.0317] | 0.6692 [0.6574, 0.6811] |
| picked | 0.6040 [0.5953, 0.6132] | 0.2089 [0.2050, 0.2130] | 0.7334 [0.7202, 0.7459] | 0.0217 [0.0129, 0.0344] | 0.6698 [0.6582, 0.6810] |

### 20-30 min

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0077 [0.0003, 0.0225] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.4641 [0.4493, 0.4775] | 0.1535 [0.1479, 0.1587] | 0.8589 [0.8496, 0.8690] | 0.0174 [0.0129, 0.0281] | 0.7668 [0.7562, 0.7776] |
| logistic | 0.4548 [0.4400, 0.4687] | 0.1502 [0.1444, 0.1553] | 0.8647 [0.8555, 0.8749] | 0.0125 [0.0101, 0.0235] | 0.7736 [0.7635, 0.7845] |
| lightgbm | 0.4533 [0.4387, 0.4672] | 0.1497 [0.1440, 0.1550] | 0.8658 [0.8566, 0.8757] | 0.0167 [0.0132, 0.0274] | 0.7728 [0.7625, 0.7834] |
| picked | 0.4563 [0.4427, 0.4690] | 0.1504 [0.1450, 0.1551] | 0.8647 [0.8555, 0.8749] | 0.0177 [0.0142, 0.0284] | 0.7736 [0.7635, 0.7845] |

### 30+ min

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0083 [0.0005, 0.0297] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.4398 [0.4190, 0.4607] | 0.1437 [0.1356, 0.1518] | 0.8755 [0.8621, 0.8886] | 0.0138 [0.0122, 0.0318] | 0.7847 [0.7698, 0.7999] |
| logistic | 0.3721 [0.3518, 0.3919] | 0.1187 [0.1112, 0.1260] | 0.9139 [0.9033, 0.9240] | 0.0119 [0.0123, 0.0299] | 0.8314 [0.8179, 0.8448] |
| lightgbm | 0.3761 [0.3554, 0.3969] | 0.1205 [0.1129, 0.1282] | 0.9116 [0.9010, 0.9218] | 0.0136 [0.0121, 0.0301] | 0.8240 [0.8102, 0.8377] |
| picked | 0.3759 [0.3579, 0.3939] | 0.1193 [0.1123, 0.1263] | 0.9139 [0.9033, 0.9240] | 0.0261 [0.0214, 0.0410] | 0.8314 [0.8179, 0.8448] |

![Reliability on test](model-report/reliability-test.png)

## By game update

Each train update is scored by a logistic fitted on all the other updates, so if an update changed how game state maps to winning, its score is worse than the others. Times are UTC: big patch days and the updates Valve announces on Steam. Log loss depends on the game length mix of an update, so compare ECE and mean p against win rate more than log loss across updates.

| update | matches | log loss | ECE | mean p | win rate |
|---|---|---|---|---|---|
| 2026-11-05 05:02:30 (train, left out) | 5870 | 0.5673 | 0.0137 | 0.501 | 0.514 |
| 2026-11-26 17:21:48 (train, left out) | 1030 | 0.5574 | 0.0165 | 0.503 | 0.500 |
| 2026-11-28 02:33:46 (train, left out) | 1602 | 0.5590 | 0.0100 | 0.495 | 0.490 |
| 2026-11-30 02:04:28 (train, left out) | 349 | 0.5577 | 0.0245 | 0.490 | 0.487 |
| 2026-11-30 15:23:43 (train, left out) | 8164 | 0.5774 | 0.0148 | 0.496 | 0.499 |
| 2026-11-30 15:23:43 (test, picked) | 4254 | 0.5654 | 0.0151 | 0.501 | 0.508 |

## DLNS games

56 Night Shift matches (447 rows) from docs/dlns-match-ids.csv. This is a small sample: the intervals are wide and ECE with 10 bins on so few rows is mostly noise, so read these numbers as a sanity check, not a verdict.

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0839 [0.0034, 0.2076] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.5503 [0.4928, 0.6127] | 0.1882 [0.1639, 0.2140] | 0.7816 [0.7082, 0.8531] | 0.0680 [0.0549, 0.1519] | 0.7271 [0.6600, 0.7916] |
| logistic | 0.5512 [0.4936, 0.6130] | 0.1894 [0.1649, 0.2151] | 0.7757 [0.7040, 0.8495] | 0.0546 [0.0452, 0.1518] | 0.7136 [0.6449, 0.7832] |
| lightgbm | 0.5461 [0.4897, 0.6094] | 0.1878 [0.1636, 0.2138] | 0.7777 [0.7065, 0.8505] | 0.0709 [0.0563, 0.1520] | 0.7226 [0.6558, 0.7923] |
| picked | 0.5536 [0.5026, 0.6085] | 0.1902 [0.1678, 0.2138] | 0.7757 [0.7040, 0.8495] | 0.0583 [0.0418, 0.1535] | 0.7136 [0.6449, 0.7832] |

![Reliability on DLNS games](model-report/reliability-dlns.png)

## All private lobby games

4555 matches. No rank filter applies to private lobbies, so this mixes scrims, tournaments and casual custom games.

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0203 [0.0059, 0.0349] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.5240 [0.5169, 0.5310] | 0.1768 [0.1739, 0.1798] | 0.8160 [0.8079, 0.8239] | 0.0425 [0.0358, 0.0496] | 0.7336 [0.7258, 0.7410] |
| logistic | 0.5140 [0.5065, 0.5211] | 0.1733 [0.1702, 0.1763] | 0.8230 [0.8154, 0.8308] | 0.0381 [0.0320, 0.0456] | 0.7373 [0.7294, 0.7448] |
| lightgbm | 0.5156 [0.5082, 0.5227] | 0.1739 [0.1709, 0.1769] | 0.8218 [0.8141, 0.8293] | 0.0375 [0.0317, 0.0450] | 0.7370 [0.7293, 0.7447] |
| picked | 0.5192 [0.5126, 0.5256] | 0.1750 [0.1722, 0.1778] | 0.8230 [0.8154, 0.8308] | 0.0534 [0.0468, 0.0605] | 0.7373 [0.7294, 0.7448] |

## What is it worth

Change in Team0's win probability, in percentage points, when Team0 gets one more of each, starting from a typical even state at that time (both teams at the median of every count, equal net worth, and any mid boss claim more than 10 minutes old). Times are the snapshots closest to 10, 20 and 30 minutes. "not seen" means fewer than 1% of validation games at that time reach that state. Games is how many validation games at that time do. "all taken" means the typical team already destroyed every building of that kind. A Mid Boss is a kill and a claim by Team0. A steal (Team1 kills the Mid Boss, Team0 picks up the Rejuvenators) is compared with what it prevents, Team1 claiming the Mid Boss it killed; its games are those where a team claimed a Mid Boss it did not kill.

| event | 9:00 | 20:00 | 30:00 |
|---|---|---|---|
| Mid Boss | not seen (0 of 3399 games) | +3.7 (2020 of 3343 games) | +3.1 (833 of 2065 games) |
| Mid Boss steal vs enemy claim | not seen (0 of 3399 games) | +2.2 (321 of 3343 games) | +6.0 (578 of 2065 games) |
| Guardian | +1.3 (1081 of 3399 games) | all taken | all taken |
| Walker | not seen (32 of 3399 games) | +4.5 (2233 of 3343 games) | all taken |
| Shrine | not seen (0 of 3399 games) | +14.2 (192 of 3343 games) | +8.2 (1384 of 2065 games) |
| 5k soul lead | +12.8 (888 of 3399 games) | +8.1 (2544 of 3343 games) | +4.9 (1826 of 2065 games) |

Typical even state per team:

- 9:00: net worth 41336, heroes_alive 6, guardians 2, walkers 0, barrack_bosses 0, shrines 0, patrons 0, mid_boss_claims 0, mid_boss_kills 0
- 20:00: net worth 119053, heroes_alive 5, guardians 3, walkers 1, barrack_bosses 0, shrines 0, patrons 0, mid_boss_claims 0, mid_boss_kills 0
- 30:00: net worth 201374, heroes_alive 5, guardians 3, walkers 3, barrack_bosses 1, shrines 0, patrons 0, mid_boss_claims 1, mid_boss_kills 1

## Checks

- STOP: LightGBM gain over the logistic on validation log loss 0.0001 [-0.0011, 0.0013].
- OK: test ECE 0.0151 (limit 0.03).
- OK: test ECE 0-10 min 0.0136 (limit 0.05).
- OK: test ECE 10-20 min 0.0217 (limit 0.05).
- OK: test ECE 20-30 min 0.0177 (limit 0.05).
- OK: test ECE 30+ min 0.0261 (limit 0.05).
- STOP: platt calibration on test ECE 0.0151, uncalibrated 0.0096.
- OK: every event in the worth table raises Team0's probability.
