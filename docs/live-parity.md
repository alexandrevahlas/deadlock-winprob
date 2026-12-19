# Live parity

GameState replayed from each recording, compared with `game_state_at` built from the dump at every
stats snapshot the recording covers. Objective counts, Mid Boss kills and claims, kills and heroes
alive must match exactly; net worth within 1% per team.

Buildings, Mid Bosses and deaths have event times in the dump, so they are also compared at every
second the recording covers before the end of the match.

| match | live seconds | snapshots covered | snapshots with a mismatch | seconds compared | seconds with a mismatch | gaps |
|---|---|---|---|---|---|---|
| 157279687 | 749-1374 | 2 of 6 | 2 | 586 | 23 | none |
| 157245594 | 1006-1799 | 2 of 7 | 2 | 754 | 58 | none |
| 157279879 | 702-1686 | 4 of 7 | 4 | 945 | 21 | none |
| 157278939 | 834-1818 | 3 of 7 | 3 | 944 | 58 | none |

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
- 971-977 s: team0 mid_boss_claims: 0 vs 1; team0 last_mid_boss_claim_s: None vs 971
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
- 1175-1182 s: team0 mid_boss_claims: 0 vs 1; team0 last_mid_boss_claim_s: None vs 1175
- 1188 s: team0 heroes_alive: 4 vs 5; team1 heroes_alive: 6 vs 5
- 1263 s: team1 heroes_alive: 4 vs 5
- 1270 s: team1 heroes_alive: 6 vs 5
- 1271 s: team0 heroes_alive: 2 vs 3
- 1382 s: team0 heroes_alive: 3 vs 4
- 1409 s: team0 heroes_alive: 5 vs 4
- 1560 s: team0 walkers: 2 vs 1
- 1592 s: team1 heroes_alive: 6 vs 5
- 1629-1635 s: team0 mid_boss_claims: 1 vs 2; team0 last_mid_boss_claim_s: 1175 vs 1629
- 1636 s: team0 mid_boss_claims: 1 vs 2; team0 last_mid_boss_claim_s: 1175 vs 1629; team1 mid_boss_claims: 1 vs 0; team1 last_mid_boss_claim_s: 1629 vs None
- 1727 s: team0 heroes_alive: 4 vs 2
- 1728-1737 s: team0 heroes_alive: 5 vs 2
- 1738-1741 s: team0 heroes_alive: 4 vs 1
- 1742-1744 s: team0 heroes_alive: 3 vs 0
- 1745-1747 s: team0 heroes_alive: 3 vs 2
- 1748-1759 s: team0 heroes_alive: 4 vs 3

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
- 972 s: team0 heroes_alive: 4 vs 5; team1 mid_boss_claims: 0 vs 1; team1 last_mid_boss_claim_s: None vs 972
- 973-979 s: team1 mid_boss_claims: 0 vs 1; team1 last_mid_boss_claim_s: None vs 972
- 999 s: team0 heroes_alive: 4 vs 5
- 1215 s: team1 heroes_alive: 5 vs 6
- 1351 s: team1 heroes_alive: 4 vs 3
- 1447-1449 s: team1 mid_boss_claims: 1 vs 2; team1 last_mid_boss_claim_s: 972 vs 1447
- 1450 s: team0 heroes_alive: 4 vs 3; team1 mid_boss_claims: 1 vs 2; team1 last_mid_boss_claim_s: 972 vs 1447
- 1451 s: team1 mid_boss_claims: 1 vs 2; team1 last_mid_boss_claim_s: 972 vs 1447
- 1452 s: team0 heroes_alive: 3 vs 4; team1 mid_boss_claims: 1 vs 2; team1 last_mid_boss_claim_s: 972 vs 1447
- 1453 s: team1 mid_boss_claims: 1 vs 2; team1 last_mid_boss_claim_s: 972 vs 1447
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
- 1127-1133 s: team1 mid_boss_claims: 0 vs 1; team1 last_mid_boss_claim_s: None vs 1127
- 1218 s: team0 heroes_alive: 4 vs 6
- 1236 s: team1 heroes_alive: 6 vs 5
- 1305 s: team0 heroes_alive: 3 vs 4
- 1328 s: team0 heroes_alive: 5 vs 4
- 1444 s: team0 heroes_alive: 5 vs 6
- 1465 s: team1 heroes_alive: 2 vs 1
- 1576-1582 s: team1 mid_boss_claims: 1 vs 2; team1 last_mid_boss_claim_s: 1127 vs 1576
- 1583-1584 s: team0 mid_boss_claims: 1 vs 0; team0 last_mid_boss_claim_s: 1576 vs None; team1 mid_boss_claims: 1 vs 2; team1 last_mid_boss_claim_s: 1127 vs 1576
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

## Known differences

- Kills: at all 11 compared snapshots, the live team kills equal the other team's deaths in the
  dump. The dump's per-player kills do not: they give some kills to the wrong team, up to 3 per
  snapshot. The probability from live and dump state differs by at most 0.007 at these snapshots.
- Mid Boss claim: the dump dates the claim at the kill, live knows it at the first Rejuvenator
  pickup, about 7 s later, and moves it if the other team picks up the last one.
- Late respawns: late in a game several heroes of one team can respawn at the same moment, 4 to
  20 s before the death duration in the dump says. Live counts them alive from the respawn.
- One-second differences: the dump keeps whole seconds, so a death, respawn or building that falls
  close to a second boundary can land one second apart.
