# Live parity

GameState replayed from each recording, compared with `game_state_at` built from the dump at every
stats snapshot the recording covers. Objective counts, Mid Boss kills and claims, kills and heroes
alive must match exactly; net worth within 1% per team. The probability difference
at a snapshot is between the live and the dump state, with the picked model.

| match | live seconds | snapshots covered | with a mismatch | live kills equal dump deaths | net worth equal | max probability difference |
|---|---|---|---|---|---|---|
| 157279687 | 749-1333 | 2 of 6 | 2 | 2 of 2 | 2 of 2 | 0.0062 |
| 157245594 | 1006-1758 | 2 of 7 | 2 | 2 of 2 | 2 of 2 | 0.0229 |
| 157279879 | 702-1645 | 4 of 7 | 4 | 4 of 4 | 3 of 4 | 0.0087 |
| 157278939 | 834-1777 | 3 of 7 | 3 | 3 of 3 | 3 of 3 | 0.0049 |
| 157312094 | 172-1720 | 7 of 7 | 4 | 7 of 7 | 6 of 7 | 0.0037 |
| 157312444 | 126-1380 | 6 of 6 | 0 | 6 of 6 | 5 of 6 | 0.0011 |
| 157337251 | 186-2554 | 9 of 10 | 9 | 9 of 9 | 8 of 9 | 0.0234 |
| 157348296 | 145-1545 | 7 of 7 | 7 | 7 of 7 | 6 of 7 | 0.0105 |

Buildings, Mid Bosses and heroes alive have event times in the dump, so they are also compared at
every second the recording covers before the end of the match. The probability difference there
is between the live state and the same state with the dump's values for these fields.

| match | seconds compared | with a mismatch | max probability difference | seconds above 0.02 | gaps | winner live / dump |
|---|---|---|---|---|---|---|
| 157279687 | 585 | 20 | 0.0023 | 0 | none | Team0 / Team0 |
| 157245594 | 753 | 26 | 0.0507 | 17 | none | Team1 / Team1 |
| 157279879 | 944 | 90 | 0.0339 | 1 | none | Team1 / Team1 |
| 157278939 | 944 | 58 | 0.0973 | 12 | none | Team0 / Team0 |
| 157312094 | 1549 | 16 | 0.0019 | 0 | none | Team1 / Team1 |
| 157312444 | 1255 | 10 | 0.0017 | 0 | none | Team0 / Team0 |
| 157337251 | 2369 | 16 | 0.0235 | 3 | none | Team1 / Team1 |
| 157348296 | 1401 | 66 | 0.0389 | 1 | none | Team1 / Team1 |

## 157279687

Mid Bosses in the dump (killed, claimed, second): [('Team0', 'Team0', 971)]

Stats snapshots:
- 902 s: team0 kills: 34 vs 31
- 1202 s: team0 kills: 51 vs 48; team1 kills: 10 vs 13

Every second:
- 749 s: team1 respawn_wait_s: 0 vs 18
- 750 s: team1 respawn_wait_s: 0 vs 16
- 751 s: team1 respawn_wait_s: 0 vs 14
- 752 s: team1 respawn_wait_s: 0 vs 12
- 753 s: team1 respawn_wait_s: 0 vs 10
- 754 s: team1 respawn_wait_s: 0 vs 8
- 755 s: team1 respawn_wait_s: 0 vs 5
- 756 s: team1 respawn_wait_s: 0 vs 4
- 757 s: team1 respawn_wait_s: 0 vs 3
- 758 s: team1 respawn_wait_s: 0 vs 2
- 759 s: team1 respawn_wait_s: 0 vs 1
- 783 s: team1 heroes_alive: 4 vs 5
- 791 s: team1 heroes_alive: 6 vs 5
- 843 s: team1 heroes_alive: 3 vs 4
- 854 s: team1 heroes_alive: 6 vs 5
- 912 s: team1 heroes_alive: 5 vs 4
- 1010 s: team1 heroes_alive: 4 vs 3; team1 respawn_wait_s: 28 vs 29
- 1037 s: team1 heroes_alive: 5 vs 4
- 1104 s: team1 heroes_alive: 2 vs 1
- 1134 s: team1 heroes_alive: 4 vs 3; team1 respawn_wait_s: 9 vs 10

## 157245594

Mid Bosses in the dump (killed, claimed, second): [('Team1', 'Team0', 1175), ('Team1', 'Team0', 1629)]

Stats snapshots:
- 1202 s: team0 kills: 30 vs 29; team1 kills: 30 vs 33
- 1502 s: team0 kills: 33 vs 32; team1 kills: 42 vs 44

Every second:
- 1152 s: team0 heroes_alive: 2 vs 3
- 1175-1182 s: team0 mid_boss_claims: 0 vs 1; team0 last_mid_boss_claim_s: None vs 1175; team1 mid_boss_claims: 1 vs 0; team1 last_mid_boss_claim_s: 1175 vs None
- 1188 s: team0 heroes_alive: 4 vs 5; team0 respawn_wait_s: 1 vs 0; team1 heroes_alive: 6 vs 5
- 1263 s: team1 heroes_alive: 4 vs 5
- 1270 s: team1 heroes_alive: 6 vs 5; team1 respawn_wait_s: 0 vs 1
- 1271 s: team0 heroes_alive: 2 vs 3
- 1382 s: team0 heroes_alive: 3 vs 4; team0 respawn_wait_s: 57 vs 56
- 1409 s: team0 heroes_alive: 5 vs 4
- 1560 s: team0 walkers: 2 vs 1
- 1592 s: team1 heroes_alive: 6 vs 5
- 1629-1636 s: team0 mid_boss_claims: 1 vs 2; team0 last_mid_boss_claim_s: 1175 vs 1629; team1 mid_boss_claims: 1 vs 0; team1 last_mid_boss_claim_s: 1629 vs None
- 1748 s: team0 heroes_alive: 4 vs 3; team0 respawn_wait_s: 119 vs 141

## 157279879

Mid Bosses in the dump (killed, claimed, second): [('Team1', 'Team1', 972), ('Team1', 'Team1', 1447)]

Stats snapshots:
- 722 s: team1 kills: 9 vs 8
- 902 s: team0 kills: 18 vs 17; team1 kills: 14 vs 13
- 1202 s: team0 kills: 23 vs 24
- 1502 s: team0 kills: 28 vs 29; team0 respawn_wait_s: 3 vs 4

Every second:
- 944 s: team1 heroes_alive: 6 vs 5; team1 respawn_wait_s: 0 vs 1
- 964 s: team0 heroes_alive: 2 vs 3
- 972 s: team0 heroes_alive: 4 vs 5
- 999 s: team0 heroes_alive: 4 vs 5; team0 respawn_wait_s: 50 vs 19
- 1000 s: team0 respawn_wait_s: 48 vs 49
- 1001 s: team0 respawn_wait_s: 46 vs 47
- 1002 s: team0 respawn_wait_s: 44 vs 45
- 1003 s: team0 respawn_wait_s: 42 vs 43
- 1004 s: team0 respawn_wait_s: 40 vs 41
- 1005 s: team0 respawn_wait_s: 38 vs 39
- 1006 s: team0 respawn_wait_s: 36 vs 37
- 1007 s: team0 respawn_wait_s: 34 vs 35
- 1008 s: team0 respawn_wait_s: 32 vs 33
- 1009 s: team0 respawn_wait_s: 30 vs 31
- 1010 s: team0 respawn_wait_s: 28 vs 29
- 1011 s: team0 respawn_wait_s: 26 vs 27
- 1012 s: team0 respawn_wait_s: 24 vs 25
- 1013 s: team0 respawn_wait_s: 22 vs 23
- 1014 s: team0 respawn_wait_s: 20 vs 21
- 1015 s: team0 respawn_wait_s: 18 vs 19
- 1016 s: team0 respawn_wait_s: 16 vs 17
- 1017 s: team0 respawn_wait_s: 14 vs 15
- 1018 s: team0 respawn_wait_s: 12 vs 13
- 1019 s: team0 respawn_wait_s: 11 vs 12
- 1020 s: team0 respawn_wait_s: 10 vs 11
- 1021 s: team0 respawn_wait_s: 9 vs 10
- 1022 s: team0 respawn_wait_s: 8 vs 9
- 1023 s: team0 respawn_wait_s: 40 vs 41
- 1024 s: team0 respawn_wait_s: 38 vs 39
- 1025 s: team0 respawn_wait_s: 36 vs 37
- 1026 s: team0 respawn_wait_s: 34 vs 35
- 1027 s: team0 respawn_wait_s: 32 vs 33
- 1028 s: team0 respawn_wait_s: 30 vs 31
- 1029 s: team0 respawn_wait_s: 28 vs 29
- 1030 s: team0 respawn_wait_s: 26 vs 27
- 1215 s: team1 heroes_alive: 5 vs 6
- 1351 s: team1 heroes_alive: 4 vs 3
- 1450 s: team0 heroes_alive: 4 vs 3; team0 respawn_wait_s: 17 vs 19
- 1452 s: team0 heroes_alive: 3 vs 4; team0 respawn_wait_s: 68 vs 15
- 1453 s: team0 respawn_wait_s: 66 vs 67
- 1454 s: team0 respawn_wait_s: 64 vs 65
- 1455 s: team0 respawn_wait_s: 62 vs 63
- 1456 s: team0 respawn_wait_s: 60 vs 61
- 1457 s: team0 respawn_wait_s: 58 vs 59
- 1458 s: team0 respawn_wait_s: 56 vs 57
- 1459 s: team0 respawn_wait_s: 54 vs 55
- 1460 s: team0 respawn_wait_s: 52 vs 53
- 1461 s: team0 respawn_wait_s: 50 vs 51
- 1462 s: team0 respawn_wait_s: 48 vs 49
- 1463 s: team0 heroes_alive: 3 vs 4; team0 respawn_wait_s: 46 vs 47
- 1464 s: team0 respawn_wait_s: 44 vs 45
- 1465 s: team0 respawn_wait_s: 42 vs 43
- 1466 s: team0 respawn_wait_s: 40 vs 41
- 1467 s: team0 respawn_wait_s: 38 vs 39
- 1468 s: team0 respawn_wait_s: 37 vs 38
- 1469 s: team0 respawn_wait_s: 36 vs 37
- 1470 s: team0 respawn_wait_s: 35 vs 36
- 1471 s: team0 respawn_wait_s: 34 vs 35
- 1472 s: team0 respawn_wait_s: 33 vs 34
- 1473 s: team0 respawn_wait_s: 32 vs 33
- 1474 s: team0 respawn_wait_s: 31 vs 32
- 1475 s: team0 respawn_wait_s: 30 vs 31
- 1476 s: team0 respawn_wait_s: 29 vs 30
- 1477 s: team0 respawn_wait_s: 28 vs 29
- 1478 s: team0 respawn_wait_s: 27 vs 28
- 1479 s: team0 respawn_wait_s: 26 vs 27
- 1480 s: team0 respawn_wait_s: 25 vs 26
- 1481 s: team0 respawn_wait_s: 24 vs 25
- 1482 s: team0 respawn_wait_s: 23 vs 24
- 1483 s: team0 respawn_wait_s: 22 vs 23
- 1484 s: team0 respawn_wait_s: 21 vs 22
- 1485 s: team0 respawn_wait_s: 20 vs 21
- 1486 s: team0 respawn_wait_s: 19 vs 20
- 1487 s: team0 respawn_wait_s: 18 vs 19
- 1488 s: team0 respawn_wait_s: 17 vs 18
- 1489 s: team0 respawn_wait_s: 16 vs 17
- 1490 s: team0 respawn_wait_s: 15 vs 16
- 1491 s: team0 respawn_wait_s: 14 vs 15
- 1492 s: team0 respawn_wait_s: 13 vs 14
- 1493 s: team0 respawn_wait_s: 12 vs 13
- 1494 s: team0 respawn_wait_s: 11 vs 12
- 1495 s: team0 respawn_wait_s: 10 vs 11
- 1496 s: team0 respawn_wait_s: 9 vs 10
- 1497 s: team0 respawn_wait_s: 8 vs 9
- 1498 s: team0 respawn_wait_s: 7 vs 8
- 1499 s: team0 respawn_wait_s: 6 vs 7
- 1500 s: team0 respawn_wait_s: 5 vs 6
- 1501 s: team0 respawn_wait_s: 4 vs 5
- 1502 s: team0 respawn_wait_s: 3 vs 4
- 1503 s: team0 respawn_wait_s: 2 vs 3

## 157278939

Mid Bosses in the dump (killed, claimed, second): [('Team1', 'Team1', 1127), ('Team0', 'Team1', 1576)]

Stats snapshots:
- 902 s: team0 kills: 18 vs 16; team1 kills: 23 vs 22
- 1202 s: team0 kills: 24 vs 23; team1 kills: 37 vs 35
- 1502 s: team1 kills: 45 vs 43

Every second:
- 834 s: team0 respawn_wait_s: 0 vs 24
- 835 s: team0 respawn_wait_s: 0 vs 23
- 836 s: team0 respawn_wait_s: 0 vs 22
- 837 s: team0 respawn_wait_s: 0 vs 21
- 838 s: team0 respawn_wait_s: 0 vs 20
- 839 s: team0 respawn_wait_s: 0 vs 19
- 840 s: team0 respawn_wait_s: 0 vs 18
- 841 s: team0 respawn_wait_s: 0 vs 17
- 842 s: team0 respawn_wait_s: 0 vs 16
- 843 s: team0 respawn_wait_s: 0 vs 15
- 844 s: team0 respawn_wait_s: 0 vs 14
- 845 s: team0 respawn_wait_s: 0 vs 13
- 846 s: team0 respawn_wait_s: 0 vs 12
- 847 s: team0 respawn_wait_s: 0 vs 11
- 848 s: team0 respawn_wait_s: 0 vs 10
- 849 s: team0 respawn_wait_s: 0 vs 9
- 850 s: team0 respawn_wait_s: 0 vs 8
- 851 s: team0 respawn_wait_s: 0 vs 7
- 852 s: team0 respawn_wait_s: 0 vs 6
- 853 s: team0 respawn_wait_s: 0 vs 5
- 854 s: team0 respawn_wait_s: 0 vs 4
- 855 s: team0 respawn_wait_s: 0 vs 3
- 856 s: team0 respawn_wait_s: 0 vs 2
- 857 s: team0 respawn_wait_s: 0 vs 1
- 941 s: team0 heroes_alive: 5 vs 6; team0 respawn_wait_s: 1 vs 0
- 1029 s: team1 heroes_alive: 5 vs 6
- 1097 s: team1 heroes_alive: 5 vs 6
- 1098 s: team0 heroes_alive: 3 vs 2
- 1218 s: team0 heroes_alive: 4 vs 6
- 1236 s: team1 heroes_alive: 6 vs 5
- 1305 s: team0 heroes_alive: 3 vs 4; team0 respawn_wait_s: 55 vs 53
- 1328 s: team0 heroes_alive: 5 vs 4; team0 respawn_wait_s: 6 vs 7
- 1444 s: team0 heroes_alive: 5 vs 6; team0 respawn_wait_s: 2 vs 0
- 1465 s: team1 heroes_alive: 2 vs 1
- 1576-1584 s: team0 mid_boss_claims: 1 vs 0; team0 last_mid_boss_claim_s: 1576 vs None; team1 mid_boss_claims: 1 vs 2; team1 last_mid_boss_claim_s: 1127 vs 1576
- 1627 s: team1 heroes_alive: 0 vs 1
- 1654 s: team0 patrons: 1 vs 0
- 1661 s: team0 walkers: 3 vs 2
- 1766 s: team1 heroes_alive: 1 vs 2; team1 respawn_wait_s: 202 vs 133
- 1767 s: team1 respawn_wait_s: 197 vs 198
- 1768 s: team1 respawn_wait_s: 192 vs 193
- 1769 s: team1 respawn_wait_s: 187 vs 188
- 1770 s: team1 respawn_wait_s: 182 vs 183
- 1771 s: team1 respawn_wait_s: 177 vs 178
- 1772 s: team1 respawn_wait_s: 172 vs 173
- 1773 s: team1 respawn_wait_s: 167 vs 168
- 1774 s: team1 respawn_wait_s: 162 vs 163
- 1775 s: team1 respawn_wait_s: 226 vs 227
- 1776 s: team1 respawn_wait_s: 220 vs 221
- 1777 s: team1 respawn_wait_s: 214 vs 215

## 157312094

Mid Bosses in the dump (killed, claimed, second): [('Team1', 'Team1', 1049), ('Team1', 'Team1', 1565)]

Stats snapshots:
- 722 s: team0 kills: 9 vs 8
- 902 s: team0 kills: 11 vs 10
- 1202 s: team0 kills: 13 vs 14; team1 kills: 37 vs 36
- 1502 s: team0 kills: 16 vs 18; team1 kills: 43 vs 42; team1 heroes_alive: 5 vs 6

Every second:
- 231 s: team0 heroes_alive: 5 vs 6
- 383 s: team0 heroes_alive: 5 vs 6; team0 respawn_wait_s: 1 vs 0
- 479 s: team0 heroes_alive: 6 vs 5
- 647 s: team1 heroes_alive: 5 vs 4
- 702 s: team1 heroes_alive: 5 vs 4; team1 respawn_wait_s: 12 vs 13
- 724 s: team1 heroes_alive: 6 vs 5
- 830 s: team0 heroes_alive: 5 vs 6
- 1000 s: team0 heroes_alive: 4 vs 5; team0 respawn_wait_s: 8 vs 7
- 1006 s: team0 heroes_alive: 6 vs 5; team0 respawn_wait_s: 0 vs 1
- 1045 s: team0 heroes_alive: 3 vs 2
- 1059 s: team0 heroes_alive: 4 vs 5; team0 respawn_wait_s: 10 vs 9
- 1067 s: team0 heroes_alive: 6 vs 5; team0 respawn_wait_s: 0 vs 1
- 1426 s: team0 heroes_alive: 4 vs 3
- 1502 s: team1 heroes_alive: 5 vs 6
- 1576 s: team0 heroes_alive: 3 vs 4; team0 respawn_wait_s: 44 vs 43
- 1680 s: team0 heroes_alive: 3 vs 4; team0 respawn_wait_s: 112 vs 110

## 157312444

Mid Bosses in the dump (killed, claimed, second): [('Team0', 'Team0', 1227)]

Stats snapshots: no mismatch.

Every second:
- 313 s: team1 heroes_alive: 4 vs 5; team1 respawn_wait_s: 10 vs 9
- 363 s: team0 heroes_alive: 5 vs 4
- 390 s: team1 heroes_alive: 5 vs 4; team1 respawn_wait_s: 3 vs 4
- 392 s: team1 heroes_alive: 6 vs 5; team1 respawn_wait_s: 0 vs 1
- 416 s: team0 heroes_alive: 6 vs 5
- 439 s: team0 heroes_alive: 4 vs 5; team0 respawn_wait_s: 5 vs 4
- 664 s: team1 heroes_alive: 6 vs 5
- 913 s: team1 heroes_alive: 5 vs 4
- 1103 s: team1 heroes_alive: 6 vs 5
- 1170 s: team0 heroes_alive: 5 vs 6

## 157337251

Mid Bosses in the dump (killed, claimed, second): [('Team1', 'Team1', 1120), ('Team0', 'Team0', 1742), ('Team1', 'Team1', 2144)]

Stats snapshots:
- 362 s: team1 kills: 5 vs 4
- 542 s: team1 kills: 5 vs 4
- 722 s: team1 kills: 8 vs 7
- 902 s: team1 kills: 14 vs 12
- 1202 s: team0 kills: 14 vs 15; team1 kills: 19 vs 17
- 1502 s: team0 kills: 20 vs 23; team1 kills: 26 vs 24
- 1802 s: team0 kills: 29 vs 32; team1 kills: 34 vs 35
- 2102 s: team0 kills: 37 vs 40; team1 kills: 43 vs 44
- 2402 s: team0 kills: 37 vs 41; team1 kills: 45 vs 46

Every second:
- 440 s: team1 heroes_alive: 4 vs 5; team1 respawn_wait_s: 6 vs 5
- 606 s: team1 heroes_alive: 6 vs 5
- 745 s: team1 heroes_alive: 4 vs 5; team1 respawn_wait_s: 22 vs 21
- 891 s: team1 heroes_alive: 5 vs 4
- 911 s: team1 heroes_alive: 5 vs 6
- 1220 s: team0 heroes_alive: 5 vs 6
- 1325 s: team1 heroes_alive: 5 vs 6
- 1473 s: team0 heroes_alive: 5 vs 4; team0 respawn_wait_s: 28 vs 29
- 1570 s: team0 heroes_alive: 5 vs 4; team0 respawn_wait_s: 21 vs 23
- 1700 s: team0 heroes_alive: 3 vs 4; team0 respawn_wait_s: 88 vs 87
- 1723 s: team1 heroes_alive: 2 vs 3
- 1733 s: team0 heroes_alive: 4 vs 5
- 1735 s: team1 heroes_alive: 3 vs 4
- 1889 s: team0 heroes_alive: 3 vs 4; team0 respawn_wait_s: 43 vs 42
- 1891 s: team0 heroes_alive: 5 vs 4; team0 respawn_wait_s: 37 vs 38
- 2084 s: team1 heroes_alive: 3 vs 4

## 157348296

Mid Bosses in the dump (killed, claimed, second): [('Team1', 'Team1', 1291)]

Stats snapshots:
- 182 s: team1 kills: 2 vs 0
- 362 s: team0 heroes_alive: 6 vs 5; team1 kills: 7 vs 5
- 542 s: team1 kills: 14 vs 12
- 722 s: team1 kills: 15 vs 13
- 902 s: team1 kills: 20 vs 18
- 1202 s: team1 kills: 23 vs 21
- 1502 s: team1 kills: 29 vs 27

Every second:
- 145 s: team1 respawn_wait_s: 0 vs 3
- 146 s: team1 respawn_wait_s: 0 vs 2
- 147 s: team1 respawn_wait_s: 0 vs 1
- 253 s: team0 heroes_alive: 5 vs 6
- 353 s: team0 heroes_alive: 4 vs 5
- 362 s: team0 heroes_alive: 6 vs 5
- 514 s: team0 heroes_alive: 5 vs 6; team0 respawn_wait_s: 15 vs 0
- 515 s: team0 respawn_wait_s: 14 vs 15
- 516 s: team0 respawn_wait_s: 13 vs 14
- 517 s: team0 respawn_wait_s: 12 vs 13
- 518 s: team0 respawn_wait_s: 11 vs 12
- 519 s: team0 respawn_wait_s: 10 vs 11
- 520 s: team0 respawn_wait_s: 9 vs 10
- 521 s: team0 respawn_wait_s: 8 vs 9
- 522 s: team0 respawn_wait_s: 7 vs 8
- 523 s: team0 respawn_wait_s: 6 vs 7
- 524 s: team0 respawn_wait_s: 5 vs 6
- 525 s: team0 respawn_wait_s: 4 vs 5
- 526 s: team0 respawn_wait_s: 3 vs 4
- 527 s: team0 respawn_wait_s: 2 vs 3
- 528 s: team0 respawn_wait_s: 1 vs 2
- 529 s: team0 respawn_wait_s: 0 vs 1
- 546 s: team0 heroes_alive: 4 vs 3
- 874 s: team1 heroes_alive: 6 vs 5
- 1177 s: team1 heroes_alive: 5 vs 6
- 1224 s: team0 heroes_alive: 5 vs 6; team0 respawn_wait_s: 40 vs 0
- 1225 s: team0 respawn_wait_s: 39 vs 40
- 1226 s: team0 respawn_wait_s: 38 vs 39
- 1227 s: team0 respawn_wait_s: 37 vs 38
- 1228 s: team0 respawn_wait_s: 36 vs 37
- 1229 s: team0 respawn_wait_s: 35 vs 36
- 1230 s: team0 respawn_wait_s: 34 vs 35
- 1231 s: team0 respawn_wait_s: 33 vs 34
- 1232 s: team0 respawn_wait_s: 32 vs 33
- 1233 s: team0 respawn_wait_s: 31 vs 32
- 1234 s: team0 respawn_wait_s: 30 vs 31
- 1235 s: team0 respawn_wait_s: 29 vs 30
- 1236 s: team0 respawn_wait_s: 28 vs 29
- 1237 s: team0 respawn_wait_s: 27 vs 28
- 1238 s: team0 respawn_wait_s: 26 vs 27
- 1239 s: team0 respawn_wait_s: 25 vs 26
- 1240 s: team0 respawn_wait_s: 24 vs 25
- 1241 s: team0 respawn_wait_s: 23 vs 24
- 1242 s: team0 respawn_wait_s: 22 vs 23
- 1243 s: team0 respawn_wait_s: 21 vs 22
- 1244 s: team0 respawn_wait_s: 20 vs 21
- 1245 s: team0 respawn_wait_s: 19 vs 20
- 1246 s: team0 respawn_wait_s: 18 vs 19
- 1247 s: team0 respawn_wait_s: 57 vs 58
- 1248 s: team0 respawn_wait_s: 95 vs 96
- 1249 s: team0 respawn_wait_s: 92 vs 93
- 1250 s: team0 respawn_wait_s: 89 vs 90
- 1251 s: team0 respawn_wait_s: 86 vs 87
- 1252 s: team0 respawn_wait_s: 83 vs 84
- 1253 s: team0 respawn_wait_s: 80 vs 81
- 1254 s: team0 respawn_wait_s: 77 vs 78
- 1255 s: team0 respawn_wait_s: 74 vs 75
- 1256 s: team0 respawn_wait_s: 71 vs 72
- 1257 s: team0 respawn_wait_s: 68 vs 69
- 1258 s: team0 respawn_wait_s: 65 vs 66
- 1259 s: team0 respawn_wait_s: 102 vs 103
- 1260 s: team0 respawn_wait_s: 98 vs 99
- 1261 s: team0 respawn_wait_s: 94 vs 95
- 1262 s: team0 respawn_wait_s: 90 vs 91
- 1263 s: team0 respawn_wait_s: 86 vs 87
- 1343 s: team0 heroes_alive: 4 vs 5

## Known differences

- Kills: the live team kills are compared with the other team's deaths to an enemy hero in the
  dump, which the dump records per death. The dump's per-player kills do not always add up to them.
- Stats delay: a stats snapshot stamped S in the dump holds net worth and kills as live has them at
  second S + 2, so its training row, and this comparison, are at S + 2. A net worth update that
  lands within that second can still differ.
- Mid Boss claim: the dump gives the claim to the killing team, dated at the kill, and to the
  other team if it picks up the last Rejuvenator. Live does the same, so a steal shows a few
  seconds after the kill, at the other team's pickup.
- Last Stand: when a Patron loses its first phase, the remaining respawn time of its team's dead
  heroes is cut. The dump's death duration leaves the cut out; training applies it, and the result
  matches the live respawns to the second (one hero 1 s off, in 157245594).
- One-second differences: the dump keeps whole seconds, so a death, respawn or building that falls
  close to a second boundary can land one second apart.
- Respawn wait: both sides use the same respawn table from the time of death, so they differ only
  when a death time is a second apart, or when a hero was already dead when the stream was joined
  (live does not know when it died and counts a wait of 0).
