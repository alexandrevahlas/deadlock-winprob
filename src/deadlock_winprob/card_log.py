"""What really happened to each card, for the panel: the overlay page only receives, it reports nothing."""

import math
from collections.abc import Set
from typing import Any

FRESH_S = 60  # a waiting card is offered as new for this long, or until the stream delay runs out
FADE_S = 0.5  # between two cards on the overlay page, while the first one leaves


def whole_s(seconds: float) -> int:
    return max(0, math.ceil(round(seconds, 2)))


class CardLog:
    """The overlay page shows its cards one after the other, each for card_s seconds. This keeps the
    same times, so a card is called on air only while it is on screen. A page that was reloaded is a
    new page: it has none of the cards of the old one."""

    def __init__(self, card_s: float) -> None:
        self.card_s = card_s
        self.settled: dict[str, dict[str, Any]] = {}  # card id -> held, dropped, not sent, not shown or aired
        self.screen: list[tuple[str, float, Set[Any]]] = []  # (card id, when it comes on screen, the pages that got it)
        self.on_air: dict[str, int | None] = {}  # the card on screen now -> the game time it came on
        self.free_at = 0.0  # when the overlay page can show another card

    def settle(self, card_id: str, state: str, **more: Any) -> None:
        self.settled[card_id] = {"state": state, **more}

    def released(self, card_id: str, now: float, pages: Set[Any]) -> None:
        """The card went to these overlay pages."""
        start = max(now, self.free_at)
        self.free_at = start + self.card_s + FADE_S
        self.screen.append((card_id, start, frozenset(pages)))

    def update(self, now: float, pages: Set[Any], odds_line: bool, game_s: int | None) -> None:
        """Move the cards on. pages: the overlay pages open now."""
        for card in list(self.screen):
            card_id, start, got_it = card
            closed = got_it.isdisjoint(pages)
            hidden = "no overlay" if closed else "odds line" if odds_line else None
            if card_id not in self.on_air:
                if hidden:
                    self.screen.remove(card)
                    self.settle(card_id, "not shown", why=hidden)
                    self.free_at = min(self.free_at, start)  # it takes no time on the page
                    continue
                if now < start:
                    continue
                self.on_air[card_id] = game_s
            if hidden or now >= start + self.card_s:
                self.screen.remove(card)
                self.settle(card_id, "aired", game_s=self.on_air.pop(card_id))
                if closed:
                    self.free_at = now

    def states(self, now: float, leaving: dict[str, float], waiting: dict[str, float], delay_s: float) -> dict[str, dict[str, Any]]:
        """Every card's state. leaving: card id -> when its delay is over; waiting: card id -> when its
        swing came, for the cards that wait for a click, oldest first."""
        out = dict(self.settled)
        for card_id, at in leaving.items():
            out[card_id] = {"state": "queued", "in_s": whole_s(at - now)}
        for card_id, start, _ in self.screen:
            out[card_id] = {"state": "on air"} if card_id in self.on_air else {"state": "queued", "in_s": whole_s(start - now)}
        for card_id, came_at in waiting.items():
            age = now - came_at
            newest = card_id == list(waiting)[-1]
            out[card_id] = {"state": "waiting", "age_s": int(round(age, 2)), "fresh_s": whole_s(max(FRESH_S, delay_s) - age) if newest else 0}
        return out
