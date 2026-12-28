"""Turn live events into the GameState of features.py, one per second of game time.

Rules found in recorded ranked matches (2026-12-19) and checked against the dump:
- Stream team 2 is Team0 and team 3 is Team1.
- The row for second s uses every event of a tick whose game_time is below s + 1, like the dump's
  whole seconds. game_time is only trusted once the game rules entity has arrived.
- A hero is dead from hero_killed until it respawns with at least half its health. Pawn health alone is not
  enough: a pawn can sit at health 0 for seconds without a death, and a dead hero's pawn can keep
  1 health, or show some health at the base, before the respawn. A pawn first seen at health 0
  died before the stream was joined; its death time is unknown, so its respawn wait counts as 0.
- Each player's hero and net worth come from its player_controller, and a dead hero's death time
  from hero_killed (the second of the event), matched to the player through the pawn's controller.
- A building is destroyed at its first health 0 (health 1 for the Patron, whose first phase ends
  there) or when its entity is deleted. One that is missing from the stream counts as destroyed,
  which covers a stream joined late. A Patron's first phase also ends at its boss_killed, since its
  health does not always show 1 (it stopped at 5 in replay 151529740 and at 7 in 151481271).
- Base Guardians are not sent as entities. Each lane has two; boss_killed names them by objective
  id, and the dump's objective time is the second one.
- The Mid Boss kill goes to the team of the hero with the final hit (boss_killed). The claim goes to
  the team of the latest Rejuvenator pickup (rejuv_status) and moves if the other team picks up a
  later one: the dump gives a split pickup to the team of the last pickup, not to the team with two
  (157245594 and 157278939). It is dated at the kill like the dump.
- Rejuvenators (rejuv_status) are also kept as information that never feeds the model: status 5 is
  a revive used by any hero of the claiming team, and status 6 ends the team's buff window. The
  window lasts 180 s from the first pickup (157337251: pickups at 2151.1, end at 2331.1), or
  until the third revive.
- Rifts and the Soul Urn are information that never feeds the model (157778559, 2026-12-20): the HUD
  announcement #Citadel_HUD_Koth_Warning comes when a rift appears, and team message 3 when a team
  secures it, with that team and the souls it got (killfeed_gold; Sapphire +1,512 at 11:57 and
  +2,814 at 19:35, both seen in the team's net worth). Team message 1 is an urn pickup and 2 an
  urn return, with the souls. One without a player pays none: the urn ran out of time, 90 s after
  its pickup or later (7 of 7 in the recorded matches, 2026-12-24; every return with souls has a player).
- The server's game_time runs on during a pause and jumps back on resume, so the clock stands still
  while the game rules say paused.
- A new connection (a reconnect) resends a full snapshot, which replaces every entity; it is reported
  as a gap. The timeline ends when a Core (boss_tier3 at health 0) falls. The Core stands at full
  health 13.5 s after its Patron's boss_killed (10 of 10 recorded matches), so a 0 before its health
  has risen again is still the first phase.
- More than a second of missing ticks between two tick_end events is a gap: the seconds in it are not
  written, and a Gap is reported instead.
"""

import json
import math
from collections import Counter
from collections.abc import Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any

from deadlock_winprob.features import NO_HERO, GameState, PlayerState, TeamState
from deadlock_winprob.live_events import RawEvent, TickRate, rate_over, without_strays

TEAM0, TEAM1 = 2, 3
MID_BOSS_TEAM = 4
# Building entity type -> (TeamState field, buildings each team starts with, health that ends it).
BUILDINGS = {
    "trooper_boss": ("guardians", 3, 0),
    "boss_tier2": ("walkers", 3, 0),
    "destroyable_building": ("shrines", 2, 0),
    "boss_tier3": ("patrons", 1, 1),
}
BASE_GUARDIAN_OBJECTIVES = range(12, 16)  # ECitadelTeamObjective BarrackBoss_Lane1 to Lane4
BASE_GUARDIANS_PER_LANE = 2
PATRON_OBJECTIVE = 9  # ECitadelTeamObjective Titan, killed when a Patron's first phase ends
# A respawned hero is near full health; a dead one can show some health at the base before that
# (233 of 1895 in a recorded match), and a respawn has been seen at 1665 of 2149.
RESPAWN_HEALTH_SHARE = 0.5
BASE_RADIUS = 2500  # around the Patron: where the pawns of dead heroes with some health stand
REJUV_PICKUP, REJUV_REVIVE, REJUV_WINDOW_END = 4, 5, 6
REJUV_WINDOW_S = 180
DEATHS_MATTER_FROM_S = 600  # before it, not knowing since when a hero is dead changes no % by a point
LONGEST_DEATH_S = 120  # over every death in the recordings (95 s): after this, the one of the snapshot is over
RIFT_WARNING = "#Citadel_HUD_Koth_Warning"
URN_PICKUP, URN_RETURN, RIFT_SECURED = 1, 2, 3  # team message kinds
# A capture message this soon after the last one belongs to the same rift (its souls split between
# the teams); rifts come about 7 minutes apart.
RIFT_SAME_CAPTURE_S = 60
TEAM_INDEX = {TEAM0: 0, TEAM1: 1}


@dataclass(frozen=True)
class Gap:
    """Ticks between these two seconds never arrived; no state is written for the seconds between."""

    from_s: int
    to_s: int


@dataclass(frozen=True)
class End:
    """The last item of a timeline: the winner once a Core falls (0 or 1, like the dump's
    winning_team), or why the stream stopped early."""

    winner: int | None = None
    error: str | None = None


@dataclass
class MidBoss:
    killed_s: int
    killed_by: int | None = None
    pickups: Counter[int] = field(default_factory=Counter)
    claimed_by: int | None = None
    claimer_previous_claim_s: int | None = None  # to restore if the claim moves away
    first_pickup_s: int | None = None
    revives_used: int = 0
    window_ended_s: int | None = None
    # Each team's own buff, for the pages only. The fields above follow the team that claimed it.
    team_first_pickup_s: dict[int, int] = field(default_factory=dict)
    team_revives: Counter[int] = field(default_factory=Counter)
    team_ended_s: dict[int, int] = field(default_factory=dict)
    end_not_known: set[int] = field(default_factory=set)

    def buff(self, team: int, t_s: int) -> dict[str, int] | None:
        """One team's revives left and the end of its buff at second t_s, None if it picked up no Rejuvenator
        or if seconds were missed since and the buff may still run."""
        if team not in self.team_first_pickup_s:
            return None
        end = self.team_first_pickup_s[team] + REJUV_WINDOW_S
        if team in self.end_not_known and t_s < end:
            return None
        return {
            "revives_left": max(0, self.pickups[team] - self.team_revives[team]),
            "window_end_s": min(end, self.team_ended_s.get(team, end)),
        }

    def info(self, t_s: int) -> dict[str, Any]:
        """What viewers may see about this Mid Boss at second t_s, with teams as 0 (Team0) and 1 (Team1). Never a
        model input."""
        window_end = None if self.first_pickup_s is None else self.first_pickup_s + REJUV_WINDOW_S
        if self.window_ended_s is not None and window_end is not None:
            window_end = min(window_end, self.window_ended_s)
        return {
            "killed_s": self.killed_s,
            "killed_by": TEAM_INDEX.get(self.killed_by),
            "pickups": [self.pickups[TEAM0], self.pickups[TEAM1]],
            "claimed_by": TEAM_INDEX.get(self.claimed_by),
            "revives_used": self.revives_used,
            "window_end_s": window_end,
            "buffs": [self.buff(TEAM0, t_s), self.buff(TEAM1, t_s)],
        }


@dataclass
class Rift:
    appeared_s: int | None  # None when the stream joined after the announcement
    secured_s: int | None = None
    secured_by: int | None = None
    souls: Counter[int] = field(default_factory=Counter)

    def info(self) -> dict[str, Any]:
        """What viewers may see about this rift, with teams as 0 (Team0) and 1 (Team1). Never a model input."""
        return {
            "appeared_s": self.appeared_s,
            "secured_s": self.secured_s,
            "secured_by": TEAM_INDEX.get(self.secured_by),
            "souls": [self.souls[TEAM0], self.souls[TEAM1]],
        }


@dataclass
class Urn:
    picked_s: int
    team: int | None  # None once it ran out of time: nobody returned it
    returned_s: int | None = None
    souls: int = 0

    def info(self) -> dict[str, Any]:
        """The Soul Urn as viewers may see it, with the team as 0 or 1. Never a model input."""
        return {
            "picked_s": self.picked_s,
            "team": TEAM_INDEX.get(self.team),
            "returned_s": self.returned_s,
            "souls": self.souls,
        }


@dataclass
class Tracker:
    """Everything known so far, updated one tick at a time."""

    entities: dict[int, dict[str, Any]] = field(default_factory=dict)
    entity_types: dict[int, str] = field(default_factory=dict)
    last_tick: dict[int, int] = field(default_factory=dict)
    destroyed: set[int] = field(default_factory=set)
    between_phases: set[int] = field(default_factory=set)  # Patrons killed, whose Core does not stand yet
    base_guardian_kills: Counter[tuple[int, int]] = field(default_factory=Counter)
    mid_boss_kills: Counter[int] = field(default_factory=Counter)
    mid_boss_claims: Counter[int] = field(default_factory=Counter)
    last_claim_s: dict[int, int] = field(default_factory=dict)
    mid_bosses: list[MidBoss] = field(default_factory=list)
    rifts: list[Rift] = field(default_factory=list)
    urns: list[Urn] = field(default_factory=list)
    seen_messages: set[tuple[str, str]] = field(default_factory=set)
    dead: set[int] = field(default_factory=set)  # pawn indices
    healthy_tick: dict[int, int] = field(default_factory=dict)  # last tick a pawn was seen alive
    died_s: dict[int, int] = field(default_factory=dict)  # pawn index -> second of its current death
    unsure_until_s: int = 0  # they are all back by then
    unsure: set[int] = field(default_factory=set)  # pawns dead when the match came back: nobody saw since when
    winner: int | None = None
    clock_started: bool = False

    def apply(self, name: str, data: dict[str, Any], second: int) -> None:
        if "_entity_" in name:
            self.apply_entity(data)
            return
        apply = {
            "boss_killed": self.apply_boss_killed,
            "rejuv_status": self.apply_rejuv,
            "hero_killed": self.apply_hero_killed,
            "hud_announcement": self.apply_announcement,
            "team_msg": self.apply_team_msg,
        }.get(name)
        key = (name, json.dumps(data, sort_keys=True))
        if apply is not None and key not in self.seen_messages:
            self.seen_messages.add(key)
            apply(data, second)

    def of_type(self, entity_type: str, team: int | None = None) -> dict[int, dict[str, Any]]:
        """The entities of a type by index, or only a team's."""
        return {
            i: e
            for i, e in self.entities.items()
            if self.entity_types[i] == entity_type and (team is None or e.get("team") == team)
        }

    def rejoin(self) -> None:
        """A new connection: its snapshot replaces every entity. Deaths, boss kills and claims
        stay, since only messages give them."""
        self.entities.clear()
        self.entity_types.clear()
        self.last_tick.clear()
        self.clock_started = False

    def apply_entity(self, data: dict[str, Any]) -> None:
        index, delta, entity_type = data.get("entity_index"), data.get("delta"), data.get("entity_type")
        tick = data.get("tick", 0)
        if index is None or tick < self.last_tick.get(index, tick):
            return
        self.last_tick[index] = tick
        if entity_type == "game_rules_proxy":
            self.clock_started = True
        if delta == "delete":
            self.entities.pop(index, None)
            self.unsure.discard(index)
            if entity_type in BUILDINGS:
                self.destroyed.add(index)
            return
        if delta == "leave":
            return
        fields = {k: v for k, v in data.items() if v is not None}
        was_destroyed = index in self.destroyed
        if entity_type == "player_pawn" and index not in self.entities and fields.get("health") == 0:
            self.dead.add(index)  # already dead when the stream was joined
        if fields.get("health", 0) > self.entities.get(index, {}).get("health", 0):
            self.between_phases.discard(index)
        self.entities[index] = {**self.entities.get(index, {}), **fields}
        self.entity_types[index] = entity_type
        if entity_type in BUILDINGS and fields.get("health", 1 << 30) <= BUILDINGS[entity_type][2]:
            self.destroyed.add(index)
        core_can_fall = was_destroyed and index not in self.between_phases
        if entity_type == "boss_tier3" and core_can_fall and fields.get("health") == 0:
            # The Patron's second phase, the Core, after its first phase ended: the match is over.
            self.winner = 1 if self.entities[index].get("team") == TEAM0 else 0
        if entity_type == "player_pawn" and "health" in fields:
            # Only hero_killed starts a death: a pawn can sit at health 0 for a few seconds without
            # dying. A dead hero's pawn can keep 1 health, or show some health at the base, until
            # the respawn.
            if fields["health"] >= RESPAWN_HEALTH_SHARE * self.entities[index].get("max_health", 0):
                self.healthy_tick[index] = tick
                self.dead.discard(index)
                self.unsure.discard(index)
                self.died_s.pop(index, None)

    def maybe_dead(self) -> set[int]:
        """The pawns that a snapshot may show dead. Most have 0 health, but it can be 1, or some at the base."""
        patrons = {e.get("team"): e.get("position") for e in self.of_type("boss_tier3").values()}
        out = set()
        for index, pawn in self.of_type("player_pawn").items():
            health, here, base = pawn.get("health", 0), pawn.get("position"), patrons.get(pawn.get("team"))
            at_base = bool(here and base) and math.dist(here[:2], base[:2]) < BASE_RADIUS
            low = health < RESPAWN_HEALTH_SHARE * pawn.get("max_health", 0)
            if index in self.dead or health <= 1 or (low and at_base):
                out.add(index)
        return out

    def forget_buffs(self) -> None:
        """Seconds were missed, and a Rejuvenator from before them may have ended in them."""
        for boss in self.mid_bosses:
            boss.end_not_known.update(boss.team_first_pickup_s)

    def match_mode(self) -> int | None:
        """The match mode the game rules give (ECitadelMatchMode), None from a server that does not send it."""
        return next((rules.get("match_mode") for rules in self.of_type("game_rules_proxy").values()), None)

    def paused(self) -> bool:
        return any(rules.get("game_paused") for rules in self.of_type("game_rules_proxy").values())

    def pause_began(self, tick: int, game_time: float, rate: TickRate) -> int | None:
        """The second the current pause began, seen at this tick, None if the rules do not say. The ticks of
        earlier pauses are not game time; those of the current one are added to the total when it ends."""
        for rules in self.of_type("game_rules_proxy").values():
            if rules.get("game_paused"):
                fields = [rules.get(name) for name in ("pause_start_tick", "total_paused_ticks", "game_start_time")]
                if all(isinstance(value, (int, float)) for value in fields) and fields[0]:  # tick 0: not set
                    pause_start, earlier_pauses, game_start_s = fields
                    rate.settle(rate_over(tick - earlier_pauses, game_time + game_start_s))
                    return int(((pause_start - earlier_pauses) / rate.per_s - game_start_s) // 1)
        return None

    def team_of(self, index: int | None) -> int | None:
        if index is None or self.entity_types.get(index) != "player_pawn":
            return None
        return self.entities[index].get("team")

    def apply_hero_killed(self, data: dict[str, Any], second: int) -> None:
        victim = data.get("entindex_victim")
        if data.get("tick", 0) >= self.healthy_tick.get(victim, 0):  # not a death already over
            self.dead.add(victim)
            self.died_s[victim] = second

    def apply_announcement(self, data: dict[str, Any], second: int) -> None:
        if data.get("title") == RIFT_WARNING:
            self.rifts.append(Rift(appeared_s=second))

    def apply_boss_killed(self, data: dict[str, Any], second: int) -> None:
        owner, objective = data.get("objective_team"), data.get("objective_id")
        if owner in (TEAM0, TEAM1) and objective in BASE_GUARDIAN_OBJECTIVES:
            self.base_guardian_kills[(owner, objective)] += 1
        elif owner in (TEAM0, TEAM1) and objective == PATRON_OBJECTIVE:
            patrons = self.of_type("boss_tier3", owner)
            self.destroyed.update(patrons)
            self.between_phases.update(patrons)
        elif owner == MID_BOSS_TEAM:
            killer = self.team_of(data.get("killer"))
            self.mid_bosses.append(MidBoss(killed_s=second, killed_by=killer if killer in (TEAM0, TEAM1) else None))
            if killer in (TEAM0, TEAM1):
                self.mid_boss_kills[killer] += 1
                self.claim(killer)

    def apply_rejuv(self, data: dict[str, Any], second: int) -> None:
        team, status = data.get("user_team"), data.get("status")
        if team not in (TEAM0, TEAM1) or not self.mid_bosses:
            return
        boss = self.mid_bosses[-1]
        if status == REJUV_PICKUP:
            boss.pickups[team] += 1
            boss.team_first_pickup_s.setdefault(team, second)
            if boss.first_pickup_s is None:
                boss.first_pickup_s = second
            self.claim(team)
        elif status == REJUV_REVIVE:
            boss.team_revives[team] += 1
            if boss.claimed_by == team:
                boss.revives_used += 1
        elif status == REJUV_WINDOW_END:
            boss.team_ended_s.setdefault(team, second)
            if boss.claimed_by == team and boss.window_ended_s is None:
                boss.window_ended_s = second

    def apply_team_msg(self, data: dict[str, Any], second: int) -> None:
        kind, team, souls = data.get("team_event"), data.get("team"), data.get("killfeed_gold") or 0
        if team not in (TEAM0, TEAM1):
            return
        if kind == RIFT_SECURED:
            last = self.rifts[-1] if self.rifts else None
            if last is None or (last.secured_s is not None and second - last.secured_s > RIFT_SAME_CAPTURE_S):
                last = Rift(appeared_s=None)  # its announcement came before the stream was joined
                self.rifts.append(last)
            if last.secured_s is None:
                last.secured_s = second
            last.souls[team] += souls
            other = TEAM1 if team == TEAM0 else TEAM0
            if last.secured_by is None or last.souls[team] > last.souls[other]:
                last.secured_by = team
        elif kind == URN_PICKUP:
            if self.urns and self.urns[-1].returned_s is None:
                self.urns[-1].team = team  # taken from the carrier
            else:
                self.urns.append(Urn(picked_s=second, team=team))
        elif kind == URN_RETURN:
            if not self.urns or self.urns[-1].returned_s is not None:
                self.urns.append(Urn(picked_s=second, team=team))
            urn = self.urns[-1]
            urn.team = None if data.get("player") is None else team
            urn.returned_s, urn.souls = second, souls

    def claim(self, team: int) -> None:
        """Give the last Mid Boss to `team`, taking it from the team that held it."""
        boss = self.mid_bosses[-1]
        if boss.claimed_by == team:
            return
        if boss.claimed_by is not None:
            self.mid_boss_claims[boss.claimed_by] -= 1
            if boss.claimer_previous_claim_s is None:
                self.last_claim_s.pop(boss.claimed_by, None)
            else:
                self.last_claim_s[boss.claimed_by] = boss.claimer_previous_claim_s
        boss.claimed_by, boss.claimer_previous_claim_s = team, self.last_claim_s.get(team)
        self.mid_boss_claims[team] += 1
        self.last_claim_s[team] = max(boss.killed_s, self.last_claim_s.get(team, boss.killed_s))

    def _controller_of(self, pawn: int, controllers: dict[int, dict[str, Any]]) -> int | None:
        """The controller of a pawn: the pawn's controller field, else the only controller with its hero.

        The pawn's controller field is the reliable link; a controller's pawn field can point
        elsewhere (157312094). Private lobbies can have the same hero twice on a team.
        """
        controller = self.entities[pawn].get("controller")
        if controller in controllers:
            return controller
        same_hero = [i for i, e in controllers.items() if e.get("hero_id") == self.entities[pawn].get("hero_id")]
        return same_hero[0] if len(same_hero) == 1 else None

    def accounts(self, team: int) -> tuple[int, ...]:
        """Account ids of the team's players, from their player_controller steam_id (for the pre-game ratings)."""
        return tuple(int(e["steam_id"]) for e in self.of_type("player_controller", team).values() if e.get("steam_id"))

    def team_state(self, team: int) -> TeamState:
        other = TEAM1 if team == TEAM0 else TEAM0
        controllers = self.of_type("player_controller", team)
        pawns = self.of_type("player_pawn", team)
        buildings: dict[str, int] = {}
        for entity_type, (feature, count, _) in BUILDINGS.items():
            buildings[feature] = count - sum(i not in self.destroyed for i in self.of_type(entity_type, other))
        base_guardians = sum(
            1
            for (owner, _), kills in self.base_guardian_kills.items()
            if owner == other and kills >= BASE_GUARDIANS_PER_LANE
        )
        died_s = {}  # controller index -> second of its hero's current death
        for i in pawns:
            if i in self.dead and i in self.died_s:
                controller = self._controller_of(i, controllers)
                if controller is not None:
                    died_s[controller] = self.died_s[i]
        return TeamState(
            net_worth=sum(p.get("net_worth", 0) for p in controllers.values()),
            kills=sum(p.get("kills", 0) for p in controllers.values()),
            heroes_alive=sum(i not in self.dead for i in pawns),
            barrack_bosses=base_guardians,
            mid_boss_claims=self.mid_boss_claims[team],
            last_mid_boss_claim_s=self.last_claim_s.get(team),
            mid_boss_kills=self.mid_boss_kills[team],
            players=tuple(
                PlayerState(hero_id=p.get("hero_id", NO_HERO), died_s=died_s.get(i)) for i, p in controllers.items()
            ),
            **buildings,
        )

    def state(self, t_s: int) -> GameState:
        return GameState(t_s=t_s, team0=self.team_state(TEAM0), team1=self.team_state(TEAM1))


def _decode(event: RawEvent) -> dict[str, Any] | None:
    try:
        data = json.loads(event.data)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def said_paused(event: RawEvent) -> bool | None:
    """Whether the game is paused, if this event says it."""
    if not event.name.startswith("game_rules_proxy_entity_"):
        return None
    paused = (_decode(event) or {}).get("game_paused")
    return paused if isinstance(paused, bool) else None


def _apply_order(item: tuple[str, dict[str, Any]]) -> int:
    name = item[0]
    return 0 if "_entity_" in name else 1 if name == "boss_killed" else 2


class _Seconds:
    """The seconds of a timeline: the one being filled and the last one written."""

    def __init__(self, tracker: Tracker) -> None:
        self.tracker = tracker
        self.rate = TickRate()
        self.pending: list[tuple[str, dict[str, Any]]] = []  # the events of a tick, until its tick_end
        self.current: int | None = None  # the second being filled
        self.written: int | None = None
        self.last_tick: int | None = None
        self.rejoined = False

    def write(self) -> Iterator[GameState]:
        """The second being filled, unless it was written before."""
        if self.current is not None and (self.written is None or self.current > self.written):
            self.written = self.current
            yield self.tracker.state(self.current)

    def rejoin(self) -> Iterator[GameState]:
        """A reconnect: the server starts again with a full snapshot."""
        yield from self.write()
        self.tracker.rejoin()
        self.pending, self.rejoined = [], True

    def gap(self, second: int) -> Iterator[Gap]:
        yield Gap(from_s=self.current, to_s=second)
        if second > self.current + 1:
            self.tracker.forget_buffs()

    def apply_pending(self, second: int) -> None:
        # Entities first, so a boss kill in the same tick can look up the killer's team.
        for name, payload in sorted(self.pending, key=_apply_order):
            with suppress(TypeError, ValueError, AttributeError):  # a field of an unexpected type
                self.tracker.apply(name, payload, second)
        self.pending = []

    def end_tick(self, tick: int, game_time: float) -> Iterator[GameState | Gap]:
        """Apply the events of the tick. The tracker's winner is set if a Core fell in it."""
        tracker, clock_was_running = self.tracker, self.tracker.clock_started
        second = int(game_time // 1)
        if clock_was_running and self.current is not None and self.last_tick is not None:
            if tracker.paused():
                # The server's game_time runs on during a pause and jumps back on resume.
                second = self.current
            if second > self.current:
                yield from self.write()
            if tick - self.last_tick > self.rate.per_s:
                yield from self.gap(second)
        self.apply_pending(second)
        if tracker.winner is not None or not tracker.clock_started:
            return
        came_back = False
        if not clock_was_running:
            if tracker.paused() and (began := tracker.pause_began(tick, game_time, self.rate)) is not None:
                second = began  # joined during a pause: game_time is already past it, and will jump back
            came_back = self.rejoined and self.current is not None
            yield from self.join(second, came_back)
        if tracker.unsure and second >= tracker.unsure_until_s:
            tracker.unsure = set()
        self.current = second if self.current is None else max(self.current, second)
        if came_back and tracker.paused():
            yield from self.write()  # nothing more comes for this second until the pause is over
        self.last_tick = tick if self.last_tick is None else max(self.last_tick, tick)

    def join(self, second: int, came_back: bool) -> Iterator[Gap]:
        """The clock is known from this second on, for the first time or after a reconnect."""
        if came_back:
            missed = second > self.current + 1
            self.rejoined = False
            yield from self.gap(second)
        else:
            missed = self.current is None and second >= DEATHS_MATTER_FROM_S
        if missed:
            self.tracker.unsure, self.tracker.unsure_until_s = self.tracker.maybe_dead(), second + LONGEST_DEATH_S


def timeline(events: Iterable[RawEvent], tracker: Tracker | None = None) -> Iterator[GameState | Gap | End]:
    """GameState for every second of game time, in order, a Gap wherever ticks are missing, and End.

    Events are applied a tick at a time, when the tick's tick_end arrives. Unknown or unreadable
    events are skipped. The timeline ends at `end`, or when a Core falls; a stream that stops
    before either ends with the reason. A caller that passes its own tracker can read it, for
    example its Mid Bosses, when a GameState is yielded: it holds that state then.
    """
    tracker = Tracker() if tracker is None else tracker
    seconds = _Seconds(tracker)
    error = "the stream stopped before end"
    for event in without_strays(events, seconds.rate):
        if event.name == "end":
            yield from seconds.write()
            yield End()
            return
        if event.name == "error":
            error = event.data
            continue
        data = _decode(event)
        if data is None:
            continue
        if event.name == "message" and data.get("status") == "connected" and tracker.clock_started:
            yield from seconds.rejoin()
        elif event.name != "tick_end":
            seconds.pending.append((event.name, data))
        elif isinstance(data.get("tick"), int) and isinstance(data.get("game_time"), (int, float)):
            yield from seconds.end_tick(data["tick"], data["game_time"])
            if tracker.winner is not None:
                yield End(winner=tracker.winner)
                return
    yield from seconds.write()
    yield End(error=error)
