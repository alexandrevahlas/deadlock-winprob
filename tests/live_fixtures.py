"""Small hand-written live event streams in the shape the deadlock-live-events server sends.

Payload fields and event names follow ranked matches recorded on 2026-12-19, with the server patch
that forwards boss_killed and rejuv_status. Stream team 2 is Team0 and team 3 is Team1. The server
sends 64 ticks per second of game time.
"""

import json

from deadlock_winprob.live_events import RawEvent

TICKS_PER_S = 64
START_TICK = 10_000
TEAMS = (2, 3)
# (entity type, lanes) of every building entity a team starts with. Base Guardians are not sent as
# entities; they are only seen in boss_killed.
ROSTER = (
    ("trooper_boss", (1, 4, 6)),
    ("boss_tier2", (1, 4, 6)),
    ("destroyable_building", (None, None)),
    ("boss_tier3", (0,)),
)
MID_BOSS_TEAM = 4
BASE_GUARDIAN_OBJECTIVES = (12, 14, 15)  # ECitadelTeamObjective BarrackBoss of lanes 1, 3 and 4
REJUV_PICKUP = 4


def event(name: str, **data) -> RawEvent:
    return RawEvent(name=name, data=json.dumps(data, separators=(",", ":")), received=0.0)


def tick_of(game_time: float) -> int:
    return START_TICK + round(game_time * TICKS_PER_S)


def tick_end(game_time: float, tick: int | None = None) -> RawEvent:
    return event(
        "tick_end", tick=tick_of(game_time) if tick is None else tick, game_time=game_time, event_type="tick_end"
    )


def at(game_time: float, *events: RawEvent) -> list[RawEvent]:
    """Events of one tick, closed by its tick_end."""
    return [*events, tick_end(game_time)]


def end() -> RawEvent:
    return RawEvent(name="end", data="end", received=0.0)


def entity(entity_type: str, delta: str, game_time: float, index: int, tick: int | None = None, **fields) -> RawEvent:
    return event(
        f"{entity_type}_entity_{delta}",
        tick=tick_of(game_time) if tick is None else tick,
        game_time=game_time,
        event_type="entity_update",
        delta=delta,
        entity_index=index,
        entity_type=entity_type,
        **fields,
    )


def rules(game_time: float, paused: bool = False, delta: str = "update", tick: int | None = None) -> RawEvent:
    return entity(
        "game_rules_proxy",
        delta,
        game_time,
        60,
        tick=tick,
        game_start_time=82.0,
        game_paused=paused,
        total_paused_ticks=0,
    )


def controller(
    game_time: float, index: int, team: int, kills: int, net_worth: int, delta: str = "update", tick: int | None = None
) -> RawEvent:
    return entity(
        "player_controller",
        delta,
        game_time,
        index,
        tick=tick,
        team=team,
        hero_id=index,
        kills=kills,
        net_worth=net_worth,
    )


BASE_POSITION = {2: [-6000.0, -9000.0, 600.0], 3: [6000.0, 9000.0, 600.0]}
MID_BOSS_PIT = [0.0, 0.0, -822.9]


def pawn(
    game_time: float, index: int, team: int, health: int, delta: str = "update", position: list[float] | None = None
) -> RawEvent:
    return entity(
        "player_pawn",
        delta,
        game_time,
        index,
        team=team,
        hero_id=index - 100,
        health=health,
        max_health=800,
        position=position or BASE_POSITION[team],
    )


def mid_boss(game_time: float, health: int, delta: str = "update") -> RawEvent:
    return entity("mid_boss", delta, game_time, 3000, team=4, health=health, max_health=12750, position=MID_BOSS_PIT)


def building(
    entity_type: str, game_time: float, index: int, team: int, lane: int | None, health: int, delta: str = "update"
) -> RawEvent:
    return entity(entity_type, delta, game_time, index, team=team, lane=lane, health=health, max_health=5000)


def boss_killed(game_time: float, objective_team: int, objective_id: int | None, killer: int | None) -> RawEvent:
    """A boss died. killer is the entity index of the final hit (a pawn index for a hero)."""
    return event(
        "boss_killed",
        tick=tick_of(game_time),
        game_time=game_time,
        event_type="boss_killed",
        objective_team=objective_team,
        objective_id=objective_id,
        killed=3000 if objective_team == MID_BOSS_TEAM else 4000 + (objective_id or 0),
        killed_class=8 if objective_team == MID_BOSS_TEAM else 30,
        killer=killer,
        killfeed_gold=3675,
    )


def hero_killed(game_time: float, victim: int, attacker: int, victim_team: int) -> RawEvent:
    """A hero died. victim and attacker are pawn entity indices."""
    return event(
        "hero_killed",
        tick=tick_of(game_time),
        game_time=game_time,
        event_type="hero_killed",
        entindex_victim=victim,
        entindex_attacker=attacker,
        entindex_scorer=attacker,
        victim_team_number=victim_team,
    )


def rejuv(
    game_time: float, player: int, user_team: int, killing_team: int | None, status: int = REJUV_PICKUP
) -> RawEvent:
    """A Rejuvenator event about one player pawn; status 4 is a pickup."""
    return event(
        "rejuv_status",
        tick=tick_of(game_time),
        game_time=game_time,
        event_type="rejuv_status",
        killing_team=killing_team,
        player=player,
        user_team=user_team,
        status=status,
    )


def controllers(team: int) -> range:
    return range(1, 7) if team == 2 else range(7, 13)


def pawns(team: int) -> range:
    return range(101, 107) if team == 2 else range(107, 113)


def buildings(team: int) -> list[tuple[str, int, int | None]]:
    """(entity type, entity index, lane) of every building a team starts with."""
    out = []
    for entity_type, lanes in ROSTER:
        for lane in lanes:
            out.append((entity_type, 1000 + 100 * team + len(out), lane))
    return out


def snapshot(game_time: float, missing: tuple[int, ...] = ()) -> list[RawEvent]:
    """The full state a stream opens with: rules, 12 players, every building except `missing` indices."""
    events = [event("message", status="connected", message="Connected to demo event stream.")]
    for team in TEAMS:
        for index in controllers(team):
            events.append(controller(game_time, index, team, kills=0, net_worth=1000, delta="create"))
        for index in pawns(team):
            events.append(pawn(game_time, index, team, health=800, delta="create"))
        for entity_type, index, lane in buildings(team):
            if index not in missing:
                events.append(building(entity_type, game_time, index, team, lane, 5000, delta="create"))
    events.append(mid_boss(game_time, 12750, delta="create"))
    events.append(rules(game_time, delta="create"))
    events.append(tick_end(game_time))
    return events


def ticks(start: float, stop: float, step: float = 0.25) -> list[RawEvent]:
    """tick_end events from start to stop inclusive."""
    count = round((stop - start) / step)
    return [tick_end(start + i * step) for i in range(count + 1)]


def stream(
    changes: dict[float, list[RawEvent]] | None = None, until: float = 60.0, missing: tuple[int, ...] = ()
) -> list[RawEvent]:
    """A whole stream: the opening snapshot at 0 s, a tick every 0.25 s up to `until`, then `end`.

    changes[t] are applied in the tick at game time t; t must be a multiple of 0.25.
    """
    changes = changes or {}
    events = snapshot(0.0, missing)
    for i in range(1, round(until / 0.25) + 1):
        t = i * 0.25
        events += at(t, *changes.get(t, []))
    events.append(end())
    return events


def hud_announcement(game_time: float, title: str) -> RawEvent:
    """A HUD announcement, such as the rift appearing (#Citadel_HUD_Koth_Warning)."""
    return event(
        "hud_announcement", tick=tick_of(game_time), game_time=game_time, event_type="hud_announcement", title=title
    )


def team_msg(game_time: float, kind: int, team: int, player: int | None = None, souls: int = 0) -> RawEvent:
    """A team message: 1 an urn pickup, 2 an urn return, 3 a rift secured; souls is killfeed_gold."""
    return event(
        "team_msg",
        tick=tick_of(game_time),
        game_time=game_time,
        event_type="team_msg",
        team_event=kind,
        team=team,
        lane_color=0,
        player=player,
        killfeed_gold=souls,
    )


GAME_START_S = 82.0  # game_start_time of the fixture's game rules


def as_replay(events: list[RawEvent]) -> list[RawEvent]:
    """The same stream as the server sends it from a replay file: every tick_end early by the
    game rules' game_start_time."""
    out = []
    for event in events:
        if event.name == "tick_end":
            data = json.loads(event.data)
            data["game_time"] -= GAME_START_S
            event = RawEvent(event.name, json.dumps(data), event.received)
        out.append(event)
    return out
