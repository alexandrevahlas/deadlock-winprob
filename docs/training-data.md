# Training data

Rebuild everything with:

```
uv run python -m deadlock_winprob.build_training_data --partitions 16
```

This downloads the needed columns of the newest compacted `match_player` partitions from the
deadlock-api dump (Vortex files, https://data.deadlock-api.com/v2/manifest.json), caches them in `data/raw/`,
and writes `data/train.parquet`, `data/test.parquet`, `data/private_lobby.parquet` and
`data/report.md`. A second run reuses the cache.

## Rows

One row per (match, stats snapshot). Snapshots are every 180 s up to 900 s, then every 300 s.
The dump's last snapshot sits at `duration_s`, the moment the Core dies; it is left out.
Each row has `match_id`, `start_time`, `patch`, `t_s`, the features below, `team0_hero_ids`,
`team1_hero_ids` (in player slot order) and the label `team0_won`.

## Matches

Filters, applied in this order, with drop counts in the report:

1. `game_mode` is Normal.
2. `match_outcome` is TeamWin and the winner is Team0 or Team1.
3. `not_scored` is not true.
4. `match_mode` is Ranked or PrivateLobby.
5. 12 players, 6 per team.
6. No player abandoned.
7. Started at or after the newest big patch (https://api.deadlock-api.com/v1/patches/big-days).
8. Ranked only: both teams' average rank is at least the threshold, Ascendant I (badge 101) by default.

The team rank is the average of `player_rank_initial_display_rank` over players with a rank,
on a scale with no gaps (6 steps per tier), because badges jump from x6 to (x+1)1.
`average_badge_team0/1` are always 0 in the dump and Unranked has no rank data, so train and
test use Ranked only. PrivateLobby matches skip the rank filter and go to `private_lobby.parquet`.

Train and test are split by match: test holds the newest 20% of Ranked matches by start time.

## Features

All features are computed by `features(GameState)` in `src/deadlock_winprob/features.py`.
Training fills `GameState` from the dump in `game_state_at`; the live module fills it from
the deadlock-live-events SSE stream (rules in `live_state.py`, checked in [live parity](live-parity.md)). Per-team features end in `_0` (Team0) or `_1` (Team1).
An event exactly at `t_s` counts as known at `t_s`.

| Feature | Training source | Live event / field | Live rule |
|---|---|---|---|
| `t_s` | `stats.time_stamp_s` | `game_time` on each event | The clock stands still while `game_rules_proxy.game_paused` is true |
| `net_worth_diff`, `net_worth_ratio` | `stats.net_worth` at the snapshot, summed per team | `player_controller.net_worth` | Summed per team |
| `kill_diff` | `stats.kills` at the snapshot, summed per team | `player_controller.kills` | Summed per team |
| `guardians_i`, `walkers_i` | `objectives.*` Tier1 / Tier2 rows owned by the other team, `0 < destroyed_time_s <= t` | `trooper_boss` / `boss_tier2` | Deleted or at 0 health |
| `barrack_bosses_i` | `objectives.*` BarrackBoss rows | `boss_killed`, objectives 12 to 15 | Counted by the final hits, since they are not sent as entities |
| `shrines_i` | `objectives.*` TitanShieldGenerator rows | `destroyable_building` | Deleted or at 0 health |
| `patrons_i` | `objectives.*` Titan row (Core is left out) | `boss_tier3`, `boss_killed` | First phase over at 1 health or at its `boss_killed` |
| `mid_boss_claims_i`, `since_mid_boss_claim_s_i` | `mid_boss.team_claimed`, `mid_boss.destroyed_time_s` | `boss_killed`, `rejuv_status` | Claimed by the team of the latest Rejuvenator pickup, dated at the kill |
| `heroes_alive_i` | `death_details.game_time_s` + `death_duration_s` | `hero_killed`, `player_pawn` health | Dead from `hero_killed` until back with half its health |

`objectives.team` is the team that owns the building, so a destroyed building counts for the
other team. A `destroyed_time_s` of 0 means the building is still standing. Live events use
team numbers 2 and 3; the live module maps them to Team0 and Team1.
