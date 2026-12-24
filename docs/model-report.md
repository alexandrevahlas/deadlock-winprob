# Model report

Built 2026-12-20 by `uv run python -m deadlock_winprob.train_model`.

Two weights changed after these numbers were measured: a Walker before 12:00 and a lane Guardian still up after 30:00. That touches 11 of the 134,063 training rows, and the log loss on the validation matches stays the same (0.5639 before, 0.5637 after). The test matches were not used again.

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
| game_state_logistic | 0.5828 |
| logistic | 0.5647 |
| lightgbm | 0.5696 |

Respawn wait and heroes are each kept only if the whole 95% match-bootstrap interval of their own validation gain over the game state logistic is above 0 (see Heroes and respawn wait). Kept: respawn wait, heroes.

LightGBM gain over the kept logistic: -0.0048 [-0.0079, -0.0017] (95% match bootstrap). It is kept only if the gain is at least 0.005 and the whole interval is above 0. Picked: **logistic**.

Calibration: **platt**. Validation is split in two halves by match; each calibrator is fitted on one half and scored on the other, both ways, and is used only if its held-out log loss beats no calibration: none 0.5647, platt 0.5639, isotonic 0.5680.

This rule replaced an earlier one (Platt when validation ECE is above 0.01) after the first run of this report showed Platt making test calibration worse. The test set below was therefore seen once before the rule was final and is no longer untouched. `uv run python -m deadlock_winprob.fresh_test` scores the saved models on newer matches, without refitting.

## Test

Every metric with a 95% interval from 1,000 match-level bootstrap resamples. `picked` is the chosen model after calibration. ECE is biased upward on resamples, so an ECE interval can sit mostly above its point value.

### How often the favourite wins

Share of test snapshots where the team `picked` gives more than 50% wins the match.

| game time | favourite wins |
|---|---|
| all | 0.6979 [0.6899, 0.7056] |
| 0-10 min | 0.6100 [0.5990, 0.6213] |
| 10-20 min | 0.6853 [0.6734, 0.6982] |
| 20-30 min | 0.7844 [0.7743, 0.7946] |
| 30+ min | 0.8345 [0.8201, 0.8478] |

### All times

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0085 [0.0003, 0.0229] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.5754 [0.5684, 0.5824] | 0.1989 [0.1960, 0.2018] | 0.7549 [0.7468, 0.7633] | 0.0112 [0.0067, 0.0230] | 0.6766 [0.6687, 0.6843] |
| game_state_logistic | 0.5644 [0.5573, 0.5713] | 0.1948 [0.1918, 0.1978] | 0.7650 [0.7567, 0.7734] | 0.0096 [0.0060, 0.0209] | 0.6837 [0.6759, 0.6916] |
| logistic | 0.5497 [0.5420, 0.5582] | 0.1887 [0.1854, 0.1922] | 0.7822 [0.7732, 0.7904] | 0.0094 [0.0067, 0.0205] | 0.6979 [0.6899, 0.7056] |
| lightgbm | 0.5547 [0.5477, 0.5623] | 0.1906 [0.1876, 0.1938] | 0.7773 [0.7688, 0.7850] | 0.0147 [0.0107, 0.0234] | 0.6930 [0.6850, 0.7003] |
| picked | 0.5503 [0.5433, 0.5580] | 0.1887 [0.1857, 0.1920] | 0.7822 [0.7732, 0.7904] | 0.0126 [0.0085, 0.0235] | 0.6979 [0.6899, 0.7056] |

### 0-10 min

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0119 [0.0008, 0.0270] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.6671 [0.6612, 0.6726] | 0.2373 [0.2346, 0.2399] | 0.6275 [0.6143, 0.6407] | 0.0142 [0.0088, 0.0288] | 0.5915 [0.5799, 0.6026] |
| game_state_logistic | 0.6665 [0.6607, 0.6722] | 0.2371 [0.2344, 0.2398] | 0.6285 [0.6150, 0.6421] | 0.0135 [0.0074, 0.0280] | 0.5911 [0.5790, 0.6024] |
| logistic | 0.6550 [0.6472, 0.6628] | 0.2317 [0.2281, 0.2353] | 0.6541 [0.6397, 0.6678] | 0.0152 [0.0101, 0.0292] | 0.6100 [0.5990, 0.6213] |
| lightgbm | 0.6579 [0.6508, 0.6659] | 0.2330 [0.2297, 0.2367] | 0.6482 [0.6330, 0.6620] | 0.0209 [0.0138, 0.0328] | 0.6015 [0.5895, 0.6135] |
| picked | 0.6544 [0.6473, 0.6615] | 0.2314 [0.2282, 0.2348] | 0.6541 [0.6397, 0.6678] | 0.0129 [0.0079, 0.0271] | 0.6100 [0.5990, 0.6213] |

### 10-20 min

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0118 [0.0008, 0.0266] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.6053 [0.5958, 0.6152] | 0.2096 [0.2054, 0.2138] | 0.7307 [0.7177, 0.7432] | 0.0181 [0.0118, 0.0319] | 0.6696 [0.6579, 0.6819] |
| game_state_logistic | 0.6029 [0.5931, 0.6132] | 0.2086 [0.2043, 0.2130] | 0.7334 [0.7202, 0.7459] | 0.0135 [0.0095, 0.0287] | 0.6698 [0.6582, 0.6810] |
| logistic | 0.5827 [0.5711, 0.5939] | 0.1996 [0.1947, 0.2044] | 0.7584 [0.7456, 0.7719] | 0.0133 [0.0111, 0.0283] | 0.6853 [0.6734, 0.6982] |
| lightgbm | 0.5884 [0.5779, 0.5989] | 0.2020 [0.1973, 0.2066] | 0.7529 [0.7399, 0.7665] | 0.0195 [0.0125, 0.0333] | 0.6858 [0.6740, 0.6979] |
| picked | 0.5836 [0.5729, 0.5937] | 0.2000 [0.1954, 0.2044] | 0.7584 [0.7456, 0.7719] | 0.0202 [0.0149, 0.0329] | 0.6853 [0.6734, 0.6982] |

### 20-30 min

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0077 [0.0003, 0.0225] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.4641 [0.4493, 0.4775] | 0.1535 [0.1479, 0.1587] | 0.8589 [0.8496, 0.8690] | 0.0174 [0.0129, 0.0281] | 0.7668 [0.7562, 0.7776] |
| game_state_logistic | 0.4548 [0.4400, 0.4687] | 0.1502 [0.1444, 0.1553] | 0.8647 [0.8555, 0.8749] | 0.0125 [0.0101, 0.0235] | 0.7736 [0.7635, 0.7845] |
| logistic | 0.4385 [0.4241, 0.4526] | 0.1442 [0.1387, 0.1494] | 0.8752 [0.8664, 0.8843] | 0.0137 [0.0109, 0.0247] | 0.7844 [0.7743, 0.7946] |
| lightgbm | 0.4441 [0.4298, 0.4573] | 0.1459 [0.1405, 0.1511] | 0.8726 [0.8636, 0.8820] | 0.0166 [0.0134, 0.0276] | 0.7821 [0.7723, 0.7922] |
| picked | 0.4398 [0.4265, 0.4525] | 0.1443 [0.1390, 0.1493] | 0.8752 [0.8664, 0.8843] | 0.0180 [0.0145, 0.0292] | 0.7844 [0.7743, 0.7946] |

### 30+ min

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0083 [0.0005, 0.0297] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.4398 [0.4190, 0.4607] | 0.1437 [0.1356, 0.1518] | 0.8755 [0.8621, 0.8886] | 0.0138 [0.0122, 0.0318] | 0.7847 [0.7698, 0.7999] |
| game_state_logistic | 0.3721 [0.3518, 0.3919] | 0.1187 [0.1112, 0.1260] | 0.9139 [0.9033, 0.9240] | 0.0119 [0.0123, 0.0299] | 0.8314 [0.8179, 0.8448] |
| logistic | 0.3630 [0.3410, 0.3831] | 0.1158 [0.1077, 0.1231] | 0.9180 [0.9082, 0.9287] | 0.0140 [0.0114, 0.0299] | 0.8345 [0.8201, 0.8478] |
| lightgbm | 0.3717 [0.3514, 0.3924] | 0.1189 [0.1112, 0.1264] | 0.9141 [0.9035, 0.9246] | 0.0215 [0.0172, 0.0352] | 0.8245 [0.8109, 0.8379] |
| picked | 0.3654 [0.3452, 0.3836] | 0.1161 [0.1086, 0.1232] | 0.9180 [0.9082, 0.9287] | 0.0233 [0.0172, 0.0377] | 0.8345 [0.8201, 0.8478] |

![Reliability on test](model-report/reliability-test.png)

## By game update

Each train update is scored by a logistic fitted on all the other updates, so if an update changed how game state maps to winning, its score is worse than the others. Times are UTC: big patch days and the updates Valve announces on Steam. Log loss depends on the game length mix of an update, so compare ECE and mean p against win rate more than log loss across updates.

`game state only` is the logistic without heroes and respawn wait, fitted the same way, so the gap shows whether hero strengths learned on the other updates carry over.

| update | matches | log loss | game state only | ECE | mean p | win rate |
|---|---|---|---|---|---|---|
| 2026-11-05 05:02:30 (train, left out) | 5870 | 0.5481 | 0.5673 | 0.0137 | 0.501 | 0.514 |
| 2026-11-26 17:21:48 (train, left out) | 1030 | 0.5404 | 0.5574 | 0.0110 | 0.498 | 0.500 |
| 2026-11-28 02:33:46 (train, left out) | 1602 | 0.5474 | 0.5590 | 0.0081 | 0.496 | 0.490 |
| 2026-11-30 02:04:28 (train, left out) | 349 | 0.5494 | 0.5577 | 0.0231 | 0.486 | 0.487 |
| 2026-11-30 15:23:43 (train, left out) | 8164 | 0.5622 | 0.5774 | 0.0191 | 0.498 | 0.499 |
| 2026-11-30 15:23:43 (test, picked) | 4254 | 0.5503 |  | 0.0126 | 0.501 | 0.508 |

## Heroes and respawn wait

Each group added to the game state logistic, fitted on the fit matches and scored on validation. Gain is the drop in validation log loss, with a 95% match-bootstrap interval.

- Heroes: for each hero, +1 if Team0 has it and -1 if Team1 has it, with its own weight at each time knot, so a hero can be strong early and weak late. The weights are penalised more than the game state ones and have no forced sign.
- Respawn wait: seconds the dead heroes of each team still have to wait, added up, from a table of the median respawn time by minute of death. Live has no respawn time, so training uses the same table instead of the real durations.

| group | validation gain |
|---|---|
| respawn wait | 0.0007 [0.0002, 0.0011] |
| heroes | 0.0173 [0.0122, 0.0233] |
| heroes and respawn wait | 0.0180 [0.0128, 0.0237] |

Two more groups were tried on the same split before this report and dropped: the spread of souls within a team (largest share, spread across players), which gained about 0, and souls by hero, which gained 0.0003 on top of heroes and respawn wait.

### Hero strength by game time

Change in Team0's win probability, in points, when Team0 has the hero and Team1 does not, around an even game, from the picked model's hero weights. It is measured at equal souls, objectives and time, so it is what the hero adds beyond the game state, not its raw win rate. Fewer than 10% of games reach 40 minutes, so that column is the least certain.

| hero | 10 min | 20 min | 30 min | 40 min |
|---|---|---|---|---|
| Abrams | +1.4 | +1.5 | +1.6 | +0.7 |
| Apollo | -2.6 | -5.2 | -5.8 | +0.7 |
| Baba | +6.5 | +5.8 | +3.9 | +2.2 |
| Bebop | -3.2 | -2.7 | -2.0 | -5.4 |
| Billy | +2.3 | +2.2 | +1.2 | -1.4 |
| Calico | -3.5 | -5.4 | -5.3 | -4.6 |
| Celeste | +1.8 | -0.6 | +0.1 | +2.6 |
| Deadman Danny | -6.0 | -5.0 | -1.4 | +0.2 |
| Drifter | -1.3 | -2.8 | -4.4 | -7.1 |
| Dynamo | +5.5 | +6.0 | +5.8 | +10.0 |
| Graves | +3.5 | +5.5 | +4.0 | -0.7 |
| Grey Talon | -4.8 | -3.2 | -0.1 | +1.4 |
| Haze | +2.5 | +2.7 | +1.0 | +3.0 |
| Holliday | +0.3 | -2.3 | -3.7 | -2.3 |
| Infernus | -3.3 | -3.5 | -3.6 | -2.4 |
| Ivy | +4.7 | +4.6 | +3.1 | +2.2 |
| Kelvin | +5.6 | +4.8 | +4.3 | +4.5 |
| Lady Geist | +6.6 | +4.3 | +4.2 | -0.5 |
| Lash | +3.0 | +2.6 | +2.2 | +0.8 |
| McGinnis | +3.4 | +5.5 | +6.3 | +4.5 |
| Mina | -3.5 | -2.8 | -1.2 | +1.4 |
| Mirage | -5.9 | -6.0 | -5.4 | -1.7 |
| Mo & Krill | -2.6 | -3.5 | -1.8 | -1.5 |
| Nurse Harrow | +1.6 | +2.7 | +3.4 | +2.9 |
| Paige | +2.4 | +4.4 | +4.0 | +2.9 |
| Paradox | -2.5 | -0.9 | -1.4 | -4.9 |
| Pocket | -7.6 | -4.5 | -0.0 | +1.1 |
| Rat King | +1.6 | +4.7 | +4.9 | +7.9 |
| Rem | -0.2 | +1.5 | +1.2 | +2.6 |
| Seven | +5.6 | +6.5 | +4.4 | +2.7 |
| Shiv | -2.4 | -4.2 | -5.5 | -5.7 |
| Silver | -4.7 | -4.4 | -3.0 | -3.8 |
| Sinclair | -1.7 | -1.0 | +2.6 | -1.6 |
| Solomon | -0.7 | +1.9 | +1.7 | +10.4 |
| The Doorman | -1.2 | -1.7 | -1.8 | +2.0 |
| Venator | -4.4 | -4.7 | -3.6 | -3.8 |
| Victor | +4.8 | +4.1 | +8.4 | +8.5 |
| Vindicta | -1.3 | +0.1 | +1.4 | +2.9 |
| Violet | -2.3 | -2.4 | -1.4 | -2.8 |
| Viscous | -0.3 | +0.5 | +0.8 | -1.3 |
| Vyper | +3.3 | +3.2 | +2.9 | +0.7 |
| Warden | +2.8 | +2.4 | -0.3 | +0.4 |
| Wraith | -0.6 | +0.6 | +1.6 | +2.8 |
| Yamato | -2.5 | -3.7 | -3.7 | +0.2 |

## DLNS games

56 Night Shift matches (447 rows) from docs/dlns-match-ids.csv. This is a small sample: the intervals are wide and ECE with 10 bins on so few rows is mostly noise, so read these numbers as a sanity check, not a verdict.

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0839 [0.0034, 0.2076] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.5503 [0.4928, 0.6127] | 0.1882 [0.1639, 0.2140] | 0.7816 [0.7082, 0.8531] | 0.0680 [0.0549, 0.1519] | 0.7271 [0.6600, 0.7916] |
| game_state_logistic | 0.5512 [0.4936, 0.6130] | 0.1894 [0.1649, 0.2151] | 0.7757 [0.7040, 0.8495] | 0.0546 [0.0452, 0.1518] | 0.7136 [0.6449, 0.7832] |
| logistic | 0.5079 [0.4397, 0.5791] | 0.1706 [0.1415, 0.2009] | 0.8224 [0.7381, 0.8996] | 0.0612 [0.0506, 0.1472] | 0.7651 [0.6920, 0.8348] |
| lightgbm | 0.5185 [0.4589, 0.5860] | 0.1757 [0.1499, 0.2048] | 0.8050 [0.7236, 0.8779] | 0.0830 [0.0630, 0.1551] | 0.7383 [0.6629, 0.8047] |
| picked | 0.5122 [0.4507, 0.5766] | 0.1721 [0.1453, 0.2003] | 0.8224 [0.7381, 0.8996] | 0.0739 [0.0616, 0.1602] | 0.7651 [0.6920, 0.8348] |

![Reliability on DLNS games](model-report/reliability-dlns.png)

## All private lobby games

4555 matches. No rank filter applies to private lobbies, so this mixes scrims, tournaments and casual custom games.

| model | log loss | Brier | AUC | ECE | favourite wins |
|---|---|---|---|---|---|
| constant | 0.6931 [0.6931, 0.6931] | 0.2500 [0.2500, 0.2500] | 0.5000 [0.5000, 0.5000] | 0.0203 [0.0059, 0.0349] | 0.5000 [0.5000, 0.5000] |
| net_worth_logistic | 0.5240 [0.5169, 0.5310] | 0.1768 [0.1739, 0.1798] | 0.8160 [0.8079, 0.8239] | 0.0425 [0.0358, 0.0496] | 0.7336 [0.7258, 0.7410] |
| game_state_logistic | 0.5140 [0.5065, 0.5211] | 0.1733 [0.1702, 0.1763] | 0.8230 [0.8154, 0.8308] | 0.0381 [0.0320, 0.0456] | 0.7373 [0.7294, 0.7448] |
| logistic | 0.4889 [0.4806, 0.4975] | 0.1632 [0.1598, 0.1666] | 0.8429 [0.8350, 0.8503] | 0.0336 [0.0279, 0.0414] | 0.7556 [0.7476, 0.7634] |
| lightgbm | 0.4974 [0.4897, 0.5050] | 0.1659 [0.1627, 0.1691] | 0.8389 [0.8313, 0.8465] | 0.0407 [0.0352, 0.0486] | 0.7532 [0.7455, 0.7613] |
| picked | 0.4934 [0.4858, 0.5012] | 0.1645 [0.1614, 0.1677] | 0.8429 [0.8350, 0.8503] | 0.0472 [0.0409, 0.0547] | 0.7556 [0.7476, 0.7634] |

## What is it worth

Change in Team0's win probability, in percentage points, when Team0 gets one more of each, starting from a typical even state at that time (both teams at the median of every count, equal net worth, and any mid boss claim more than 10 minutes old). Times are the snapshots closest to 10, 20 and 30 minutes. "not seen" means fewer than 1% of validation games at that time reach that state. Games is how many validation games at that time do. "all taken" means the typical team already destroyed every building of that kind. A Mid Boss is a kill and a claim by Team0. A steal (Team1 kills the Mid Boss, Team0 picks up the Rejuvenators) is compared with what it prevents, Team1 claiming the Mid Boss it killed; its games are those where a team claimed a Mid Boss it did not kill.

| event | 9:00 | 20:00 | 30:00 |
|---|---|---|---|
| Mid Boss | not seen (0 of 3399 games) | +3.1 (2020 of 3343 games) | +3.6 (833 of 2065 games) |
| Mid Boss steal vs enemy claim | not seen (0 of 3399 games) | +1.7 (321 of 3343 games) | +7.2 (578 of 2065 games) |
| Guardian | +2.1 (1081 of 3399 games) | all taken | all taken |
| Walker | not seen (32 of 3399 games) | +4.3 (2233 of 3343 games) | all taken |
| Shrine | not seen (0 of 3399 games) | +14.1 (192 of 3343 games) | +8.2 (1384 of 2065 games) |
| 5k soul lead | +14.1 (888 of 3399 games) | +8.3 (2544 of 3343 games) | +5.1 (1826 of 2065 games) |

Typical even state per team:

- 9:00: net worth 41336, heroes_alive 6, guardians 2, walkers 0, barrack_bosses 0, shrines 0, patrons 0, mid_boss_claims 0, mid_boss_kills 0
- 20:00: net worth 119053, heroes_alive 5, guardians 3, walkers 1, barrack_bosses 0, shrines 0, patrons 0, mid_boss_claims 0, mid_boss_kills 0
- 30:00: net worth 201374, heroes_alive 5, guardians 3, walkers 3, barrack_bosses 1, shrines 0, patrons 0, mid_boss_claims 1, mid_boss_kills 1

## Checks

- STOP: LightGBM gain over the logistic on validation log loss -0.0048 [-0.0079, -0.0017].
- OK: test ECE 0.0126 (limit 0.03).
- OK: test ECE 0-10 min 0.0129 (limit 0.05).
- OK: test ECE 10-20 min 0.0202 (limit 0.05).
- OK: test ECE 20-30 min 0.0180 (limit 0.05).
- OK: test ECE 30+ min 0.0233 (limit 0.05).
- STOP: platt calibration on test ECE 0.0126, uncalibrated 0.0094.
- OK: every event in the worth table raises Team0's probability.
