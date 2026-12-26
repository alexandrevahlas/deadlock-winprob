"""A small hand-written feed in the shape the live-events server sends: twelve players, kills and souls."""

import json
from collections.abc import Iterator

from deadlock_winprob.live_events import RawEvent

BUILDINGS = (
    ("trooper_boss", (1, 4, 6)),
    ("boss_tier2", (1, 4, 6)),
    ("destroyable_building", (None, None)),
    ("boss_tier3", (0,)),
)


def event(name: str, t: float, **data) -> RawEvent:
    body = {"tick": 10_000 + round(t * 64), "game_time": float(t), "event_type": name, **data}
    return RawEvent(name, json.dumps(body), float(t))


def entity(kind: str, delta: str, t: float, index: int, **data) -> RawEvent:
    return event(f"{kind}_entity_{delta}", t, delta=delta, entity_index=index, entity_type=kind, **data)


def match_feed(seconds: int = 60, first_account: int = 100, lead_per_s: int = 200) -> Iterator[RawEvent]:
    """Amber (stream team 2) earns lead_per_s more souls a second than Sapphire."""
    yield entity("game_rules_proxy", "create", 0, 60, game_start_time=0.0, game_paused=False, total_paused_ticks=0)
    index = 200
    for team in (2, 3):
        for kind, lanes in BUILDINGS:
            for lane in lanes:
                index += 1
                yield entity(kind, "create", 0, index, team=team, lane=lane, health=1000, max_health=1000)
    for t in range(seconds):
        for slot in range(12):
            team = 2 if slot < 6 else 3
            yield entity(
                "player_controller", "create" if t == 0 else "update", t, slot + 1, team=team, hero_id=slot + 1, pawn=slot + 101,
                steam_id=first_account + slot, steam_name=f"<b>player {slot}</b>", player_slot=slot, kills=0, deaths=0, assists=0,
                net_worth=1000 + (t * lead_per_s if team == 2 else 0),
            )  # fmt: skip
            if t == 0:
                yield entity(
                    "player_pawn",
                    "create",
                    t,
                    slot + 101,
                    team=team,
                    hero_id=slot + 1,
                    controller=slot + 1,
                    health=800,
                    max_health=800,
                )
        yield event("tick_end", t)
    yield RawEvent("end", "end", float(seconds))
