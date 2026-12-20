"""Messages for the overlay and the caster panel, the stream delay and the manual gate.

pipeline() turns live events into three kinds of message, all stamped with game time only so a
replay gives the same bytes:
- tick: every game second, P(Team0 wins) and the odds line;
- swing: a fight that moved the probability, with its card and causes;
- rejuv: a Mid Boss's Rejuvenator pickups or buff window changed.
"""

import json
import tomllib
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from deadlock_winprob.cards import DEFAULT_NAMES, make_card, odds_line
from deadlock_winprob.live_events import RawEvent
from deadlock_winprob.live_runner import run
from deadlock_winprob.model import Model
from deadlock_winprob.swings import SwingConfig, SwingDetector

STREAM_CONFIG = Path(__file__).resolve().parents[2] / "config" / "stream.toml"
MODES = ("auto", "manual")
DISPLAYS = ("cards", "odds")


@dataclass
class StreamSettings:
    delay_s: float = 0
    mode: str = "auto"
    display: str = "cards"
    card_s: float = 6
    overlay_rejuv: bool = False
    team_names: list[str] = field(default_factory=lambda: list(DEFAULT_NAMES))

    def public(self) -> dict[str, Any]:
        return {"type": "settings", **self.__dict__}


def load_stream_settings(path: Path = STREAM_CONFIG) -> StreamSettings:
    with path.open("rb") as f:
        return StreamSettings(**tomllib.load(f))


def encode(message: dict[str, Any]) -> str:
    return json.dumps(message, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def pipeline(
    events: Iterable[RawEvent],
    model: Model,
    config: SwingConfig,
    names: Callable[[], tuple[str, str]] = lambda: DEFAULT_NAMES,
) -> Iterator[dict[str, Any]]:
    detector = SwingDetector(config)
    last_mid_boss = None
    for row in run(events, model):
        if "end" in row:
            yield {"type": "end", **{k: v for k, v in row.items() if k != "end"}}
            continue
        if "t_s" not in row:
            yield {"type": "gap", "from_s": row["gap_from_s"], "to_s": row["gap_to_s"]}
            continue
        team_names = names()
        yield {"type": "tick", "t_s": row["t_s"], "p_team0": row["p_team0"], "odds": odds_line(row["p_team0"], team_names)}
        mid_boss = row["mid_bosses"][-1] if row["mid_bosses"] else None
        if mid_boss is not None and mid_boss != last_mid_boss and sum(mid_boss["pickups"]):
            yield {"type": "rejuv", "t_s": row["t_s"], **mid_boss}
        last_mid_boss = mid_boss
        for swing in detector.feed(row):
            card = make_card(model, swing.before_row, swing.after_row, swing.start_s, team_names)
            yield {
                "type": "swing",
                "id": f"swing-{swing.start_s}",
                "start_s": swing.start_s,
                "t_s": swing.end_s,
                "before": swing.before,
                "after": swing.after,
                "on_air": swing.on_air,
                "held": swing.held,
                "card": card,
            }


class DelayBuffer:
    """Holds messages for delay_s seconds of wall clock, then releases them in the order they came.
    A new delay applies to the waiting messages too, counted from when each was pushed, so a
    mistyped long delay that is corrected does not hold the overlay."""

    def __init__(self, delay_s: float) -> None:
        self.delay_s = delay_s
        self.waiting: deque[tuple[float, dict[str, Any]]] = deque()  # (pushed at, message)

    def set_delay(self, delay_s: float) -> None:
        self.delay_s = delay_s

    def push(self, message: dict[str, Any], now: float) -> None:
        self.waiting.append((now, message))

    def release(self, now: float) -> list[dict[str, Any]]:
        out = []
        while self.waiting and self.waiting[0][0] + self.delay_s <= now:
            out.append(self.waiting.popleft()[1])
        return out


class Gate:
    """Decides which messages go towards the overlay. Swings held by the detector (early, cooldown)
    never do. In manual mode an on-air swing waits until send(id), and drop(id) discards it."""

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
