# Live parity

GameState replayed from each recording, compared with `game_state_at` built from the dump at every
stats snapshot the recording covers. Objective counts, Mid Boss kills and claims, kills and heroes
alive must match exactly; net worth within 1% per team. The probability difference
at a snapshot is between the live and the dump state, with the picked model.

| match | live seconds | snapshots covered | with a mismatch | live kills equal dump deaths | dump net worth equals live 2 s later | max probability difference |
|---|---|---|---|---|---|---|
| 157279687 | 749-1333 | 2 of 6 | 2 | 2 of 2 | 2 of 2 | 0.0017 |
| 157245594 | 1006-1758 | 2 of 7 | 2 | 2 of 2 | 2 of 2 | 0.0046 |
| 157279879 | 702-1645 | 4 of 7 | 4 | 4 of 4 | 3 of 4 | 0.0065 |
| 157278939 | 834-1777 | 3 of 7 | 3 | 3 of 3 | 3 of 3 | 0.0055 |
| 157312094 | 172-1720 | 7 of 7 | 5 | 7 of 7 | 6 of 7 | 0.0175 |
| 157312444 | 126-1380 | 6 of 6 | 2 | 6 of 6 | 5 of 6 | 0.0207 |

Buildings, Mid Bosses and heroes alive have event times in the dump, so they are also compared at
every second the recording covers before the end of the match. The probability difference there
is between the live state and the same state with the dump's values for these fields.

| match | seconds compared | with a mismatch | max probability difference | seconds above 0.02 | gaps | winner live / dump |
|---|---|---|---|---|---|---|
| 157279687 | 585 | 16 | 0.0033 | 0 | none | Team0 / Team0 |
| 157245594 | 753 | 57 | 0.0481 | 19 | none | Team1 / Team1 |
| 157279879 | 944 | 9 | 0.0253 | 1 | none | Team1 / Team1 |
| 157278939 | 944 | 51 | 0.1221 | 44 | none | Team0 / Team0 |
| 157312094 | 1549 | 26 | 0.0075 | 0 | none | Team1 / Team1 |
| 157312444 | 1255 | 10 | 0.0085 | 0 | none | Team0 / Team0 |

## 157279687

Mid Bosses in the dump (killed, claimed, second): [('Team0', 'Team0', 971)]

Stats snapshots:
- 900 s: team0 kills: 34 vs 31
- 1200 s: team0 kills: 51 vs 48; team1 kills: 10 vs 13

Every second:
- 783 s: team1 heroes_alive: 4 vs 5
- 791 s: team1 heroes_alive: 6 vs 5
- 843 s: team1 heroes_alive: 3 vs 4
- 854 s: team1 heroes_alive: 6 vs 5
- 912 s: team1 heroes_alive: 5 vs 4
- 1010 s: team1 heroes_alive: 4 vs 3
- 1037 s: team1 heroes_alive: 5 vs 4
- 1104 s: team1 heroes_alive: 2 vs 1
- 1134 s: team1 heroes_alive: 4 vs 3
- 1268-1271 s: team1 heroes_alive: 6 vs 4
- 1272-1274 s: team1 heroes_alive: 6 vs 5

## 157245594

Mid Bosses in the dump (killed, claimed, second): [('Team1', 'Team0', 1175), ('Team1', 'Team0', 1629)]

Stats snapshots:
- 1200 s: team0 kills: 30 vs 29; team1 kills: 30 vs 33
- 1500 s: team0 kills: 33 vs 32; team1 kills: 42 vs 44

Every second:
- 1152 s: team0 heroes_alive: 2 vs 3
- 1175-1182 s: team0 mid_boss_claims: 0 vs 1; team0 last_mid_boss_claim_s: None vs 1175; team1 mid_boss_claims: 1 vs 0; team1 last_mid_boss_claim_s: 1175 vs None
- 1188 s: team0 heroes_alive: 4 vs 5; team1 heroes_alive: 6 vs 5
- 1263 s: team1 heroes_alive: 4 vs 5
- 1270 s: team1 heroes_alive: 6 vs 5
- 1271 s: team0 heroes_alive: 2 vs 3
- 1382 s: team0 heroes_alive: 3 vs 4
- 1409 s: team0 heroes_alive: 5 vs 4
- 1560 s: team0 walkers: 2 vs 1
- 1592 s: team1 heroes_alive: 6 vs 5
- 1629-1636 s: team0 mid_boss_claims: 1 vs 2; team0 last_mid_boss_claim_s: 1175 vs 1629; team1 mid_boss_claims: 1 vs 0; team1 last_mid_boss_claim_s: 1629 vs None
- 1727 s: team0 heroes_alive: 4 vs 2
- 1728-1737 s: team0 heroes_alive: 5 vs 2
- 1738-1741 s: team0 heroes_alive: 4 vs 1
- 1742-1744 s: team0 heroes_alive: 3 vs 0
- 1745-1747 s: team0 heroes_alive: 3 vs 2
- 1748-1758 s: team0 heroes_alive: 4 vs 3

## 157279879

Mid Bosses in the dump (killed, claimed, second): [('Team1', 'Team1', 972), ('Team1', 'Team1', 1447)]

Stats snapshots:
- 720 s: team1 kills: 9 vs 8
- 900 s: team0 kills: 18 vs 17; team1 kills: 14 vs 13
- 1200 s: team0 kills: 23 vs 24
- 1500 s: team0 kills: 28 vs 29

Every second:
- 944 s: team1 heroes_alive: 6 vs 5
- 964 s: team0 heroes_alive: 2 vs 3
- 972 s: team0 heroes_alive: 4 vs 5
- 999 s: team0 heroes_alive: 4 vs 5
- 1215 s: team1 heroes_alive: 5 vs 6
- 1351 s: team1 heroes_alive: 4 vs 3
- 1450 s: team0 heroes_alive: 4 vs 3
- 1452 s: team0 heroes_alive: 3 vs 4
- 1463 s: team0 heroes_alive: 3 vs 4

## 157278939

Mid Bosses in the dump (killed, claimed, second): [('Team1', 'Team1', 1127), ('Team0', 'Team1', 1576)]

Stats snapshots:
- 900 s: team0 kills: 18 vs 16; team1 kills: 23 vs 22
- 1200 s: team0 kills: 24 vs 23; team1 kills: 37 vs 35
- 1500 s: team1 kills: 45 vs 43

Every second:
- 941 s: team0 heroes_alive: 5 vs 6
- 1029 s: team1 heroes_alive: 5 vs 6
- 1097 s: team1 heroes_alive: 5 vs 6
- 1098 s: team0 heroes_alive: 3 vs 2
- 1218 s: team0 heroes_alive: 4 vs 6
- 1236 s: team1 heroes_alive: 6 vs 5
- 1305 s: team0 heroes_alive: 3 vs 4
- 1328 s: team0 heroes_alive: 5 vs 4
- 1444 s: team0 heroes_alive: 5 vs 6
- 1465 s: team1 heroes_alive: 2 vs 1
- 1576-1584 s: team0 mid_boss_claims: 1 vs 0; team0 last_mid_boss_claim_s: 1576 vs None; team1 mid_boss_claims: 1 vs 2; team1 last_mid_boss_claim_s: 1127 vs 1576
- 1627 s: team1 heroes_alive: 0 vs 1
- 1654 s: team0 patrons: 1 vs 0
- 1661 s: team0 walkers: 3 vs 2
- 1665-1668 s: team1 heroes_alive: 3 vs 1
- 1669-1670 s: team1 heroes_alive: 3 vs 2
- 1671 s: team1 heroes_alive: 4 vs 2
- 1672 s: team1 heroes_alive: 5 vs 2
- 1673-1677 s: team1 heroes_alive: 6 vs 2
- 1678-1690 s: team1 heroes_alive: 6 vs 3
- 1691 s: team1 heroes_alive: 6 vs 4
- 1692 s: team1 heroes_alive: 6 vs 5
- 1766 s: team1 heroes_alive: 1 vs 2

## 157312094

Mid Bosses in the dump (killed, claimed, second): [('Team1', 'Team1', 1049), ('Team1', 'Team1', 1565)]

Stats snapshots:
- 180 s: team1 net_worth: 10801 vs 10942
- 720 s: team0 kills: 9 vs 8
- 900 s: team0 kills: 11 vs 10; team1 net_worth: 86641 vs 88086
- 1200 s: team0 kills: 13 vs 14; team1 kills: 37 vs 36
- 1500 s: team0 kills: 16 vs 18; team1 kills: 43 vs 42

Every second:
- 231 s: team0 heroes_alive: 5 vs 6
- 383 s: team0 heroes_alive: 5 vs 6
- 479 s: team0 heroes_alive: 6 vs 5
- 647 s: team1 heroes_alive: 5 vs 4
- 702 s: team1 heroes_alive: 5 vs 4
- 724 s: team1 heroes_alive: 6 vs 5
- 830 s: team0 heroes_alive: 5 vs 6
- 1000 s: team0 heroes_alive: 4 vs 5
- 1006 s: team0 heroes_alive: 6 vs 5
- 1045 s: team0 heroes_alive: 3 vs 2
- 1059 s: team0 heroes_alive: 4 vs 5
- 1067 s: team0 heroes_alive: 6 vs 5
- 1426 s: team0 heroes_alive: 4 vs 3
- 1502 s: team1 heroes_alive: 5 vs 6
- 1576 s: team0 heroes_alive: 3 vs 4
- 1680 s: team0 heroes_alive: 3 vs 4
- 1711-1715 s: team0 heroes_alive: 3 vs 2
- 1716-1717 s: team0 heroes_alive: 2 vs 1
- 1718-1720 s: team0 heroes_alive: 1 vs 0

## 157312444

Mid Bosses in the dump (killed, claimed, second): [('Team0', 'Team0', 1227)]

Stats snapshots:
- 180 s: team0 net_worth: 12148 vs 12316; team1 net_worth: 10514 vs 10735
- 540 s: team0 kills: 19 vs 20; team0 net_worth: 49516 vs 50370

Every second:
- 313 s: team1 heroes_alive: 4 vs 5
- 363 s: team0 heroes_alive: 5 vs 4
- 390 s: team1 heroes_alive: 5 vs 4
- 392 s: team1 heroes_alive: 6 vs 5
- 416 s: team0 heroes_alive: 6 vs 5
- 439 s: team0 heroes_alive: 4 vs 5
- 664 s: team1 heroes_alive: 6 vs 5
- 913 s: team1 heroes_alive: 5 vs 4
- 1103 s: team1 heroes_alive: 6 vs 5
- 1170 s: team0 heroes_alive: 5 vs 6

## Known differences

- Kills: the live team kills are compared with the other team's deaths to an enemy hero in the
  dump, which the dump records per death. The dump's per-player kills do not always add up to them.
- Net worth: the dump's stats snapshot at T holds the net worth live has at second T + 2, so a
  training row at T carries net worth and kills from about 2 s after T. The differences within 1%
  at T are this delay.
- Mid Boss claim: the dump gives the claim to the killing team, dated at the kill, and to the
  other team if it picks up the last Rejuvenator. Live does the same, so a steal shows a few
  seconds after the kill, at the other team's pickup.
- Late respawns: late in a game the dead heroes of a team can respawn together, earlier than the
  death duration in the dump says (seen 10 to 18 s after that team's Patron lost its first phase).
  Live counts them alive from the respawn; training used the dump's duration.
- One-second differences: the dump keeps whole seconds, so a death, respawn or building that falls
  close to a second boundary can land one second apart.
