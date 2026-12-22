"""What really happened to each card, for the panel: the overlay page only receives, it reports nothing."""

import math
from typing import Any

FRESH_S = 60  # a waiting card is offered as new for this long, or until the stream delay runs out
FADE_S = 0.4  # between two cards on the overlay page


def whole_s(seconds: float) -> int:
    return max(0, math.ceil(round(seconds, 2)))


class CardLog:
    """The overlay page shows its cards one after the other, each for card_s seconds. This keeps the
    same times, so a card is called on air only while it is on screen."""

    def __init__(self, card_s: float) -> None:
        self.card_s = card_s
        self.settled: dict[str, dict[str, Any]] = {}  # card id -> held, dropped, not shown or aired
        self.screen: list[tuple[str, float]] = []  # (card id, when it comes on screen), for the cards the overlay has
        self.on_air: dict[str, int | None] = {}  # the card on screen now -> the game time it came on
        self.free_at = 0.0  # when the overlay page can show another card

    def settle(self, card_id: str, state: str, **more: Any) -> None:
        self.settled[card_id] = {"state": state, **more}

    def released(self, card_id: str, now: float) -> None:
        """The card went to the overlay page."""
        start = max(now, self.free_at)
        self.free_at = start + self.card_s + FADE_S
        self.screen.append((card_id, start))

    def update(self, now: float, hidden: str | None, game_s: int | None) -> None:
        """Move the cards on. hidden is why the overlay shows no card at all, if it does not."""
        for card_id, start in list(self.screen):
            if card_id not in self.on_air and (hidden or now < start):
                if hidden:
                    self.screen.remove((card_id, start))
                    self.settle(card_id, "not shown", why=hidden)
                continue
            self.on_air.setdefault(card_id, game_s)
            if hidden or now >= start + self.card_s:
                self.screen.remove((card_id, start))
                self.settle(card_id, "aired", game_s=self.on_air.pop(card_id))
        if hidden == "no overlay":
            self.free_at = now

    def states(self, now: float, leaving: dict[str, float], waiting: dict[str, float], delay_s: float) -> dict[str, dict[str, Any]]:
        """Every card's state. leaving: card id -> when its delay is over; waiting: card id -> when its
        swing came, for the cards that wait for a click, oldest first."""
        out = dict(self.settled)
        for card_id, at in leaving.items():
            out[card_id] = {"state": "queued", "in_s": whole_s(at - now)}
        for card_id, start in self.screen:
            out[card_id] = {"state": "on air"} if card_id in self.on_air else {"state": "queued", "in_s": whole_s(start - now)}
        for card_id, came_at in waiting.items():
            age = now - came_at
            newest = card_id == list(waiting)[-1]
            out[card_id] = {"state": "waiting", "age_s": int(round(age, 2)), "fresh_s": whole_s(max(FRESH_S, delay_s) - age) if newest else 0}
        return out
