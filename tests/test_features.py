import copy
import math
from datetime import datetime

from match_fixtures import make_match, swap_teams

from deadlock_winprob.features import GameState, TeamState, features
from deadlock_winprob.training_data import game_state_at, match_rows, patch_for

T = 540  # a snapshot time with events exactly at it

PER_TEAM = [
    "heroes_alive",
    "guardians",
    "walkers",
    "barrack_bosses",
    "shrines",
    "patrons",
    "mid_boss_claims",
    "mid_boss_kills",
    "since_mid_boss_claim_s",
]
DIFFS = ["net_worth_diff", "kill_diff"]


def change_everything_after(players: list[dict], t: int) -> list[dict]:
    changed = copy.deepcopy(players)
    for p in changed:
        p["winning_team"] = "Team1" if p["winning_team"] == "Team0" else "Team0"
        p["duration_s"] += 600
        p["net_worth"] += 50_000
        p["kills"] += 30
        p["death_details.game_time_s"] = p["death_details.game_time_s"] + [t + 1, t + 200]
        p["death_details.death_duration_s"] = p["death_details.death_duration_s"] + [15, 40]
        p["objectives.team_objective"] = p["objectives.team_objective"] + ["Tier2Lane3", "Tier1Lane4"]
        p["objectives.team"] = p["objectives.team"] + ["Team0", "Team0"]
        p["objectives.destroyed_time_s"] = p["objectives.destroyed_time_s"] + [t + 1, t + 300]
        p["mid_boss.team_killed"] = p["mid_boss.team_killed"] + ["Team1"]
        p["mid_boss.team_claimed"] = p["mid_boss.team_claimed"] + ["Team1"]
        p["mid_boss.destroyed_time_s"] = p["mid_boss.destroyed_time_s"] + [t + 1]
        stamps = p["stats.time_stamp_s"]
        p["stats.net_worth"] = [nw if s <= t else nw * 3 for s, nw in zip(stamps, p["stats.net_worth"])]
        p["stats.kills"] = [k if s <= t else k + 9 for s, k in zip(stamps, p["stats.kills"])]
    return changed


# Nothing after t changes the features at t.


def test_features_at_t_ignore_everything_after_t():
    players = make_match()
    changed = change_everything_after(players, T)

    assert features(game_state_at(changed, T)) == features(game_state_at(players, T))


def test_rows_up_to_t_keep_their_features_when_the_future_changes():
    rows = {r["t_s"]: r for r in match_rows(make_match())}
    changed_rows = {r["t_s"]: r for r in match_rows(change_everything_after(make_match(), T))}

    for t_s in (182, 362):
        assert changed_rows[t_s]["features"] == rows[t_s]["features"]


# Net worth diff against a hand-computed sum.


def test_net_worth_diff_and_ratio_match_hand_computed_sums():
    # Snapshot at 540: Team0 players have 3000, 3010, ..., 3050 and Team1 players 2700, ..., 2750.
    team0 = 3000 + 3010 + 3020 + 3030 + 3040 + 3050  # 18150
    team1 = 2700 + 2710 + 2720 + 2730 + 2740 + 2750  # 16350

    f = features(game_state_at(make_match(), T + 2))

    assert f["net_worth_diff"] == team0 - team1 == 1800
    assert math.isclose(f["net_worth_ratio"], 18150 / 16350)
    assert f["kill_diff"] == 12 - 2


# Objectives, mid boss and heroes alive, with events exactly at t.


def test_objective_counts_include_events_exactly_at_t():
    f = features(game_state_at(make_match(), T))

    # Team0 destroyed Team1's Tier1Lane1 at 400. Team1 destroyed Team0's Tier1Lane3 exactly at 540.
    # Team1's Tier1Lane4 has destroyed_time_s 0, so it is still standing.
    assert f["guardians_0"] == 1
    assert f["guardians_1"] == 1
    assert f["walkers_0"] == 0 and f["walkers_1"] == 0
    assert f["barrack_bosses_0"] == 0 and f["barrack_bosses_1"] == 0
    assert f["shrines_0"] == 0 and f["shrines_1"] == 0
    assert f["patrons_0"] == 0 and f["patrons_1"] == 0


def test_late_objectives_are_counted_by_tier_and_destroying_team():
    f = features(game_state_at(make_match(), 1250))

    assert f["guardians_0"] == 1
    assert f["walkers_0"] == 1
    assert f["barrack_bosses_0"] == 1
    assert f["shrines_0"] == 1
    assert f["patrons_0"] == 1
    assert f["guardians_1"] == 1
    assert f["walkers_1"] == 0 and f["barrack_bosses_1"] == 0
    assert f["shrines_1"] == 0 and f["patrons_1"] == 0


def with_objectives(objectives: list[tuple[str, str, int]]) -> list[dict]:
    players = make_match()
    for p in players:
        p["objectives.team_objective"] = [o[0] for o in objectives]
        p["objectives.team"] = [o[1] for o in objectives]
        p["objectives.destroyed_time_s"] = [o[2] for o in objectives]
    return players


def test_a_destroyed_building_credits_the_team_that_does_not_own_it():
    # objectives.team is the owner: a Team1 walker that falls counts for Team0.
    players = with_objectives([("Tier2Lane3", "Team1", 300)])

    f = features(game_state_at(players, T))

    assert f["walkers_0"] == 1
    assert f["walkers_1"] == 0


def test_destroyed_time_zero_means_the_building_is_still_standing():
    players = with_objectives([("Tier1Lane1", "Team1", 0), ("BarrackBossLane3", "Team0", 0)])

    f = features(game_state_at(players, T))

    assert f["guardians_0"] == 0 and f["guardians_1"] == 0
    assert f["barrack_bosses_0"] == 0 and f["barrack_bosses_1"] == 0


def test_core_is_not_counted_as_any_objective():
    players = with_objectives([("Core", "Team1", 500)])

    f = features(game_state_at(players, T))

    for name in ("guardians", "walkers", "barrack_bosses", "shrines", "patrons"):
        assert f[f"{name}_0"] == 0 and f[f"{name}_1"] == 0


def test_mid_boss_claims_include_a_claim_exactly_at_t():
    f = features(game_state_at(make_match(), T))

    assert f["mid_boss_claims_0"] == 1
    assert f["mid_boss_claims_1"] == 1
    assert f["since_mid_boss_claim_s_0"] == 40
    assert f["since_mid_boss_claim_s_1"] == 0


def test_seconds_since_mid_boss_claim_is_none_before_any_claim():
    f = features(game_state_at(make_match(), 360))

    assert f["mid_boss_claims_0"] == 0 and f["mid_boss_claims_1"] == 0
    assert f["since_mid_boss_claim_s_0"] is None
    assert f["since_mid_boss_claim_s_1"] is None


def test_heroes_alive_counts_death_and_respawn_exactly_at_t():
    f = features(game_state_at(make_match(), T))

    # Slot 2 died at 530 for 20 s: dead. Slot 3 died at 500 for 40 s: respawns at 540, alive.
    # Slot 8 died exactly at 540: dead.
    assert f["heroes_alive_0"] == 5
    assert f["heroes_alive_1"] == 5


# Swapping teams flips every diff feature and the label.


def assert_swapped(f: dict, g: dict) -> None:
    assert g["t_s"] == f["t_s"]
    for name in DIFFS:
        assert g[name] == -f[name]
    assert math.isclose(g["net_worth_ratio"], 1 / f["net_worth_ratio"])
    for name in PER_TEAM:
        assert g[f"{name}_0"] == f[f"{name}_1"]
        assert g[f"{name}_1"] == f[f"{name}_0"]
    assert (
        set(g)
        == set(f)
        == {
            "t_s",
            "net_worth_ratio",
            *DIFFS,
            *(f"{n}_{i}" for n in [*PER_TEAM, "respawn_wait_s", *(f"hero{k}" for k in range(1, 7))] for i in (0, 1)),
        }
    )


def test_feature_function_is_symmetric_under_team_swap():
    a = TeamState(18150, 12, 5, 1, 0, 0, 0, 0, 1, 500)
    b = TeamState(16350, 2, 4, 2, 1, 0, 0, 0, 2, 540)

    assert_swapped(features(GameState(T, a, b)), features(GameState(T, b, a)))


def test_swapping_teams_in_a_match_flips_features_and_label():
    rows = match_rows(make_match())
    swapped_rows = match_rows(swap_teams(make_match()))

    assert [r["t_s"] for r in rows] == [r["t_s"] for r in swapped_rows]
    for r, s in zip(rows, swapped_rows):
        assert_swapped(r["features"], s["features"])
        assert r["team0_won"] == 1
        assert s["team0_won"] == 0


# Rows: one per snapshot, none at the final end-of-match snapshot.


def test_one_row_per_snapshot_before_the_end_of_the_match():
    rows = match_rows(make_match(match_id=42))

    assert [r["t_s"] for r in rows] == [182, 362, 542, 722, 902, 1202]
    assert all(r["match_id"] == 42 for r in rows)


def test_rows_carry_start_time_and_hero_ids_by_team():
    row = match_rows(make_match())[0]

    assert row["start_time"] == datetime(2026, 12, 12, 20, 0)
    assert row["team0_hero_ids"] == [11, 12, 13, 14, 15, 16]
    assert row["team1_hero_ids"] == [17, 18, 19, 20, 21, 22]


# Patch: the newest big patch day at or before the match start.


def test_patch_is_the_newest_big_patch_day_at_or_before_the_start():
    big_days = [datetime(2026, 9, 29, 20, 25), datetime(2026, 5, 22, 21, 51), datetime(2026, 4, 30, 23, 45)]

    assert patch_for(datetime(2026, 12, 12), big_days) == "2026-09-29"
    assert patch_for(datetime(2026, 9, 29, 20, 25), big_days) == "2026-09-29"
    assert patch_for(datetime(2026, 9, 29, 20, 24), big_days) == "2026-05-22"
    assert patch_for(datetime(2026, 1, 1), big_days) is None
