"""What really happened to each card, for the panel: the overlay page only receives, it reports nothing."""

import math
from collections.abc import Set
from dataclasses import dataclass
from typing import Any

FRESH_S = 60  # a waiting card is offered as new for this long, or until the stream delay runs out
FADE_S = 0.5  # between two cards on the overlay page, while the first one leaves


def whole_s(seconds: float) -> int:
    return max(0, math.ceil(round(seconds, 2)))


@dataclass
class Shown:
    """A card on its way to the screen, or on it."""

    card_id: str
    patron: bool
    pages: Set[Any]  # the overlay pages that got it
    start: float = 0.0
    end: float = 0.0


class CardLog:
    """The overlay page shows its cards one after the other, each for card_s seconds, except that a
    Patron makes the card on screen leave and comes before the cards that wait. This keeps the same
    times, so a card is called on air only while it is on screen. A page that was reloaded is a new
    page: it has none of the cards of the old one."""

    def __init__(self, card_s: float) -> None:
        self.card_s = card_s
        self.settled: dict[str, dict[str, Any]] = {}  # card id -> held, dropped, not sent, not shown or aired
        self.screen: list[Shown] = []  # in the order of the page
        self.on_air: dict[str, int | None] = {}  # the card on screen now -> the game time it came on
        self.free_at = 0.0  # when the overlay page can show another card

    def settle(self, card_id: str, state: str, **more: Any) -> None:
        self.settled[card_id] = {"state": state, **more}

    def released(self, card_id: str, now: float, pages: Set[Any], patron: bool = False) -> None:
        """The card went to these overlay pages."""
        coming = [Shown(card_id, patron, frozenset(pages))]
        if patron:
            for card in [card for card in self.screen if not card.patron]:
                if card.start <= now:  # on screen
                    card.end = now
                    self.free_at = card.end + FADE_S
                else:
                    self.free_at = min(self.free_at, card.start)
                    self.screen.remove(card)
                    coming.append(card)
        for card in coming:
            card.start = max(now, self.free_at)
            card.end = card.start + self.card_s
            self.free_at = card.end + FADE_S
            self.screen.append(card)

    def update(self, now: float, pages: Set[Any], instead: str | None, game_s: int | None) -> None:
        """Move the cards on. pages: the overlay pages open now. instead: what they show in place of cards."""
        for card in list(self.screen):
            card_id = card.card_id
            closed = card.pages.isdisjoint(pages)
            hidden = "no overlay" if closed else instead
            if card_id not in self.on_air:
                if hidden:
                    self.screen.remove(card)
                    self.settle(card_id, "not shown", why=hidden)
                    self.free_at = min(self.free_at, card.start)  # it takes no time on the page
                    continue
                if now < card.start:
                    continue
                self.on_air[card_id] = game_s
            if hidden or now >= card.end:
                self.screen.remove(card)
                self.settle(card_id, "aired", game_s=self.on_air.pop(card_id))
                if hidden:
                    self.free_at = now

    def states(
        self, now: float, leaving: dict[str, float], waiting: dict[str, tuple[float, float]]
    ) -> dict[str, dict[str, Any]]:
        """Every card's state. leaving: card id -> when its delay is over; waiting: card id -> when its
        swing came and when its delay is over, for the cards that wait for a click, oldest first."""
        out = dict(self.settled)
        for card_id, at in leaving.items():
            out[card_id] = {"state": "queued", "in_s": whole_s(at - now)}
        for card in self.screen:
            out[card.card_id] = (
                {"state": "on air"}
                if card.card_id in self.on_air
                else {"state": "queued", "in_s": whole_s(card.start - now)}
            )
        for card_id, (came_at, over_at) in waiting.items():
            newest = card_id == list(waiting)[-1]
            out[card_id] = {
                "state": "waiting",
                "age_s": int(round(now - came_at, 2)),
                "fresh_s": whole_s(max(came_at + FRESH_S, over_at) - now) if newest else 0,
            }
        return out
