import json

import pytest

from deadlock_winprob.features import GameState
from deadlock_winprob.live_events import RawEvent
from deadlock_winprob.live_state import End, Gap, timeline
from live_fixtures import (
    BASE_GUARDIAN_OBJECTIVES,
    BASE_POSITION,
    MID_BOSS_TEAM,
    START_TICK,
    TICKS_PER_S,
    at,
    boss_killed,
    building,
    buildings,
    controller,
    entity,
    end,
    event,
    hero_killed,
    mid_boss,
    pawn,
    rejuv,
    rules,
    snapshot,
    stream,
    tick_end,
    tick_of,
    ticks,
)


def entity_with_max_health(
    kind: str, game_time: float, index: int, team: int, lane: int, health: int, max_health: int
) -> RawEvent:
    return entity(kind, "update", game_time, index, team=team, lane=lane, health=health, max_health=max_health)


def states(events: list[RawEvent]) -> dict[int, GameState]:
    out = {}
    for item in timeline(events):
        if isinstance(item, GameState):
            assert item.t_s not in out, f"second {item.t_s} written twice"
            out[item.t_s] = item
    return out


def guardian_of(team: int) -> tuple[str, int, int]:
    return next(b for b in buildings(team) if b[0] == "trooper_boss")


# A fixture event sequence gives the expected GameState at chosen times.


def test_one_state_per_second_from_the_first_tick():
    result = states(stream(until=60.0))

    assert sorted(result) == list(range(0, 61))
    assert result[0].team0.net_worth == 6000 and result[0].team1.net_worth == 6000
    assert result[0].team0.heroes_alive == 6 and result[0].team1.heroes_alive == 6


def test_net_worth_and_kills_are_summed_per_team():
    changes = {5.0: [controller(5.0, 1, 2, kills=2, net_worth=3000), controller(5.0, 7, 3, kills=0, net_worth=1500)]}
    result = states(stream(changes))

    assert (result[4].team0.net_worth, result[4].team0.kills) == (6000, 0)
    assert (result[5].team0.net_worth, result[5].team0.kills) == (8000, 2)
    assert (result[5].team1.net_worth, result[5].team1.kills) == (6500, 0)


def test_a_building_destroyed_exactly_at_t_counts_at_t_for_the_other_team():
    kind, index, lane = guardian_of(3)
    changes = {
        20.0: [building(kind, 20.0, index, 3, lane, 0)],
        20.25: [building(kind, 20.25, index, 3, lane, 0, delta="delete")],
    }
    result = states(stream(changes))

    assert result[19].team0.guardians == 0
    assert result[20].team0.guardians == 1
    assert result[30].team0.guardians == 1
    assert result[30].team1.guardians == 0


def test_an_event_counts_in_the_second_it_falls_in_like_the_dump_seconds():
    # The dump truncates event times to whole seconds: a Guardian at 0 health at 382.7 s is destroyed at 382.
    kind, index, lane = guardian_of(3)
    result = states(stream({38.75: [building(kind, 38.75, index, 3, lane, 0)]}))

    assert result[37].team0.guardians == 0
    assert result[38].team0.guardians == 1


def test_a_building_deleted_without_health_zero_counts_as_destroyed():
    kind, index, lane = guardian_of(2)
    result = states(stream({12.5: [building(kind, 12.5, index, 2, lane, 900, delta="delete")]}))

    assert result[11].team1.guardians == 0
    assert result[12].team1.guardians == 1


def test_the_patron_counts_when_its_first_phase_ends_at_health_1():
    kind, index, lane = next(b for b in buildings(3) if b[0] == "boss_tier3")
    changes = {
        40.0: [building(kind, 40.0, index, 3, lane, 1)],
        45.0: [entity_with_max_health(kind, 45.0, index, 3, lane, health=1, max_health=14750)],
    }
    result = states(stream(changes))

    assert result[39].team0.patrons == 0
    assert result[40].team0.patrons == 1
    assert result[50].team0.patrons == 1


def test_the_patron_counts_at_its_boss_killed_when_its_health_never_shows_1():
    """151529740: the health stopped at 5 when the first phase ended, then the Core fell at 0."""
    kind, index, lane = next(b for b in buildings(3) if b[0] == "boss_tier3")
    changes = {
        40.0: [building(kind, 40.0, index, 3, lane, 5), boss_killed(40.0, 3, 9, killer=101)],
        45.0: [entity_with_max_health(kind, 45.0, index, 3, lane, health=13800, max_health=13800)],
        50.25: [building(kind, 50.25, index, 3, lane, 0)],
    }
    items = list(timeline(stream(changes, until=90.0)))
    result = {s.t_s: s for s in items if isinstance(s, GameState)}

    assert [result[t].team0.patrons for t in (39, 40, 49)] == [0, 1, 1]
    assert result[49].team1.patrons == 0
    assert items[-1] == End(winner=0)


@pytest.mark.parametrize("last_health", [66, 5, 1])
def test_a_patron_at_health_0_right_after_its_first_phase_does_not_end_the_match(last_health: int):
    kind, index, lane = next(b for b in buildings(3) if b[0] == "boss_tier3")
    changes = {
        40.0: [building(kind, 40.0, index, 3, lane, last_health), boss_killed(40.0, 3, 9, killer=101)],
        40.25: [building(kind, 40.25, index, 3, lane, 0)],
        40.5: [building(kind, 40.5, index, 3, lane, 0)],
        45.0: [building(kind, 45.0, index, 3, lane, 13800)],
        50.25: [building(kind, 50.25, index, 3, lane, 0)],  # the Core
    }
    items = list(timeline(stream(changes, until=90.0)))

    assert max(s.t_s for s in items if isinstance(s, GameState)) == 49
    assert items[-1] == End(winner=0)


def test_each_building_type_maps_to_its_feature():
    destroyed = [building(kind, 15.0, index, 2, lane, 0) for kind, index, lane in buildings(2)]  # Patron at 0 too
    for objective in BASE_GUARDIAN_OBJECTIVES:
        destroyed += [boss_killed(15.0, 2, objective, killer=107), boss_killed(15.0, 2, objective, killer=108)]
    result = states(stream({15.0: destroyed}))

    team1 = result[15].team1
    assert (team1.guardians, team1.walkers, team1.barrack_bosses, team1.shrines, team1.patrons) == (3, 3, 3, 2, 1)
    assert result[15].team0.guardians == 0


def test_a_hero_is_dead_from_the_kill_until_the_respawn():
    changes = {
        30.5: [pawn(30.5, 101, 2, health=0), hero_killed(30.5, victim=101, attacker=107, victim_team=2)],
        40.25: [pawn(40.25, 101, 2, health=800)],  # heroes respawn at full health
    }
    result = states(stream(changes))

    assert [result[t].team0.heroes_alive for t in (29, 30, 39, 40)] == [6, 5, 5, 6]
    assert result[35].team1.heroes_alive == 6


def test_a_dead_hero_stays_dead_until_it_respawns_with_at_least_half_its_health():
    # Seen in recorded matches: a dead hero's pawn can keep 1 health for the whole death, with only
    # hero_killed saying it died, and can show some health at the base before the respawn.
    changes = {
        30.5: [pawn(30.5, 101, 2, health=1), hero_killed(30.5, victim=101, attacker=107, victim_team=2)],
        35.0: [pawn(35.0, 101, 2, health=233, position=BASE_POSITION[2])],
        40.25: [pawn(40.25, 101, 2, health=620)],
    }
    result = states(stream(changes))

    assert [result[t].team0.heroes_alive for t in (29, 30, 39, 40)] == [6, 5, 5, 6]


def test_a_hero_already_dead_when_the_stream_is_joined_stays_dead_until_it_respawns():
    # Joining mid-game, the hero_killed of an earlier death is never received; the opening
    # snapshot shows such a hero at health 0.
    events = stream({12.25: [pawn(12.25, 101, 2, health=800)]})
    events = [pawn(0.0, 101, 2, health=0, delta="create") if is_create_of(e, 101) else e for e in events]
    result = states(events)

    assert [result[t].team0.heroes_alive for t in (0, 11, 12)] == [5, 5, 6]


def is_create_of(event: RawEvent, index: int) -> bool:
    return event.name == "player_pawn_entity_create" and json.loads(event.data)["entity_index"] == index


def test_health_0_without_hero_killed_is_not_a_death():
    # Seen in a recorded match: a pawn at health 0 for 3 s with no hero_killed, and no death in the dump.
    changes = {
        30.5: [pawn(30.5, 101, 2, health=0)],
        33.5: [pawn(33.5, 101, 2, health=600)],
    }
    result = states(stream(changes))

    assert [result[t].team0.heroes_alive for t in (30, 32, 34)] == [6, 6, 6]


def test_a_base_guardian_counts_when_the_second_guardian_of_its_lane_dies():
    # Each lane has two Base Guardians; the dump's BarrackBoss objective time is the second kill.
    changes = {
        20.5: [boss_killed(20.5, 3, 14, killer=101)],
        27.75: [boss_killed(27.75, 3, 14, killer=102)],
    }
    result = states(stream(changes))

    assert result[26].team0.barrack_bosses == 0
    assert result[27].team0.barrack_bosses == 1
    assert result[40].team0.barrack_bosses == 1
    assert result[40].team1.barrack_bosses == 0


def test_the_mid_boss_kill_goes_to_the_team_of_the_hero_with_the_final_hit():
    result = states(stream({100.5: [boss_killed(100.5, MID_BOSS_TEAM, None, killer=108)]}, until=130.0))

    assert result[99].team1.mid_boss_kills == 0
    assert result[100].team1.mid_boss_kills == 1
    assert result[130].team1.mid_boss_kills == 1
    assert result[130].team0.mid_boss_kills == 0


def test_a_steal_gives_the_claim_to_the_team_that_picks_up_the_rejuvenators():
    changes = {
        100.5: [boss_killed(100.5, MID_BOSS_TEAM, None, killer=108), mid_boss(100.5, 0)],
        107.0: [rejuv(107.0, 101, 2, killing_team=3)],
        107.25: [rejuv(107.25, 102, 2, killing_team=3)],
        107.5: [rejuv(107.5, 103, 2, killing_team=3)],
        120.0: [rejuv(120.0, 101, 2, killing_team=None, status=5)],
    }
    result = states(stream(changes, until=130.0))

    # The killing team holds the claim from the kill, like the dump; the first pickup by the
    # other team moves it, dated at the Mid Boss death.
    assert (result[106].team0.mid_boss_claims, result[106].team0.last_mid_boss_claim_s) == (0, None)
    assert (result[107].team0.mid_boss_claims, result[107].team0.last_mid_boss_claim_s) == (1, 100)
    assert (result[130].team0.mid_boss_claims, result[130].team0.mid_boss_kills) == (1, 0)
    assert (result[130].team1.mid_boss_claims, result[130].team1.mid_boss_kills) == (0, 1)


def test_the_claim_goes_to_the_killing_team_at_the_kill_like_the_dump():
    result = states(stream({100.5: [boss_killed(100.5, MID_BOSS_TEAM, None, killer=101)]}, until=130.0))

    assert (result[99].team0.mid_boss_claims, result[99].team0.last_mid_boss_claim_s) == (0, None)
    assert (result[100].team0.mid_boss_claims, result[100].team0.last_mid_boss_claim_s) == (1, 100)
    assert result[130].team1.mid_boss_claims == 0


def test_a_split_pickup_gives_the_claim_to_the_team_of_the_last_rejuvenator_like_the_dump():
    # Three recorded matches checked against the official metadata: in 157245594 at 1629 the
    # pickups went Team1, Team1, Team0 and in 157278939 at 1576 Team0, Team0, Team1; both times the
    # dump gives the claim to the team of the last pickup, not to the team with two.
    changes = {
        100.5: [boss_killed(100.5, MID_BOSS_TEAM, None, killer=101)],
        107.0: [rejuv(107.0, 101, 2, killing_team=2)],
        107.25: [rejuv(107.25, 102, 2, killing_team=2)],
        108.0: [rejuv(108.0, 108, 3, killing_team=2)],
    }
    result = states(stream(changes, until=130.0))

    assert (result[107].team0.mid_boss_claims, result[107].team0.last_mid_boss_claim_s) == (1, 100)
    assert (result[108].team0.mid_boss_claims, result[108].team0.last_mid_boss_claim_s) == (0, None)
    assert (result[108].team1.mid_boss_claims, result[108].team1.last_mid_boss_claim_s) == (1, 100)
    assert (result[130].team0.mid_boss_kills, result[130].team1.mid_boss_claims) == (1, 1)


def test_a_claim_that_moves_away_restores_the_earlier_claim_time():
    changes = {
        50.5: [boss_killed(50.5, MID_BOSS_TEAM, None, killer=101)],
        57.0: [rejuv(57.0, 101, 2, killing_team=2)],
        100.5: [boss_killed(100.5, MID_BOSS_TEAM, None, killer=101)],
        107.0: [rejuv(107.0, 101, 2, killing_team=2)],
        108.0: [rejuv(108.0, 108, 3, killing_team=2)],
    }
    result = states(stream(changes, until=130.0))

    assert (result[107].team0.mid_boss_claims, result[107].team0.last_mid_boss_claim_s) == (2, 100)
    assert (result[108].team0.mid_boss_claims, result[108].team0.last_mid_boss_claim_s) == (1, 50)


# Pauses do not advance game time.


def test_a_pause_does_not_advance_game_time():
    paused_at = tick_of(50.0)
    resumed_at = paused_at + 64 * 120  # two minutes of ticks while the game time stands still
    events = snapshot(0.0) + ticks(0.25, 49.75)
    events += [rules(50.0, paused=True, tick=paused_at), tick_end(50.0, tick=paused_at)]
    events += [tick_end(50.0, tick=paused_at + i) for i in range(1, resumed_at - paused_at)]
    events += [rules(50.0, paused=False, tick=resumed_at), tick_end(50.0, tick=resumed_at)]
    events += [tick_end(50.0 + i * 0.25, tick=resumed_at + 16 * i) for i in range(1, 41)]
    events.append(end())
    items = list(timeline(events))

    assert [s.t_s for s in items if isinstance(s, GameState)] == list(range(0, 61))
    assert not any(isinstance(item, Gap) for item in items)


def test_a_pause_does_not_advance_game_time_when_the_server_clock_runs_on_and_jumps_back():
    # Seen in 157278939: during a pause the server's game_time kept running, and on resume it
    # jumped back to the second the pause began. A death after the resume must land on its real second.
    paused_at = tick_of(50.0)
    resumed_at = paused_at + 64 * 30
    events = snapshot(0.0) + ticks(0.25, 49.75)
    events += [rules(50.0, paused=True, tick=paused_at), tick_end(50.0, tick=paused_at)]
    events += [tick_end(50.0 + i / 64, tick=paused_at + i) for i in range(1, resumed_at - paused_at)]
    events += [rules(80.0, paused=False, tick=resumed_at), tick_end(80.0, tick=resumed_at)]
    death = [pawn(55.5, 101, 2, health=0), hero_killed(55.5, victim=101, attacker=107, victim_team=2)]
    for i in range(1, 41):
        t = 50.0 + i * 0.25
        events += [*(death if t == 55.5 else []), tick_end(t, tick=resumed_at + 16 * i)]
    events.append(end())
    items = list(timeline(events))
    result = {s.t_s: s for s in items if isinstance(s, GameState)}

    assert [s.t_s for s in items if isinstance(s, GameState)] == list(range(0, 61))
    assert [result[t].team0.heroes_alive for t in (50, 54, 55, 60)] == [6, 6, 5, 5]


PAUSE_AT, PAUSE_S = 50, 300  # game second and length of the pause in paused_match


def paused_match(
    start: float, stop: float, earlier_s: int = 0, joined: bool = False, per_s: int = TICKS_PER_S, **changed_rules
) -> list[RawEvent]:
    """Ticks of a match paused for PAUSE_S at PAUSE_AT, from `start` to `stop` in seconds since 0:00
    with that pause counted, and earlier_s of pauses before. joined: it opens with a full snapshot."""
    events = []
    for i in range(round(start * 4), round(stop * 4) + 1):
        now = i / 4
        paused = PAUSE_AT <= now < PAUSE_AT + PAUSE_S
        resumed = now >= PAUSE_AT + PAUSE_S
        game_time = now - PAUSE_S if resumed else now  # the server's clock runs on, then jumps back
        tick = START_TICK + round((now + earlier_s) * per_s)
        state = {
            "game_start_time": START_TICK / per_s,
            "game_paused": paused,
            "pause_start_tick": START_TICK + (PAUSE_AT + earlier_s) * per_s if paused else 0,
            "total_paused_ticks": (earlier_s + (PAUSE_S if resumed else 0)) * per_s,
        } | changed_rules
        opening = snapshot(game_time)[:-1] if joined and now == start else []
        for e in [*opening, rules(game_time), tick_end(game_time)]:
            data = json.loads(e.data)
            if "game_time" in data:
                data["tick"] = tick
            if data.get("entity_type") == "game_rules_proxy":
                data |= state
            events.append(RawEvent(e.name, json.dumps(data), 0.0))
    return events


def seconds_and_gaps(events: list[RawEvent]) -> tuple[list[int], list[Gap]]:
    items = list(timeline([*events, end()]))
    return [i.t_s for i in items if isinstance(i, GameState)], [i for i in items if isinstance(i, Gap)]


@pytest.mark.parametrize("per_s", [64, 32])
@pytest.mark.parametrize("earlier_s", [0, 40])
def test_a_match_joined_during_a_pause_starts_at_the_second_the_pause_began(earlier_s, per_s):
    seconds, gaps = seconds_and_gaps(paused_match(200, 360, earlier_s, joined=True, per_s=per_s))

    assert seconds == list(range(50, 61))
    assert gaps == []


@pytest.mark.parametrize("earlier_s", [0, 40])
def test_a_reconnect_during_a_pause_goes_on_from_the_second_the_pause_began(earlier_s):
    seconds, gaps = seconds_and_gaps(
        paused_match(0, 60, earlier_s, joined=True) + paused_match(200, 360, earlier_s, joined=True)
    )

    assert seconds == list(range(0, 61))
    assert gaps == [Gap(from_s=50, to_s=50)]


def test_a_feed_cut_before_a_pause_and_back_during_it_misses_only_the_seconds_played():
    seconds, gaps = seconds_and_gaps(paused_match(0, 40, joined=True) + paused_match(200, 360, joined=True))

    assert seconds == [*range(0, 41), *range(50, 61)]
    assert gaps == [Gap(from_s=40, to_s=50)]


@pytest.mark.parametrize("earlier_s", [0, 40])
def test_a_pause_that_ends_while_disconnected_leaves_a_gap_of_the_seconds_played(earlier_s):
    seconds, gaps = seconds_and_gaps(
        paused_match(0, 60, earlier_s, joined=True) + paused_match(355, 360, earlier_s, joined=True)
    )

    assert seconds == [*range(0, 51), *range(55, 61)]
    assert gaps == [Gap(from_s=50, to_s=55)]


@pytest.mark.parametrize(
    "unusable", [{"pause_start_tick": None}, {"total_paused_ticks": None}, {"pause_start_tick": 0}]
)
def test_without_the_fields_of_a_pause_the_servers_clock_is_used(unusable):
    seconds, _ = seconds_and_gaps(paused_match(200, 360, joined=True, **unusable))

    assert seconds == [200]


def test_the_clock_starts_after_the_game_rules_arrive():
    # The server's first tick carries a game_time computed before it knows the pauses and the start.
    events = [event("message", status="connected")]
    first_tick = tick_of(244.0) - 1
    events += [
        controller(346.7, index, 2, kills=0, net_worth=1000, delta="create", tick=first_tick) for index in range(1, 7)
    ]
    events += [tick_end(346.7, tick=first_tick)]
    events += at(244.0, rules(244.0, delta="create"))
    events += ticks(244.25, 250.0) + [end()]

    assert sorted(states(events)) == list(range(244, 251))


# Duplicates, reordering, unknown events and a gap do not crash and give the documented behaviour.


def test_a_late_join_counts_buildings_missing_from_the_first_snapshot():
    _, index, _ = guardian_of(3)
    result = states(stream(missing=(index,)))

    assert result[0].team0.guardians == 1
    assert result[0].team1.guardians == 0


def test_duplicated_events_change_nothing():
    kind, index, lane = guardian_of(3)
    death = [pawn(30.5, 101, 2, health=0), hero_killed(30.5, victim=101, attacker=107, victim_team=2)]
    events = stream({20.0: [building(kind, 20.0, index, 3, lane, 0)], 30.5: death})
    doubled = [e for e in events for _ in range(2)]

    assert states(doubled) == states(events)


def test_an_update_older_than_the_last_one_for_its_entity_is_ignored():
    kind, index, lane = guardian_of(3)
    stale = building(kind, 19.0, index, 3, lane, 5000)  # arrives after the health 0 update
    result = states(stream({20.0: [building(kind, 20.0, index, 3, lane, 0)], 21.0: [stale]}))

    assert result[25].team0.guardians == 1


def test_events_reordered_within_a_tick_give_the_same_states():
    changes = [
        controller(5.0, 1, 2, kills=1, net_worth=2000),
        pawn(5.0, 101, 2, health=0),
        hero_killed(5.0, victim=101, attacker=107, victim_team=2),
        controller(5.0, 7, 3, kills=0, net_worth=1200),
    ]

    assert states(stream({5.0: changes})) == states(stream({5.0: changes[::-1]}))


def test_unknown_events_are_ignored():
    noise = [
        RawEvent("something_new", json.dumps({"tick": tick_of(5.0), "game_time": 5.0}), 0.0),
        RawEvent("trooper_entity_update", "{not json", 0.0),
        RawEvent("error", "upstream fetch failed", 0.0),
    ]

    assert states(stream({5.0: noise})) == states(stream())


def test_a_gap_is_reported_and_its_seconds_are_not_filled_in():
    events = snapshot(0.0) + ticks(0.25, 20.0)
    events += ticks(31.0, 40.0)  # 11 s of ticks never arrived
    events.append(end())
    items = list(timeline(events))
    seconds = [s.t_s for s in items if isinstance(s, GameState)]

    assert Gap(from_s=20, to_s=31) in items
    assert seconds == list(range(0, 21)) + list(range(31, 41))


def test_a_tick_end_arriving_late_does_not_report_a_gap():
    events = snapshot(0.0) + ticks(0.25, 10.0) + [tick_end(5.0)] + ticks(10.25, 20.0) + [end()]

    assert not any(isinstance(item, Gap) for item in timeline(events))


def test_a_hero_killed_arriving_after_the_respawn_is_ignored():
    # Possible across a reconnect: the kill message of a death that is already over.
    changes = {
        10.0: [pawn(10.0, 101, 2, health=0)],
        15.0: [pawn(15.0, 101, 2, health=800)],
        16.0: [hero_killed(10.0, victim=101, attacker=107, victim_team=2)],  # tick of 10 s
    }
    result = states(stream(changes, until=30.0))

    assert [result[t].team0.heroes_alive for t in (10, 15, 16, 30)] == [6, 6, 6, 6]


def test_events_with_unexpected_types_are_skipped():
    bad = [
        event("player_pawn_entity_update", tick=None, entity_index=101, entity_type="player_pawn", delta="update"),
        event(
            "player_pawn_entity_update",
            tick=tick_of(5.0),
            entity_index=101,
            entity_type="player_pawn",
            delta="update",
            health="x",
        ),
        event("hero_killed", tick=tick_of(5.0), entindex_victim=[101]),
        event("tick_end", tick=tick_of(5.0), game_time="5.0"),
    ]

    assert sorted(states(stream({5.0: bad}))) == list(range(0, 61))


def test_a_reconnect_rebuilds_the_state_from_the_new_snapshot():
    # The server resends a full snapshot on a new connection: what it leaves out is gone, and a
    # hero at health 0 in it died during the disconnect.
    _, guardian, _ = guardian_of(3)
    events = snapshot(0.0) + ticks(0.25, 20.0)
    rejoin = snapshot(30.0, missing=(guardian,))
    rejoin = [pawn(30.0, 101, 2, health=0, delta="create") if is_create_of(e, 101) else e for e in rejoin]
    events += rejoin + ticks(30.25, 40.0) + [end()]
    items = list(timeline(events))
    result = states(events)

    assert Gap(from_s=20, to_s=30) in items
    assert sorted(result) == list(range(0, 21)) + list(range(30, 41))
    assert (result[20].team0.guardians, result[20].team0.heroes_alive) == (0, 6)
    assert (result[35].team0.guardians, result[35].team0.heroes_alive) == (1, 5)


def test_the_match_ends_when_a_core_falls_and_the_other_team_wins():
    patron = next(b for b in buildings(3) if b[0] == "boss_tier3")
    changes = {
        40.0: [building("boss_tier3", 40.0, patron[1], 3, None, 1)],  # first phase
        45.0: [building("boss_tier3", 45.0, patron[1], 3, None, 4000)],
        50.25: [building("boss_tier3", 50.25, patron[1], 3, None, 0)],  # the Core
    }
    items = list(timeline(stream(changes, until=90.0)))

    assert max(s.t_s for s in items if isinstance(s, GameState)) == 49
    assert items[-1] == End(winner=0)


def test_a_finished_stream_ends_without_an_error():
    assert list(timeline(stream(until=10.0)))[-1] == End()


def test_a_stream_that_stops_before_end_says_why():
    cut = stream(until=10.0)[:-1]
    failed = cut + [RawEvent("error", "relay unreachable", 0.0)]

    assert list(timeline(cut))[-1] == End(error="the stream stopped before end")
    assert list(timeline(failed))[-1] == End(error="relay unreachable")


def test_nothing_after_end_is_used():
    events = stream(until=10.0) + ticks(10.25, 20.0)

    assert max(states(events)) == 10


# A tick that comes too early: as in a match of 23 December, the first tick of the next piece, 3 s ahead


def test_a_tick_that_comes_before_the_seconds_in_between_makes_no_gap():
    events = stream(until=30.0)
    ten = next(i for i, e in enumerate(events) if e == tick_end(10.0))
    early = [*events[: ten + 1], tick_end(13.0), *events[ten + 1 :]]

    assert list(timeline(early)) == list(timeline(events))


@pytest.mark.parametrize("first", [[], [pawn(20.0, 101, 2, health=0)]])
def test_seconds_that_are_really_missing_still_make_a_gap(first):
    """Whether the tick after them brings an event or not."""
    events = stream(until=10.0)[:-1] + first + ticks(20.0, 30.0) + [end()]

    assert [i for i in timeline(events) if isinstance(i, Gap)] == [Gap(from_s=10, to_s=20)]


# A match against bots of 23 December ran at 32 ticks a second


def at_32(events: list[RawEvent]) -> list[RawEvent]:
    return [
        RawEvent(e.name, json.dumps(data | {"tick": data["tick"] // 2}), e.received)
        if "tick" in (data := json.loads(e.data))
        else e
        for e in events[:-1]
    ] + events[-1:]


@pytest.mark.parametrize("early_s", [2.0, 10.0])
def test_a_match_at_32_ticks_a_second_gives_the_same_seconds(early_s):
    """Also with the tick that comes 3 seconds early, and with it as one of the first."""
    events = stream(until=30.0)
    place = next(i for i, e in enumerate(events) if e == tick_end(early_s))
    early = [*events[: place + 1], tick_end(early_s + 3), *events[place + 1 :]]

    assert list(timeline(at_32(early))) == list(timeline(events))


def test_two_seconds_missing_at_32_ticks_a_second_are_a_gap():
    events = stream(until=10.0)[:-1] + ticks(12.0, 20.0) + [end()]

    assert [i for i in timeline(at_32(events)) if isinstance(i, Gap)] == [Gap(from_s=10, to_s=12)]
