"""Swings: fights on the live feed that moved the win probability, one per fight.

A fight starts at the first second with a kill, a hero death, a destroyed building, or a Mid Boss
kill or claim, and ends once quiet_s seconds pass with none. Then it is a swing if Team0's
probability moved at least threshold_pts since the second before the fight, and stayed that far
out, the same way, for the last hold_s seconds. A slow drift with no fight is never a swing.
"""

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "config" / "swings.toml"

# Feature changes that make a second part of a fight: kills, deaths, buildings and the Mid Boss.
EVENT_FEATURES = (
    "kill_diff",
    *(f"{name}_{team}" for name in ("guardians", "walkers", "barrack_bosses", "shrines", "patrons") for team in (0, 1)),
    *(f"mid_boss_{kind}_{team}" for kind in ("kills", "claims") for team in (0, 1)),
)


@dataclass(frozen=True)
class SwingConfig:
    threshold_pts: float
    hold_s: int
    quiet_s: int
    cooldown_s: int
    first_card_s: int


def load_config(path: Path = DEFAULT_CONFIG) -> SwingConfig:
    with path.open("rb") as f:
        return SwingConfig(**tomllib.load(f))


@dataclass(frozen=True)
class Swing:
    start_s: int  # first event of the fight
    end_s: int  # when the card goes out
    before: float  # P(Team0 wins) the second before the fight
    after: float  # P(Team0 wins) at end_s
    on_air: bool
    held: str | None = None  # why it stays off the overlay: "early" or "cooldown"
    before_row: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)
    after_row: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)


def is_event(previous: dict[str, Any], current: dict[str, Any]) -> bool:
    """Whether a second holds part of a fight, from the feature rows of that second and the one before."""
    if any(current[name] != previous[name] for name in EVENT_FEATURES):
        return True
    return current["heroes_alive_0"] < previous["heroes_alive_0"] or current["heroes_alive_1"] < previous["heroes_alive_1"]


def points(before: float, after: float) -> float:
    """Change in percentage points, rounded so that float noise never decides a threshold."""
    return round(100 * (after - before), 9)


class SwingDetector:
    """Feed runner rows one at a time, in order; each call returns the swings that end there."""

    def __init__(self, config: SwingConfig) -> None:
        self.config = config
        self.previous: dict[str, Any] | None = None
        self.recent: list[dict[str, Any]] = []  # the last hold_s rows
        self.fight: dict[str, Any] | None = None
        self.last_on_air_s: int | None = None

    def feed(self, row: dict[str, Any]) -> list[Swing]:
        if "t_s" not in row:
            # A gap or the end: a fight cannot be measured across seconds that were not seen.
            self.previous, self.recent, self.fight = None, [], None
            return []
        t_s = row["t_s"]
        self.recent = [*self.recent, row][-self.config.hold_s :]
        previous, self.previous = self.previous, row
        if previous is not None and is_event(previous["features"], row["features"]):
            if self.fight is None:
                self.fight = {"start_s": t_s, "before_row": previous, "last_s": t_s}
            self.fight["last_s"] = t_s
            return []
        if self.fight is None or t_s < self.fight["last_s"] + self.config.quiet_s:
            return []
        fight, self.fight = self.fight, None
        return [swing] if (swing := self.swing_of(fight, row)) else []

    def swing_of(self, fight: dict[str, Any], row: dict[str, Any]) -> Swing | None:
        before = fight["before_row"]["p_team0"]
        change = points(before, row["p_team0"])
        if abs(change) < self.config.threshold_pts or len(self.recent) < self.config.hold_s:
            return None
        for r in self.recent:
            held = points(before, r["p_team0"])
            if abs(held) < self.config.threshold_pts or (held > 0) != (change > 0):
                return None
        held_reason = None
        if fight["start_s"] < self.config.first_card_s:
            held_reason = "early"
        elif self.last_on_air_s is not None and row["t_s"] - self.last_on_air_s < self.config.cooldown_s:
            held_reason = "cooldown"
        else:
            self.last_on_air_s = row["t_s"]
        return Swing(
            start_s=fight["start_s"],
            end_s=row["t_s"],
            before=before,
            after=row["p_team0"],
            on_air=held_reason is None,
            held=held_reason,
            before_row=fight["before_row"],
            after_row=row,
        )


def detect_swings(rows: list[dict[str, Any]], config: SwingConfig) -> list[Swing]:
    detector = SwingDetector(config)
    return [swing for row in rows for swing in detector.feed(row)]
