"""Cards for big moments that the swing detector leaves untold, beside the cards it makes.

- A Mid Boss, measured from the second before it dies. A fight that began earlier can hide it: the points
  the other team won before the boss count against it there.
- A big fight with no objective: "<Team> Wins the Fight".
- A base defense: "<Team> Holds the Base", for a team nearly beaten that lost a building of its base and then
  killed the attackers.
- A comeback over several fights: "<Team> Comeback", or "Takes the Lead" once they are ahead.
- A Rejuvenator recap the detector held back, for a small change or right after another card. Every buff that
  ends after the end of lanes and before the game does gets its recap, unless seconds were missed meanwhile.

SwingDetector (swings.py) decides everything else and never sees these cards: they do not start its
cooldown and do not move the start of its fights, so they cannot cost a Walker or a Shrine its card. They
come only after the end of lanes, cooldown_s after the last card. A base defense and a late recap wait
recap_gap_s only, and nothing waits for them, except a late recap for a base defense. A big fight and a
comeback wait for a Rejuvenator buff or a rift under way, which has a card of its own.

Some of the detector's cards change, so that no change is told twice. A Rejuvenator recap counts from the
Mid Boss card aired during its buff. A rift's card is named after its team when that team came back or
takes the lead. A fight that would be named after a Mid Boss already told here counts
from that card, and a fight in which a base defense was told counts from the defense. And an objective's card
tells the fight just before it too, when that one went the same way without a card.
"""

from collections.abc import Callable
from dataclasses import replace

from deadlock_winprob.swings import (
    OBJECTIVES,
    Fight,
    Row,
    Swing,
    SwingConfig,
    SwingDetector,
    gained,
    percent,
    points,
    takes_lead,
    took_building,
)

KEPT_S = 300  # rows kept, more than any of these cards looks back
TOLD = "told by the Mid Boss card"
TOLD_DEFENSE = "told by the base defense card"
BASE = ("barrack_bosses", "shrines", "patrons")  # the buildings of a base, as features
DEFENSE_LATE_S = 30  # after the last death of a defense, its card says nothing new
LATE = ("small change", "cooldown", "pre-game edge")  # why the detector holds back a recap that airs later all the same


def chance(team: int, row: Row) -> float:
    return row["p_team0"] if team == 0 else 1 - row["p_team0"]


def favoured(swing: Swing) -> int:
    """The team that gained."""
    return 0 if swing.after >= swing.before else 1


def shown_gain(team: int, before: Row, after: Row) -> float:
    """Points the team gained, the smaller of the game's own and those the card shows with the pre-game edge."""
    return min(
        gained(team, before.get(name, before["p_team0"]), after.get(name, after["p_team0"]))
        for name in ("p_team0", "p_shown")
    )


def swing_over(rows: list[Row], trigger: str | None = None, team: int | None = None, lead: bool = False) -> Swing:
    return Swing.between(rows[0], rows[-1], trigger=trigger, team=team, lead=lead, rows=rows)


class CardDetector:
    """Feed runner rows like SwingDetector's; each call returns its swings and the added ones."""

    def __init__(self, config: SwingConfig, cause: Callable[[Swing], str]) -> None:
        self.config = config
        self.cause = cause
        self.detector = SwingDetector(config, cause)
        self.last_card_s: int | None = None  # the last card of any kind
        self.boss_card_s: int | None = None  # the last Mid Boss card added here
        self.defense: Swing | None = None  # the last base defense that got its card
        self.recap: Swing | None = None  # a Rejuvenator recap the detector held back, until it airs
        self.quiet_since_s: int | None = None  # the last card of any kind, a late recap too
        self.start_again()

    def start_again(self) -> None:
        """Nothing is measured across seconds that were not seen."""
        self.rows: list[Row] = []
        self.boss_s: int | None = None  # when the last Mid Boss died, while it has no card
        self.last_fight: Fight | None = None  # the last one that ended
        self.untold: Swing | None = None  # the last fight with no objective, until a card airs
        self.base_fell: list[tuple[int, int]] = []  # (second, team that lost it) of the buildings of a base
        # (second, team) of each death, as the heroes alive tell it and as the kills do.
        self.deaths: tuple[list[tuple[int, int]], list[tuple[int, int]]] = ([], [])

    def is_unseen(self, row: Row) -> bool:
        """Whether nothing can be measured up to this row: a hole, the end, or a second in which the odds move
        on their own because another player's rating became known. The detector starts again there too."""
        return "t_s" not in row or bool(self.rows and row.get("night_shift") != self.rows[-1].get("night_shift"))

    def feed(self, row: Row) -> list[Swing]:
        out, unseen = [], self.is_unseen(row)
        for swing in self.cards(row):
            if swing.trigger == "Rejuv push" and swing.held in LATE:
                out += self.given_up()
                self.recap = swing
            else:
                out.append(swing)
        if unseen:
            return [*out, *self.given_up()]
        if any(s.on_air for s in out):
            self.quiet_since_s = row["t_s"]
        elif self.recap_can_air(row):
            recap, self.recap = self.recap, None
            rows = [*recap.rows, *(r for r in self.rows if r["t_s"] > recap.end_s)]
            out.append(replace(swing_over(rows, recap.trigger, recap.team), extra=True))
            self.quiet_since_s = row["t_s"]
        return out

    def given_up(self) -> list[Swing]:
        """The recap still waiting when the game ends, seconds were missed or the next one comes, for the panel."""
        recap, self.recap = self.recap, None
        return [] if recap is None else [recap]

    def recap_can_air(self, row: Row) -> bool:
        """A Rejuvenator buff always gets its recap: one the detector held back airs as soon as no other card
        aired for recap_gap_s and none is about to. It makes no other card wait."""
        if self.recap is None:
            return False
        fight, rift = self.detector.fight, self.detector.rift
        if fight is not None and fight.building is not None:
            return False
        if rift is not None and not rift.early:
            return False
        return self.quiet(row)

    def quiet(self, row: Row) -> bool:
        """Whether no card aired for recap_gap_s."""
        return self.quiet_since_s is None or row["t_s"] - self.quiet_since_s >= self.config.recap_gap_s

    def cards(self, row: Row) -> list[Swing]:
        if self.is_unseen(row):
            self.start_again()
        if "t_s" not in row:
            return self.detector.feed(row)
        fight, last_on_air_s = self.detector.fight, self.detector.last_on_air_s
        swings = self.detector.feed(row)
        fight_over = fight is not None and self.detector.fight is not fight
        self.rows = [*self.rows, row][-KEPT_S:]
        self.watch_mid_boss(row)
        self.watch_bases(row)
        out = [self.told_once(swing, row) for swing in swings]
        if any(swing.on_air and not kept.on_air for swing, kept in zip(swings, out)):
            self.detector.last_on_air_s = last_on_air_s  # no card went out, so none has to wait for it
        if fight_over and (rest := self.rest_of(fight, swings)) is not None:
            out.append(rest)
        on_air = [s for s in out if s.on_air]
        if self.detector.lanes_done and all(s.extra for s in on_air):
            if fight_over:
                self.last_fight = fight
            if (card := self.added_card(out, row, fight_over)) is not None:
                told = "Mid Boss" if card.trigger == "Mid Boss" else None  # not listed a second time as held
                kept = [replace(s, on_air=False, held="cooldown") if s.on_air else s for s in out if s.trigger != told]
                return [*kept, card]
        for swing in on_air:
            self.aired(swing, row)
        for swing in out:
            if swing.held == "no objective":
                self.untold = swing
        return out

    def told_once(self, swing: Swing, row: Row) -> Swing:
        """The detector's swing without what another card has told."""
        if swing.on_air:
            swing = self.without_repeats(self.more_than_a_rift(swing, row))
        return self.since_told(self.since_defense(swing))

    def added_card(self, swings: list[Swing], row: Row, fight_over: bool) -> Swing | None:
        """The card this second gets when the detector has none for it."""
        wait_over = self.last_card_s == row["t_s"] - self.config.cooldown_s and not self.moving(row)
        card = self.mid_boss_card(row) or self.base_defense(row)
        if card is None and (fight_over or wait_over):
            card = self.comeback(row) or self.big_fight(swings, row)
        if card is None:
            return None
        card = self.since_told(card)
        self.aired(card, row)
        if card.trigger == "Mid Boss":
            self.boss_card_s = row["t_s"]
        return card

    def names_mid_boss(self, swing: Swing) -> bool:
        return swing.trigger == "Mid Boss" or (
            swing.trigger is None and not swing.lead and self.cause(swing) == "Mid Boss"
        )

    def aired(self, swing: Swing, row: Row) -> None:
        self.untold = None
        if swing is self.defense:
            return  # nothing waits for it: what comes next counts from it
        self.last_card_s = row["t_s"]
        if self.names_mid_boss(swing):
            self.boss_s = None
            self.detector.recaps_from(row)

    def since(self, t_s: int) -> list[Row] | None:
        """Every row from second t_s on, or None if it is no longer kept."""
        rows = [r for r in self.rows if r["t_s"] >= t_s]
        return rows if rows and rows[0]["t_s"] == t_s else None

    # What changes in the detector's own cards

    def without_repeats(self, swing: Swing) -> Swing:
        """A fight named after a Mid Boss that has its card counts from that card: what is left airs if it
        names an objective of its own or its team takes the lead."""
        told_s = self.boss_card_s
        if told_s is None or swing.start_s > told_s or not self.names_mid_boss(swing):
            return self.with_untold_fight(swing)
        rest = swing_over([r for r in swing.rows if r["t_s"] >= told_s])
        if self.held_gain(favoured(rest), rest.before_row) < self.config.threshold_pts:
            return replace(rest, on_air=False, held=TOLD)
        if self.cause(rest) in OBJECTIVES and not self.names_mid_boss(rest):
            return rest
        if takes_lead(rest.before_row, rest.after_row, self.config.lead_pts):
            return replace(rest, lead=True)
        return replace(rest, on_air=False, held="no objective")

    def more_than_a_rift(self, swing: Swing, row: Row) -> Swing:
        """A rift is worth few points: when the team that took it climbed back or takes the lead, that is the news."""
        if swing.trigger != "Rift":
            return swing
        team = favoured(swing)
        if (card := self.climbed_back(team, row)) is not None:
            return card
        if takes_lead(swing.before_row, row, self.config.lead_pts):
            return replace(swing, trigger=None, team=None, lead=True)
        return swing

    def since_defense(self, swing: Swing) -> Swing:
        """A fight that began before a base defense was told counts from that card. What is left takes the lead,
        is a big fight or stays on the panel. An objective's card is never lost (see since_told)."""
        told = self.defense
        if told is None or swing.start_s > told.end_s or swing.trigger is not None or (swing.on_air and not swing.lead):
            return swing
        if not swing.on_air and swing.held != "no objective":
            return swing
        rest = swing_over([r for r in swing.rows if r["t_s"] >= told.end_s])
        gain = self.held_gain(favoured(rest), rest.before_row)
        if gain >= self.config.lead_pts and takes_lead(rest.before_row, rest.after_row, self.config.lead_pts):
            return replace(rest, on_air=swing.on_air, held=swing.held, lead=True)
        return replace(rest, on_air=False, held="no objective" if gain >= self.config.threshold_pts else TOLD_DEFENSE)

    def since_told(self, swing: Swing) -> Swing:
        """A card never starts before what the last one said, or the two would contradict each other: one that
        began earlier shows what its team gained since then. It is not lost when little is left. A Rejuvenator recap
        sums up its buff whatever was told in it."""
        told_s = self.quiet_since_s
        if (
            not swing.on_air
            or told_s is None
            or swing.start_s > told_s
            or swing.trigger in ("End of lanes", "Rejuv push")
        ):
            return swing
        rest = swing_over([r for r in swing.rows if r["t_s"] >= told_s], swing.trigger, swing.team, swing.lead)
        if gained(favoured(swing), rest.before, rest.after) <= 0 or self.cause(rest) != self.cause(swing):
            return swing
        return swing if swing.lead and not takes_lead(rest.before_row, rest.after_row, self.config.lead_pts) else rest

    def rest_of(self, fight: Fight, swings: list[Swing]) -> Swing | None:
        """What a fight moved since a base defense told during it, when the detector has no swing for it: the
        points lost before the defense can hide those gained after it."""
        if self.defense is None or fight.base["t_s"] >= self.defense.end_s or any(s.trigger is None for s in swings):
            return None
        rows = self.since(self.defense.end_s)
        if rows is None:
            return None
        rest = replace(swing_over(rows), start_s=self.defense.end_s, on_air=False, held="no objective")
        rest = self.since_defense(rest)
        return rest if rest.held == "no objective" else None

    def with_untold_fight(self, swing: Swing) -> Swing:
        """A fight's card, from the start of the fight just before it if that one had no card and went the
        same way. It keeps its name, and its change never gets smaller."""
        untold = self.untold
        if (
            swing.trigger is not None
            or untold is None
            or not 0 <= swing.start_s - untold.end_s <= self.config.untold_fight_s
        ):
            return swing
        rows, team = self.since(untold.start_s - 1), favoured(swing)
        if rows is None or shown_gain(team, rows[0], rows[-1]) < shown_gain(team, swing.before_row, swing.after_row):
            return swing
        longer = swing_over(rows, None, swing.team, swing.lead)
        return longer if swing.lead or self.cause(longer) == self.cause(swing) else swing

    # The added cards

    def last_told_s(self) -> int | None:
        """When the last card aired, one of a base defense too."""
        return max((s for s in (self.last_card_s, self.defense and self.defense.end_s) if s is not None), default=None)

    def free(self, row: Row) -> bool:
        """Whether cooldown_s passed since the last card other than a base defense or a late recap."""
        return self.last_card_s is None or row["t_s"] - self.last_card_s >= self.config.cooldown_s

    def held_gain(self, team: int, before: Row) -> float:
        """Points gained since `before`, the smallest of the last hold_s seconds."""
        return min(shown_gain(team, before, r) for r in self.rows[-self.config.hold_s :])

    def watch_mid_boss(self, row: Row) -> None:
        if len(self.rows) < 2:
            return
        before = self.rows[-2]
        if any(
            row["features"][f"mid_boss_kills_{team}"] > before["features"][f"mid_boss_kills_{team}"] for team in (0, 1)
        ):
            self.boss_s = row["t_s"]

    def mid_boss_card(self, row: Row) -> Swing | None:
        """The card of the last Mid Boss, for the team holding it once its Rejuvenators are picked up: at
        threshold_pts at once, at mid_boss_pts from mid_boss_small_s on. From then on the fight that won it can
        count too, from the team's lowest point in the mid_boss_fight_s before the kill. It waits while a
        Walker's or a Shrine's card is about to be decided, and while the fight has one of that team to tell:
        that card would show the same change again seconds later."""
        if self.boss_s is None:
            return None
        waited = row["t_s"] - self.boss_s
        if waited > self.config.mid_boss_card_s:
            self.boss_s = None
            return None
        fight, bosses = self.detector.fight, row.get("mid_bosses") or []
        team, rows = bosses[-1]["claimed_by"] if bosses else None, self.since(self.boss_s - 1)
        if team is None or rows is None or not self.free(row):
            return None
        if fight is not None and (
            fight.mid_boss_s is not None or fight.building is not None or took_building(team, fight.base, row)
        ):
            return None
        gain = self.held_gain(team, rows[0])
        if gain >= self.config.threshold_pts or (
            gain >= self.config.mid_boss_pts and waited >= self.config.mid_boss_small_s
        ):
            return swing_over(rows, "Mid Boss", team)
        if waited < self.config.mid_boss_small_s:
            return None
        rows = self.climb(team, self.boss_s - self.config.mid_boss_fight_s, self.last_told_s())
        if (
            rows is not None
            and rows[0]["t_s"] < self.boss_s
            and self.held_gain(team, rows[0]) >= self.config.threshold_pts
        ):
            return swing_over(rows, "Mid Boss", team)
        return None

    def watch_bases(self, row: Row) -> None:
        if len(self.rows) < 2:
            return
        now, before = row["features"], self.rows[-2]["features"]
        for team in (0, 1):
            if any(now[f"{name}_{1 - team}"] > before[f"{name}_{1 - team}"] for name in BASE):
                self.base_fell.append((row["t_s"], team))
            fallen = before[f"heroes_alive_{team}"] - now[f"heroes_alive_{team}"]
            killed = (now["kill_diff"] - before["kill_diff"]) * (1 if team == 1 else -1)
            for seen, died in zip(self.deaths, (fallen, killed)):
                seen += [(row["t_s"], team)] * died

    def died(self, team: int, from_s: int) -> list[int]:
        """The seconds in which heroes of the team died since from_s. A respawn in the same second hides a
        death from the heroes alive, and the two can change some seconds apart: the fuller list counts."""
        return max(([t_s for t_s, who in seen if who == team and t_s >= from_s] for seen in self.deaths), key=len)

    def base_defense(self, row: Row) -> Swing | None:
        """The card of a team that lost a building of its base and then killed the attackers, once nobody
        died for defense_settle_s. It waits recap_gap_s after any other card, and makes none wait. Several
        buildings can fall meanwhile: the defense starts at the first one it can be counted from."""
        last_s = max((seen[-1][0] for seen in self.deaths if seen), default=None)
        waited = 0 if last_s is None else row["t_s"] - last_s
        if last_s is None or not self.config.defense_settle_s <= waited <= DEFENSE_LATE_S or not self.quiet(row):
            return None
        for fell_s, team in self.base_fell:
            if self.defense is not None and fell_s <= self.defense.end_s:
                continue
            killed, lost = self.died(1 - team, max(fell_s, last_s - self.config.defense_s)), self.died(team, fell_s)
            if len(killed) < self.config.defense_kills or len(killed) - len(lost) < self.config.defense_margin:
                continue
            if killed[0] - fell_s > self.config.defense_start_s:
                continue
            rows = self.climb(team, fell_s - 1, self.quiet_since_s)
            if (
                rows is None
                or percent(chance(team, rows[0])) > self.config.defense_below
                or self.held_gain(team, rows[0]) < self.config.defense_pts
            ):
                continue
            lead = takes_lead(rows[0], row, self.config.lead_pts)
            self.defense = swing_over(rows, None if lead else "Holds the base", team, lead)
            return self.defense
        return None

    def moving(self, row: Row) -> bool:
        """Whether the fight going on has moved the odds enough for a card of its own."""
        fight = self.detector.fight
        return fight is not None and abs(points(fight.base["p_team0"], row["p_team0"])) >= self.config.threshold_pts

    def in_recap(self) -> bool:
        """Whether a Rejuvenator buff or a rift is under way: its own card will tell what happens."""
        return bool(self.detector.pushes) or self.detector.rift is not None

    def big_fight(self, swings: list[Swing], row: Row) -> Swing | None:
        """The card of a fight that just ended without one, if it moved the odds by big_fight_pts and its
        team killed big_fight_kills heroes in it. One player caught alone is no fight won."""
        if self.in_recap() or not self.free(row):
            return None
        for swing in swings:
            if swing.held == "no objective" and swing.lead:  # since a base defense
                return replace(swing, on_air=True, held=None)
            team = favoured(swing)
            if (
                swing.held != "no objective"
                or shown_gain(team, swing.before_row, swing.after_row) < self.config.big_fight_pts
            ):
                continue
            if len(self.died(1 - team, swing.start_s)) >= self.config.big_fight_kills:
                return replace(swing, on_air=True, held=None, trigger="Wins the fight", team=team)
        return None

    def comeback(self, row: Row) -> Swing | None:
        """The card of a team that climbed back, at the end of a fight it gained in, or once
        cooldown_s has passed since the last card if that fight ended too soon after it."""
        if self.last_fight is None or self.in_recap() or not self.free(row):
            return None
        for team in (0, 1):
            if gained(team, self.last_fight.base["p_team0"], row["p_team0"]) <= 0:
                continue
            if (card := self.climbed_back(team, row)) is not None:
                return card
        return None

    def climbed_back(self, team: int, row: Row) -> Swing | None:
        """The team's climb since its lowest point, if it was behind and gained enough for a comeback."""
        rows = self.climb(team, row["t_s"] - self.config.comeback_back_s, self.last_told_s())
        if rows is None or percent(chance(team, rows[0])) >= self.config.comeback_below:
            return None
        if self.held_gain(team, rows[0]) < self.config.comeback_pts:
            return None
        lead = takes_lead(rows[0], row, self.config.lead_pts)
        return swing_over(rows, None if lead else "Comeback", team, lead)

    def climb(self, team: int, from_s: int, told_s: int | None) -> list[Row] | None:
        """The seconds since the team's lowest point from from_s on, or from the card of told_s if it came
        later. That low must have held for hold_s seconds, so a drop of a second or two is not one, or be
        what that card said."""
        from_s = max(from_s, told_s or 0)
        rows = [r for r in self.rows if r["t_s"] >= from_s]
        low = (chance(team, rows[0]), 0) if from_s == told_s else None
        for i in range(len(rows) - self.config.hold_s + 1):
            level, at = max((chance(team, rows[j]), j) for j in range(i, i + self.config.hold_s))
            if low is None or level <= low[0]:
                low = level, at
        return None if low is None else rows[low[1] :]


def detect_cards(rows: list[Row], config: SwingConfig, cause: Callable[[Swing], str]) -> list[Swing]:
    detector = CardDetector(config, cause)
    return [swing for row in rows for swing in detector.feed(row)]
