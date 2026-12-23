"""Cards for big moments that the swing detector leaves untold, beside the cards it makes.

- A Mid Boss, measured from the second before it dies. A fight that began earlier can hide it: the points
  the other team won before the boss count against it there.
- A big fight with no objective: "<Team> Wins the Fight".
- A comeback over several fights: "<Team> Comeback", or "Takes the Lead" once they are ahead.

SwingDetector (swings.py) decides everything else and never sees these cards: they do not start its
cooldown and do not move the start of its fights, so they cannot cost a Walker or a Shrine its card. They
wait cooldown_s after any card, and come only after the end of lanes. The last two wait for a Rejuvenator
buff or a rift under way, which has a card of its own.

Two of the detector's cards change. A Mid Boss's own card is held back when this one came before it, and a
Rejuvenator recap counts from the Mid Boss card aired during its buff, so that no change is told twice.
And an objective's card tells the fight just before it too, when that one went the same way without a card.
"""

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from deadlock_winprob.swings import Swing, SwingConfig, SwingDetector, gained, percent, pregame_outweighs, takes_lead

KEPT_S = 300  # rows kept, more than any of these cards looks back
TOLD = "told by the Mid Boss card"

Row = dict[str, Any]


def chance(team: int, row: Row) -> float:
    return row["p_team0"] if team == 0 else 1 - row["p_team0"]


def favoured(swing: Swing) -> int:
    """The team that gained."""
    return 0 if swing.after >= swing.before else 1


def shown_gain(team: int, before: Row, after: Row) -> float:
    """Points the team gained, the smaller of the game's own and those the card shows with the pre-game edge."""
    return min(gained(team, before.get(name, before["p_team0"]), after.get(name, after["p_team0"])) for name in ("p_team0", "p_shown"))


def took_building(team: int, before: Row, after: Row) -> bool:
    return any(after["features"][f"{name}_{team}"] > before["features"][f"{name}_{team}"] for name in ("walkers", "shrines"))


def between(rows: list[Row], trigger: str | None, team: int | None, lead: bool = False) -> Swing:
    before, after = rows[0], rows[-1]
    return Swing(
        start_s=before["t_s"] + 1,
        end_s=after["t_s"],
        before=before["p_team0"],
        after=after["p_team0"],
        trigger=trigger,
        team=team,
        lead=lead,
        before_row=before,
        after_row=after,
        rows=rows,
    )


class CardDetector:
    """Feed runner rows like SwingDetector's; each call returns its swings and the added ones."""

    def __init__(self, config: SwingConfig, cause: Callable[[Swing], str]) -> None:
        self.config = config
        self.cause = cause
        self.detector = SwingDetector(config, cause)
        self.last_card_s: int | None = None  # the last card added here
        self.start_again()

    def start_again(self) -> None:
        """Nothing is measured across seconds that were not seen."""
        self.rows: list[Row] = []
        self.boss_s: int | None = None  # the second before a Mid Boss died, while it has no card
        self.boss_card: tuple[int, bool] | None = None  # when the last Mid Boss card aired, and if it was added here
        self.untold: Swing | None = None  # the last fight with no objective, until a card airs

    def feed(self, row: Row) -> list[Swing]:
        if "t_s" not in row:
            self.start_again()
            return self.detector.feed(row)
        if self.rows and row.get("night_shift") != self.rows[-1].get("night_shift"):
            self.start_again()  # as the detector does: the odds move on their own in this second
        fight, last_on_air_s = self.detector.fight, self.detector.last_on_air_s
        swings = self.detector.feed(row)
        self.rows = [*self.rows, row][-KEPT_S:]
        self.watch_mid_boss(row)
        out = []
        for swing in swings:
            kept = self.without_repeats(swing) if swing.on_air else swing
            if swing.on_air and not kept.on_air:
                self.detector.last_on_air_s = last_on_air_s  # no card went out, so none has to wait for it
            out.append(kept)
        for swing in out:
            if swing.on_air:
                self.aired(swing, added=False)
        if self.detector.lanes_done and not any(s.on_air for s in out):
            fight_over = fight is not None and self.detector.fight is not fight
            card = self.mid_boss_card(row) or (self.fight_card(out, row) if fight_over else None)
            if card is not None:
                self.last_card_s = row["t_s"]
                self.aired(card, added=True)
                told = "Mid Boss" if card.trigger == "Mid Boss" else None  # not listed a second time as held
                return [*(s for s in out if s.trigger != told), card]
        for swing in out:
            if swing.held == "no objective":
                self.untold = swing
        return out

    def names_mid_boss(self, swing: Swing) -> bool:
        return swing.trigger == "Mid Boss" or (swing.trigger is None and not swing.lead and self.cause(swing) == "Mid Boss")

    def aired(self, swing: Swing, added: bool) -> None:
        self.untold = None
        if self.names_mid_boss(swing):
            self.boss_s, self.boss_card = None, (swing.end_s, added)

    def since(self, t_s: int) -> list[Row] | None:
        """Every row from second t_s on, or None if it is no longer kept."""
        rows = [r for r in self.rows if r["t_s"] >= t_s]
        return rows if rows and rows[0]["t_s"] == t_s else None

    # What changes in the detector's own cards

    def without_repeats(self, swing: Swing) -> Swing:
        if self.boss_card is not None and swing.start_s <= self.boss_card[0]:
            card_s, added = self.boss_card
            if added and self.names_mid_boss(swing):
                return replace(swing, on_air=False, held=TOLD)
            if swing.trigger == "Rejuv push":
                recap = between([r for r in swing.rows if r["t_s"] >= card_s], swing.trigger, swing.team)
                small = abs(gained(0, recap.before, recap.after)) < self.config.threshold_pts
                return replace(swing, on_air=False, held=TOLD) if small else recap
        return self.with_untold_fight(swing)

    def with_untold_fight(self, swing: Swing) -> Swing:
        """A fight's card, from the start of the fight just before it if that one had no card and went the
        same way. It keeps its name."""
        untold = self.untold
        if swing.trigger is not None or untold is None or favoured(untold) != favoured(swing):
            return swing
        rows = self.since(untold.start_s - 1)
        if rows is None or not 0 <= swing.start_s - untold.end_s <= self.config.untold_fight_s:
            return swing
        longer = between(rows, None, swing.team, swing.lead)
        return longer if swing.lead or self.cause(longer) == self.cause(swing) else swing

    # The added cards

    def free(self, row: Row) -> bool:
        """Whether cooldown_s passed since the last card of any kind."""
        last = max((s for s in (self.detector.last_on_air_s, self.last_card_s) if s is not None), default=None)
        return last is None or row["t_s"] - last >= self.config.cooldown_s

    def held_gain(self, team: int, before: Row) -> float:
        """Points gained since `before`, the smallest of the last hold_s seconds."""
        return min(shown_gain(team, before, r) for r in self.rows[-self.config.hold_s :])

    def watch_mid_boss(self, row: Row) -> None:
        if len(self.rows) < 2:
            return
        before = self.rows[-2]
        if any(row["features"][f"mid_boss_kills_{team}"] > before["features"][f"mid_boss_kills_{team}"] for team in (0, 1)):
            self.boss_s = before["t_s"]

    def mid_boss_card(self, row: Row) -> Swing | None:
        """The card of the last Mid Boss, for the team holding it once its Rejuvenators are picked up: at
        threshold_pts at once, at mid_boss_pts from mid_boss_small_s on. While the fight has a Walker or
        a Shrine of that team to tell, it waits: that card would show the same change again seconds later."""
        if self.boss_s is None:
            return None
        waited = row["t_s"] - self.boss_s
        if waited > self.config.mid_boss_card_s:
            self.boss_s = None
            return None
        fight, bosses = self.detector.fight, row.get("mid_bosses") or []
        team, rows = bosses[-1]["claimed_by"] if bosses else None, self.since(self.boss_s)
        if team is None or rows is None or not self.free(row):
            return None
        if fight is not None and (fight["mid_boss_s"] is not None or fight["walker"] is not None or took_building(team, fight["base"], row)):
            return None
        points = self.held_gain(team, rows[0])
        if points >= self.config.threshold_pts or (points >= self.config.mid_boss_pts and waited >= self.config.mid_boss_small_s):
            return between(rows, "Mid Boss", team)
        return None

    def fight_card(self, swings: list[Swing], row: Row) -> Swing | None:
        """The card of a fight that just ended without one: a comeback, or a big fight."""
        if self.detector.pushes or self.detector.rift is not None or not self.free(row):
            return None
        for team in (0, 1):
            if (card := self.comeback(team, row)) is not None:
                return card
        for swing in swings:
            if swing.held == "no objective" and shown_gain(favoured(swing), swing.before_row, swing.after_row) >= self.config.big_fight_pts:
                return replace(swing, on_air=True, held=None, trigger="Wins the fight", team=favoured(swing))
        return None

    def comeback(self, team: int, row: Row) -> Swing | None:
        """The climb of a team since its lowest point after the last card. That low must have held for
        hold_s seconds, so a drop of a second or two is not one."""
        last = max((s for s in (self.detector.last_on_air_s, self.last_card_s) if s is not None), default=0)
        from_s = max(last, row["t_s"] - self.config.comeback_back_s)
        rows = [r for r in self.rows if r["t_s"] >= from_s]
        low = None
        for i in range(len(rows) - self.config.hold_s + 1):
            level, at = max((chance(team, rows[j]), j) for j in range(i, i + self.config.hold_s))
            if low is None or level <= low[0]:
                low = level, at
        if low is None:
            return None
        rows = rows[low[1] :]
        if percent(chance(team, rows[0])) >= self.config.comeback_below or self.held_gain(team, rows[0]) < self.config.comeback_pts:
            return None
        if takes_lead(rows[0], row, self.config.lead_pts):
            return between(rows, None, team, lead=True)
        return between(rows, "Comeback", team)


def detect_cards(rows: list[Row], config: SwingConfig, cause: Callable[[Swing], str]) -> list[Swing]:
    detector = CardDetector(config, cause)
    return [swing for row in rows for swing in detector.feed(row)]
