"""From which second of the game a card may show, on a stream that runs behind the feed.

A card is decided some seconds after what it tells, once it is known what comes next: objective_settle_s after a
Walker, a Shrine or a rift, quiet_s after the last event of a fight. With a stream delay those seconds are over
before the viewers see them. When nothing more happened, the card may then show soon after the last event, once
the viewers have seen what it tells: its % too. The other cards show in the second they are decided in. This changes
no card and no %."""

from deadlock_winprob.swings import Row, Swing, SwingConfig, is_event, percent

# The cards that show in the second they are decided in.
AS_DECIDED = ("Patron", "Mid Boss", "Rejuv push", "End of lanes", "Holds the base")


class CardTiming:
    """Feed it every row that the detector gets, before asking for the cards of that row."""

    def __init__(self, config: SwingConfig) -> None:
        self.config = config
        self.previous: Row | None = None
        self.last_event_s = 0
        self.building_s: int | None = None  # when the last Walker or Shrine fell
        self.rift_s: int | None = None  # when the last rift was secured
        self.added_s = 0  # when a card's kills or souls last changed at once
        self.shown: dict[int, int] = {}  # second -> the % shown for Team0

    def add(self, row: Row) -> None:
        previous, self.previous = self.previous, row if "t_s" in row else None
        if self.previous is not None:
            self.shown[row["t_s"]] = percent(row["p_team0"])
        if previous is None or self.previous is None:
            return  # nothing is known of the seconds between the two
        was, now = previous["features"], row["features"]
        if is_event(was, now):
            self.last_event_s = row["t_s"]
        if any(now[f"{name}_{team}"] > was[f"{name}_{team}"] for name in ("walkers", "shrines") for team in (0, 1)):
            self.building_s = row["t_s"]
        if any(rift["secured_s"] == row["t_s"] for rift in row.get("rifts") or []):
            self.rift_s = row["t_s"]
        if kills_and_urns(row) != kills_and_urns(previous):
            self.added_s = row["t_s"]

    def ready_s(self, swing: Swing, cause: str) -> int:
        """The first second the card may show in: never before what it can tell, nor after it is decided."""
        end_s = swing.end_s
        if cause in AS_DECIDED:
            return end_s
        fell = [s for s in (self.building_s, self.rift_s) if s is not None]
        if end_s - self.config.objective_settle_s in fell:
            wait_s = self.config.objective_ready_s
        elif end_s - self.config.quiet_s == self.last_event_s:
            wait_s = self.config.fight_ready_s
        else:
            return end_s
        told = [s + self.config.objective_ready_s for s in (*fell, self.added_s)]
        return min(end_s, max(self.last_event_s + wait_s, *told, self.percent_seen_s(end_s)))

    def percent_seen_s(self, end_s: int) -> int:
        """Since when the % has been about the one of end_s, and the team it puts ahead was ahead."""
        last = self.shown[end_s]
        seen_s = end_s
        while (shown := self.shown.get(seen_s - 1)) is not None:
            if abs(shown - last) > self.config.ready_pts or last > 50 >= shown or last < 50 <= shown:
                break
            seen_s -= 1
        return seen_s


def kills_and_urns(row: Row) -> tuple[list[int], int]:
    """Each team's kills, and how many Soul Urns were returned."""
    kills = row.get("totals", {}).get("kills", [])
    return kills, sum(urn["returned_s"] is not None for urn in row.get("urns") or [])
