"""Messages for the overlay and the caster panel, the stream delay and the manual gate.

pipeline() turns live events into three kinds of message, all stamped with game time only so a
replay gives the same bytes:
- tick: every game second, P(Team0 wins) and the odds line;
- swing: a fight that moved the probability, with its card and causes;
- rejuv: a Mid Boss's Rejuvenator pickups or buff window changed;
- event: kills, buildings and Mid Boss kills or claims of one second, and how much the probability
  moved in it, for the panel's timeline.
"""

import json
import tomllib
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from deadlock_winprob.cards import DEFAULT_NAMES, PREGAME_CAUSE, make_card, odds_line, swing_cause
from deadlock_winprob.live_events import RawEvent
from deadlock_winprob.live_runner import run
from deadlock_winprob.model import Model
from deadlock_winprob.pregame import Ratings, night_shift_model
from deadlock_winprob.swings import BUILDING_CAUSES, Swing, SwingConfig, SwingDetector, is_flat

STREAM_CONFIG = Path(__file__).resolve().parents[2] / "config" / "stream.toml"
MODES = ("auto", "manual")
DISPLAYS = ("cards", "odds")
SIDES = ("left", "right")


@dataclass
class StreamSettings:
    delay_s: float = 0
    mode: str = "auto"
    display: str = "cards"
    card_s: float = 8
    overlay_rejuv: bool = False
    # Where a card stands, in pixels of a 1920x1080 stream: from that side, and its foot from the bottom.
    card_side: str = "right"
    card_edge_px: int = 12
    card_bottom_px: int = 441
    team_names: list[str] = field(default_factory=lambda: list(DEFAULT_NAMES))
    # Images made for the stream, as file names in frontend/assets/; empty shows text only.
    team_logos: list[str] = field(default_factory=lambda: ["", ""])
    icons: dict[str, str] = field(default_factory=dict)  # card header ("Walker down") -> image

    def public(self) -> dict[str, Any]:
        return {"type": "settings", **self.__dict__}


def load_stream_settings(path: Path = STREAM_CONFIG) -> StreamSettings:
    with path.open("rb") as f:
        settings = StreamSettings(**tomllib.load(f))
    if settings.card_side not in SIDES:
        raise ValueError(f"card_side must be one of {SIDES}")
    if not 0 <= settings.card_edge_px < 1920:
        raise ValueError("card_edge_px must be from 0 to 1919")
    if not 0 <= settings.card_bottom_px < 1080:
        raise ValueError("card_bottom_px must be from 0 to 1079")
    return settings


def encode(message: dict[str, Any]) -> str:
    return json.dumps(message, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def second_events(previous: dict[str, Any], current: dict[str, Any]) -> list[dict[str, Any]]:
    """What each team did in one second, from the feature rows of it and the second before."""
    out = []
    for team in (0, 1):
        kills = previous[f"heroes_alive_{1 - team}"] - current[f"heroes_alive_{1 - team}"]
        if kills > 0:
            out.append({"team": team, "what": "kill", "count": kills})
        for feature, cause in BUILDING_CAUSES.items():
            taken = current[f"{feature}_{team}"] - previous[f"{feature}_{team}"]
            if taken > 0:
                out.append({"team": team, "what": cause, "count": taken})
        for kind, what in (("kills", "Mid Boss kill"), ("claims", "Mid Boss claim")):
            if current[f"mid_boss_{kind}_{team}"] > previous[f"mid_boss_{kind}_{team}"]:
                out.append({"team": team, "what": what, "count": 1})
    return out


def pipeline(
    events: Iterable[RawEvent],
    model: Model,
    config: SwingConfig,
    names: Callable[[], tuple[str, str]] = lambda: DEFAULT_NAMES,
    ratings: Ratings | None = None,
) -> Iterator[dict[str, Any]]:
    """Messages for the panel and overlay. With ratings, ticks carry the pre-game edge. Swings are
    detected and their causes split on the game-state model alone, so the edge fading out never makes
    a card; a card prints the shown probability, and the edge's change is its own cause."""
    detector = SwingDetector(config, lambda swing: swing_cause(card_model(model, swing), swing))
    last_mid_boss = None
    last_urn = None
    previous = None
    for row in run(events, model, ratings):
        team_names = names()
        if "t_s" in row:
            tick = {"type": "tick", "t_s": row["t_s"], "p_team0": row["p_team0"], "odds": odds_line(row["p_team0"], team_names)}
            yield {**tick, "pregame": True} if ratings is not None and ratings.applied else tick
            if previous is not None and row.get("night_shift") != previous.get("night_shift"):
                previous = None  # the Night Shift odds start here: their jump is no change of the game
            if previous is not None and (happened := second_events(previous["features"], row["features"])):
                yield {"type": "event", "t_s": row["t_s"], "items": happened, "p_before": previous["p_team0"], "p_after": row["p_team0"]}
            previous = row
            mid_boss = row["mid_bosses"][-1] if row["mid_bosses"] else None
            if mid_boss is not None and mid_boss != last_mid_boss and sum(mid_boss["pickups"]):
                yield {"type": "rejuv", "t_s": row["t_s"], **mid_boss}
            last_mid_boss = mid_boss
            urn = (row.get("urns") or [None])[-1]
            if urn is not None and urn != last_urn:
                yield {"type": "urn", "t_s": row["t_s"], **urn}
            last_urn = urn
        elif "end" not in row:
            yield {"type": "gap", "from_s": row["gap_from_s"], "to_s": row["gap_to_s"]}
            previous = None
        # Gaps and the end are fed too: a gap drops what was under way, the end closes it.
        for swing in detector.feed({**row, "p_team0": row["p_model"], "p_shown": row["p_team0"]} if "p_model" in row else row):
            yield swing_message(swing, model, config, team_names)
        if "end" in row:
            yield {"type": "end", **{k: v for k, v in row.items() if k != "end"}}


def card_model(model: Model, swing: Swing) -> Model:
    """The model a swing's card is split into causes with."""
    return night_shift_model(model) if "night_shift" in swing.after_row else model


def swing_message(swing: Swing, model: Model, config: SwingConfig, names: tuple[str, str]) -> dict[str, Any]:
    model = card_model(model, swing)
    card = make_card(model, swing.before_row, swing.after_row, swing.start_s, names, swing.trigger, swing.rows, swing.team, swing.lead)
    if swing.held == "pre-game edge":
        sign = 1 if card["team"] == 0 else -1
        edge_pts = sign * 100 * (
            (swing.after_row["p_shown"] - swing.before_row["p_shown"]) - (swing.after_row["p_team0"] - swing.before_row["p_team0"])
        )
        card = {**card, "top_causes": [*card["top_causes"], [PREGAME_CAUSE, round(edge_pts, 1)]]}
    return {
        "type": "swing",
        "id": f"swing-{swing.end_s}-{swing.trigger or 'fight'}",
        "start_s": swing.start_s,
        "t_s": swing.end_s,
        "before": swing.before_row.get("p_shown", swing.before),
        "after": swing.after_row.get("p_shown", swing.after),
        "on_air": swing.on_air,
        "held": swing.held,
        "flat": is_flat(swing.before_row, swing.after_row, config.threshold_pts),
        "trigger": swing.trigger,
        "card": card,
    }


class DelayBuffer:
    """Holds messages for delay_s seconds of wall clock, then releases them in the order they came,
    also one that is pushed later than it came (a card approved by hand).
    A new delay applies to the waiting messages too, counted from when each came, so a
    mistyped long delay that is corrected does not hold the overlay."""

    def __init__(self, delay_s: float) -> None:
        self.delay_s = delay_s
        self.waiting: deque[tuple[float, dict[str, Any]]] = deque()  # (came at, message), oldest first

    def set_delay(self, delay_s: float) -> None:
        self.delay_s = delay_s

    def push(self, message: dict[str, Any], came_at: float) -> None:
        place = len(self.waiting)
        while place and self.waiting[place - 1][0] > came_at:
            place -= 1
        self.waiting.insert(place, (came_at, message))

    def release(self, now: float) -> list[dict[str, Any]]:
        out = []
        while self.waiting and self.waiting[0][0] + self.delay_s <= now:
            out.append(self.waiting.popleft()[1])
        return out


class Gate:
    """Decides which messages go towards the overlay. Swings held by the detector (see
    SwingDetector.held) never do. In manual mode an on-air swing waits until send(id), and drop(id)
    discards it."""

    def __init__(self, mode: str = "auto") -> None:
        self.set_mode(mode)
        self.waiting: dict[str, dict[str, Any]] = {}

    def set_mode(self, mode: str) -> None:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        self.mode = mode

    def offer(self, message: dict[str, Any]) -> list[dict[str, Any]]:
        if message["type"] != "swing":
            return [message]
        if message.get("on_air") is False:
            return []
        if self.mode == "manual":
            self.waiting[message["id"]] = message
            return []
        return [message]

    def pending(self) -> list[str]:
        return list(self.waiting)

    def send(self, swing_id: str) -> list[dict[str, Any]]:
        message = self.waiting.pop(swing_id, None)
        return [] if message is None else [message]

    def drop(self, swing_id: str) -> list[dict[str, Any]]:
        self.waiting.pop(swing_id, None)
        return []
