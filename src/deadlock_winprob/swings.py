"""Swings: moments on the live feed that moved the win probability.

A fight starts at the first second with a kill, a hero death, a destroyed building, or a Mid Boss
kill or claim, and ends once quiet_s seconds pass with none. Its baseline is the second before it.

- When the fight ends, it makes one swing if the probability moved at least threshold_pts since the
  baseline and stayed that far out, the same way, for the last hold_s seconds. A fight that lasts
  max_fight_s is closed there by the same rule, and what follows is a new fight from that second.
- A Mid Boss makes its own swing once its claim is settled: all three Rejuvenators picked up, or
  mid_boss_settle_s after the kill, so a steal is never credited to the killer. It moves the
  baseline to its own second.
- A Walker, a Shrine or a rift makes its swing objective_settle_s after it falls if it can air then,
  and moves the baseline there (see early_swing).
- A Patron makes its own swing in the second it falls, whatever the change. It always goes on air: none
  of the rules below holds it. It too moves the baseline to its own second.

A slow drift with no fight is never a swing.

Three recaps are made whatever the change: the end of the laning phase in the second it ends, a
Rejuvenator buff when it ends, once the fight going on is over, and a rift once a team secures it (see
rift_swing). The rest of a fight going on at the end of lanes is measured from that card.

Not every swing goes on air; the others stay on the caster panel with the reason (see held). Nothing
airs before the end of lanes, what starts during a Rejuvenator buff waits for its recap unless its
card names a Walker or a Shrine, two cards are at least cooldown_s apart, except after End of lanes, a
fight airs only if its card names an objective or its team takes the lead (see takes_lead), and a rift
or Rejuvenator recap only if it moved the probability by threshold_pts, a rift for the team that took
it. End of lanes has no minimum. big_moments.py adds cards beside these, and airs the Rejuvenator recaps held here.
"""

import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from deadlock_winprob.files import ROOT

Row = dict[str, Any]  # a row of live_runner.run
DEFAULT_CONFIG = ROOT / "config" / "swings.toml"

# Building feature -> the cause it counts as.
BUILDING_CAUSES = {
    "guardians": "Guardian",
    "walkers": "Walker",
    "barrack_bosses": "Base Guardians",
    "shrines": "Shrine",
    "patrons": "Patron",
}
OBJECTIVES = {*BUILDING_CAUSES.values(), "Mid Boss"}  # the causes a fight's card can air with
DURING_BUFF = {"Walker", "Shrine"}  # the causes a fight's card can air with while a Rejuvenator buff runs
REJUVENATORS = 3

# Feature changes that make a second part of a fight: kills, deaths, buildings and the Mid Boss.
EVENT_FEATURES = (
    "kill_diff",
    *(f"{name}_{team}" for name in BUILDING_CAUSES for team in (0, 1)),
    *(f"mid_boss_{kind}_{team}" for kind in ("kills", "claims") for team in (0, 1)),
)


@dataclass(frozen=True)
class SwingConfig:
    threshold_pts: float
    hold_s: int
    quiet_s: int
    cooldown_s: int
    max_fight_s: int
    mid_boss_settle_s: int
    lanes_end_guardians: int = 3
    lanes_end_floor_s: int = 360
    lanes_end_cap_s: int = 840
    lead_pts: float = 10
    objective_settle_s: int = 10
    # See card_timing.py.
    objective_ready_s: int = 3
    fight_ready_s: int = 5
    ready_pts: int = 1
    # The cards of big_moments.py.
    mid_boss_pts: float = 5
    mid_boss_small_s: int = 30
    mid_boss_fight_s: int = 60
    mid_boss_card_s: int = 45
    big_fight_pts: float = 12
    big_fight_kills: int = 2
    comeback_pts: float = 20
    comeback_below: int = 45
    comeback_back_s: int = 150
    untold_fight_s: int = 30
    recap_gap_s: int = 15
    defense_below: int = 25
    defense_kills: int = 3
    defense_margin: int = 2
    defense_pts: float = 3
    defense_start_s: int = 45
    defense_s: int = 60
    defense_settle_s: int = 10


def load_config(path: Path = DEFAULT_CONFIG) -> SwingConfig:
    with path.open("rb") as f:
        return SwingConfig(**tomllib.load(f))


@dataclass(frozen=True)
class Swing:
    start_s: int  # first second after the baseline
    end_s: int  # when the card goes out
    before: float  # P(Team0 wins) at the baseline
    after: float  # P(Team0 wins) at end_s
    on_air: bool = True
    held: str | None = None  # why it stays off the overlay: see SwingDetector.held, or "game over"
    # "Mid Boss", "Patron", a recap, "Wins the fight", "Holds the base" or "Comeback"; None at a fight's end.
    trigger: str | None = None
    team: int | None = None  # the team that took the trigger
    lead: bool = False  # a fight or a comeback that names no objective and changes the favourite: see takes_lead
    extra: bool = False  # a recap that big_moments.py adds or counts again: it takes no other card's place
    before_row: Row = field(default_factory=dict, compare=False, repr=False)
    after_row: Row = field(default_factory=dict, compare=False, repr=False)
    rows: list[Row] = field(default_factory=list, compare=False, repr=False)  # baseline to end_s

    @classmethod
    def between(cls, before: Row, after: Row, **more: Any) -> "Swing":
        """The change from one row to a later one. `more` gives the other fields."""
        return cls(
            start_s=before["t_s"] + 1,
            end_s=after["t_s"],
            before=before["p_team0"],
            after=after["p_team0"],
            before_row=before,
            after_row=after,
            **more,
        )


@dataclass(eq=False)
class Fight:
    """A fight under way, measured from the row `base`."""

    base: Row
    last_s: int  # its last event
    rows: list[Row] = field(init=False)  # from base on
    all_rows: list[Row] = field(init=False)  # from the last card that told a part of it, or from its start
    mid_boss_s: int | None = None  # when a Mid Boss fell in it, until its claim is settled
    building: tuple[int, int] | None = None  # (second, team) of its last Walker or Shrine, until its card is decided

    def __post_init__(self) -> None:
        self.rows, self.all_rows = [self.base], [self.base]

    def add(self, row: Row) -> None:
        self.rows.append(row)
        self.all_rows.append(row)

    def measure_from(self, row: Row) -> None:
        """Start its change again from this row, as a card has just told what came before."""
        self.base, self.rows, self.all_rows = row, [row], [row]


@dataclass(eq=False)
class Push:
    """The recap to come of a Rejuvenator buff."""

    first: Row  # the second before its first pickup
    base: Row  # what the recap is measured from: `first`, or the Mid Boss card aired during the buff
    rows: list[Row] = field(default_factory=list)  # after base
    team: int | None = None
    ends_s: int | None = None
    due: bool = False  # the buff is over
    fight: Fight | None = None  # the one going on when it ended: the recap waits for its end


@dataclass(eq=False)
class RiftRecap:
    """The recap to come of a rift that a team secured."""

    key: tuple[int | None, int]  # when it appeared and when it was secured
    base: Row
    rows: list[Row]
    fight: Fight | None  # the one it was secured in: the recap waits for its end
    early: bool = False  # it had its chance to air before that

    def info(self, row: Row) -> Row | None:
        """What the row says about this rift."""
        return next((r for r in row.get("rifts") or [] if (r["appeared_s"], r["secured_s"]) == self.key), None)


def is_event(previous: Row, current: Row) -> bool:
    """Whether a second holds part of a fight, from the feature rows of that second and the one before."""
    if any(current[name] != previous[name] for name in EVENT_FEATURES):
        return True
    return (
        current["heroes_alive_0"] < previous["heroes_alive_0"] or current["heroes_alive_1"] < previous["heroes_alive_1"]
    )


def points(before: float, after: float) -> float:
    """Change in percentage points, rounded so that float noise never decides a threshold."""
    return round(100 * (after - before), 9)


def percent(p: float) -> int:
    """The whole % shown for p: never 0 or 100, which would call a game that is still on."""
    return min(99, max(1, round(100 * p)))


def takes_lead(before: Row, after: Row, lead_pts: float) -> bool:
    """Whether the game moved by lead_pts or more and changed the favourite, and the printed % too:
    the team that gained is under 50% before and over 50% after."""
    team = 0 if after["p_team0"] >= before["p_team0"] else 1
    for name in ("p_team0", "p_shown"):
        was, now = before.get(name, before["p_team0"]), after.get(name, after["p_team0"])
        if gained(team, was, now) < lead_pts:
            return False
        if team == 1:
            was, now = 1 - was, 1 - now
        if not percent(was) < 50 < percent(now):
            return False
    return True


def mid_boss_killed(previous: Row, current: Row) -> bool:
    return any(
        current[f"mid_boss_{kind}_{team}"] > previous[f"mid_boss_{kind}_{team}"]
        for kind in ("kills", "claims")
        for team in (0, 1)
    )


def gained(team: int, before: float, after: float) -> float:
    """Points the team gained, from P(Team0 wins) before and after."""
    change = points(before, after)
    return change if team == 0 else -change


def is_flat(before: Row, after: Row, threshold_pts: float) -> bool:
    """True when the game itself moved by less than half the swing threshold, which only a recap can.
    Its card shows the current % without the change: before the pre-game edge has faded, the shown %
    may have moved for no reason in the game."""
    return abs(points(before["p_team0"], after["p_team0"])) < threshold_pts / 2


def pregame_outweighs(team: int, before: Row, after: Row, threshold_pts: float) -> bool:
    """True when the game moved, but the shown probability (with the fading pre-game edge) went
    against the team the card credits, or moved it by less than half the swing threshold. Such a
    card stays on the panel."""
    if "p_shown" not in after or is_flat(before, after, threshold_pts):
        return False
    return gained(team, before["p_shown"], after["p_shown"]) < threshold_pts / 2


def outlasts(push: Push, gap: Row) -> bool:
    """Whether a Rejuvenator buff seen from its start still runs after the seconds a gap missed: its
    recap needs only the odds before and after it."""
    return "gap_to_s" in gap and push.ends_s is not None and gap["gap_to_s"] < push.ends_s


def took_building(team: int, before: Row, after: Row) -> bool:
    """Whether the team took a Walker or a Shrine between two rows."""
    return any(
        after["features"][f"{name}_{team}"] > before["features"][f"{name}_{team}"] for name in ("walkers", "shrines")
    )


def walkers_down(row: Row) -> int:
    return row["features"]["walkers_0"] + row["features"]["walkers_1"]


class SwingDetector:
    """Feed runner rows one at a time, in order; each call returns the swings that fire there. cause
    gives the cause a swing's card prints; without it every fight counts as one with an objective."""

    def __init__(self, config: SwingConfig, cause: Callable[[Swing], str] | None = None) -> None:
        self.config = config
        self.cause = cause
        self.previous: Row | None = None
        self.recent: list[Row] = []  # the last hold_s rows
        self.fight: Fight | None = None
        self.last_on_air_s: int | None = None
        self.pushes: dict[int, Push] = {}  # Rejuv pushes under way, by Mid Boss kill second
        self.pushes_done: set[int] = set()
        self.first_row: Row | None = None
        self.lanes_done = False
        self.rift: RiftRecap | None = None  # a secured rift waiting for its fight to end

    def feed(self, row: Row) -> list[Swing]:
        if "t_s" not in row:
            out = self.unfinished() if row.get("winner") is not None else []
            pushes = self.pushes
            self.start_again()  # a gap or the end
            self.pushes = {key: push for key, push in pushes.items() if outlasts(push, row)}
            return out
        t_s = row["t_s"]
        if self.first_row is not None and row.get("night_shift") != self.first_row.get("night_shift"):
            # The Night Shift odds start in this second, or count more players: they move on their own.
            self.start_again()
            self.first_row = None
        self.recent = [*self.recent, row][-self.config.hold_s :]
        previous, self.previous = self.previous, row
        laning = not self.lanes_done
        buff_s = min((push.first["t_s"] + 1 for push in self.pushes.values()), default=None)
        if previous is not None and is_event(previous["features"], row["features"]):
            if self.fight is None:
                self.fight = Fight(previous, t_s)
            self.fight.last_s = t_s
            if mid_boss_killed(previous["features"], row["features"]) and self.fight.mid_boss_s is None:
                self.fight.mid_boss_s = t_s
            for team in (0, 1):
                if took_building(team, previous, row):
                    self.fight.building = (t_s, team)
        patron = self.patron_swing(previous, row)
        swings = [self.fight_swing(row), self.push_swing(row)]
        self.note_rift(row)
        if swings[1] is not None and not swings[1].extra and self.recap_held(swings[1]) is None:
            buff_s = 0  # the buff's recap goes out in this second and covers whatever else ends in it
        elif swings == [None, None] and (early := self.early_swing(row, laning, buff_s)) is not None:
            return [early]
        in_rift = self.rift_covers_fight(row, buff_s)
        swings += [self.rift_swing(row), *self.lanes_swings(row)]
        out = [self.decided(swing, laning, buff_s, in_rift) for swing in swings if swing is not None]
        return out if patron is None else [patron, *out]

    def start_again(self) -> None:
        """Drop what is under way: a fight, a Rejuv push (see first_pickup) and a rift recap cannot be
        measured across seconds that were not seen, or a change that did not come from the game."""
        self.previous, self.recent, self.fight = None, [], None
        self.pushes = {}
        self.rift = None

    def patron_swing(self, previous: Row | None, row: Row) -> Swing | None:
        """The card of a Patron in the second it falls: the match can end a few seconds later. It tells the
        fight so far, or that second alone if the team that took the Patron had lost points in the fight."""
        if previous is None or self.fight is None:
            return None
        for team in (0, 1):
            if row["features"][f"patrons_{team}"] <= previous["features"][f"patrons_{team}"]:
                continue
            fight = self.fight
            if gained(team, fight.base["p_team0"], row["p_team0"]) < 0:
                fight.base, fight.rows = previous, [previous]
            fight.rows.append(row)
            swing = self.make_swing(row, trigger="Patron", team=team)
            self.measure_from(row, rift_told=False)
            self.last_on_air_s = swing.end_s
            return swing
        return None

    def early_swing(self, row: Row, laning: bool, buff_s: int | None) -> Swing | None:
        """The card of a Walker, a Shrine or a rift objective_settle_s after it falls, without waiting for the
        end of the fight, if it airs. The rest of the fight is then measured from there. If it does
        not air, nothing changes: the end of the fight tells it as usual."""
        if self.fight is not None and self.fight.mid_boss_s is not None:
            return None  # who claims the Mid Boss is not known yet
        for swing, team in (self.building_due(row), self.rift_due(row)):
            if swing is None or team is None or gained(team, swing.before, swing.after) < self.config.threshold_pts:
                continue
            swing = self.decided(swing, laning, buff_s, in_rift=False)
            if swing.on_air:
                self.measure_from(row, rift_told=swing.trigger == "Rift")
                return swing
        return None

    def building_due(self, row: Row) -> tuple[Swing | None, int | None]:
        """The fight so far and the team that took its last Walker or Shrine, objective_settle_s after it fell."""
        fight = self.fight
        if fight is None or fight.building is None or row["t_s"] < fight.building[0] + self.config.objective_settle_s:
            return None, None
        team, fight.building = fight.building[1], None
        return self.make_swing(row), team

    def rift_due(self, row: Row) -> tuple[Swing | None, int | None]:
        """The rift recap so far and its team, objective_settle_s after it was secured."""
        rift = self.rift
        if rift is None or rift.early or row["t_s"] < rift.key[1] + self.config.objective_settle_s:
            return None, None
        rift.early = True
        rift.rows.append(row)
        swing = self.rift_recap(rift, row)
        return swing, swing.team

    def measure_from(self, row: Row, rift_told: bool) -> None:
        """Measure what is under way from this second, as a card has just told what came before."""
        if self.fight is not None:
            self.fight.measure_from(row)
        if rift_told:
            self.rift = None
        elif self.rift is not None:
            self.rift.base, self.rift.rows = row, [row]

    def decided(self, swing: Swing, laning: bool, buff_s: int | None, in_rift: bool) -> Swing:
        held = self.held(swing, laning, buff_s, in_rift)
        team = 0 if swing.after >= swing.before else 1
        if held is None and pregame_outweighs(team, swing.before_row, swing.after_row, self.config.threshold_pts):
            held = "pre-game edge"
        swing = self.with_lead(swing)
        if held is None and not swing.lead and not self.names_objective(swing):
            held = "no objective"
        if held is None and not swing.extra and swing.trigger != "End of lanes":
            self.last_on_air_s = swing.end_s
        return replace(swing, on_air=held is None, held=held)

    def rift_covers_fight(self, row: Row, buff_s: int | None) -> bool:
        """Whether a rift secured during a fight tells that fight: not when its own card would be held
        with the change so far, or because it started during a Rejuvenator buff."""
        if self.rift is None or self.rift.fight is None:
            return False
        recap = self.rift_recap(self.rift, row)
        return self.recap_held(recap) is None and (buff_s is None or recap.start_s < buff_s)

    def recap_held(self, swing: Swing) -> str | None:
        """Why a rift or Rejuvenator recap gets no card whatever else airs, or None. Such a recap
        covers nothing: a fight that ends with it is judged alone."""
        if swing.trigger not in ("Rejuv push", "Rift"):
            return None
        if abs(points(swing.before, swing.after)) < self.config.threshold_pts:
            return "small change"
        if swing.trigger == "Rift" and swing.team is not None and gained(swing.team, swing.before, swing.after) < 0:
            return "other team gained"
        return None

    def names_objective(self, swing: Swing) -> bool:
        return swing.trigger is not None or self.cause is None or self.cause(swing) in OBJECTIVES

    def airs_during_buff(self, swing: Swing) -> bool:
        return swing.trigger is None and self.cause is not None and self.cause(swing) in DURING_BUFF

    def with_lead(self, swing: Swing) -> Swing:
        lead = not self.names_objective(swing) and takes_lead(swing.before_row, swing.after_row, self.config.lead_pts)
        return replace(swing, lead=lead)

    def held(self, swing: Swing, laning: bool, buff_s: int | None, in_rift: bool) -> str | None:
        """Why a swing stays off the overlay, or None. laning is the state before its second;
        buff_s is the first pickup of the Rejuvenator buff under way, 0 in the second its recap
        airs; in_rift is whether a rift tells the fight going on (see rift_covers_fight)."""
        if swing.trigger == "End of lanes":
            return None
        if laning:
            return "laning"
        if buff_s is not None and swing.start_s >= buff_s and swing.trigger not in ("Mid Boss", "Rejuv push"):
            if buff_s == 0 or not self.airs_during_buff(swing):
                return "in Rejuv push"
        if in_rift and swing.trigger is None:
            return "in Rift"
        if (reason := self.recap_held(swing)) is not None:
            return reason
        if self.last_on_air_s is not None and swing.end_s - self.last_on_air_s < self.config.cooldown_s:
            return "cooldown"
        return None

    def unfinished(self) -> list[Swing]:
        """The fight, the Rejuvenator buff and the rift the game ended in: for the panel only, as the
        overlay would show them over the victory screen."""
        swings = []
        if self.fight is not None:
            swings.append(self.fight_end_swing(self.previous))
        for push in self.pushes.values():
            swings.append(self.recap_swing(push, self.previous))
        if self.rift is not None:
            swings.append(self.rift_recap(self.rift, self.previous))
        return [replace(self.with_lead(swing), on_air=False, held="game over") for swing in swings if swing is not None]

    def note_rift(self, row: Row) -> None:
        """Start a rift recap in the second a team secures a rift, if the second before was seen
        without it. It covers the fight going on, from its start, else starts at that second before."""
        if len(self.recent) < 2:
            return
        seen_before = {(r["appeared_s"], r["secured_s"]) for r in self.recent[-2].get("rifts") or []}
        for rift in row.get("rifts") or []:
            key = (rift["appeared_s"], rift["secured_s"])
            if rift["secured_s"] != row["t_s"] or key in seen_before:
                continue  # not secured in this second, or secured before the stream was joined
            base = self.fight.all_rows[0] if self.fight is not None else self.recent[-2]
            rows = list(self.fight.all_rows) if self.fight is not None else [base, row]
            self.rift = RiftRecap(key, base, rows, self.fight)

    def waits(self, recap: Push | RiftRecap) -> bool:
        """Whether a recap still waits for the end of its fight. It does not wait for a later one, so
        fights in a row cannot put it off for minutes."""
        return recap.fight is not None and recap.fight is self.fight

    def rift_swing(self, row: Row) -> Swing | None:
        """The rift recap, for the team the runner credits with it (the one with the most rift
        souls). A rift secured during a fight is recapped once that fight is over; a quiet capture
        quiet_s after it, whatever happens next: a fight starting after it makes its own cards."""
        rift = self.rift
        if rift is None:
            return None
        if row is not rift.rows[-1]:
            rift.rows.append(row)
        if row["t_s"] < rift.key[1] + self.config.quiet_s or self.waits(rift):
            return None
        self.rift = None
        return self.rift_recap(rift, row)

    def rift_recap(self, rift: RiftRecap, row: Row) -> Swing:
        info = rift.info(row)
        team = info["secured_by"] if info else None
        return Swing.between(rift.base, row, trigger="Rift", team=team, rows=rift.rows)

    def lanes_swings(self, row: Row) -> list[Swing]:
        """The end of the laning phase, in its second: once lanes_end_guardians lane Guardians or a
        Walker are down, never before lanes_end_floor_s and at lanes_end_cap_s at the latest. The fight going
        on is cut there: what it moved so far goes to the panel. A Walker that falls in that second is left
        to its own card. A stream joined after the laning phase has none."""
        if self.first_row is None:
            self.first_row = row
            self.lanes_done = self.lanes_over(row)  # they ended before the stream was joined
            return []
        if self.lanes_done or not self.lanes_over(row):
            return []
        self.lanes_done = True
        last = row
        if len(self.recent) > 1 and walkers_down(row) > walkers_down(self.recent[-2]):
            last = self.recent[-2]
        card = Swing(
            start_s=self.first_row["t_s"],
            end_s=row["t_s"],
            before=self.first_row["p_team0"],
            after=last["p_team0"],
            trigger="End of lanes",
            team=0 if last["p_team0"] >= 0.5 else 1,
            before_row=self.first_row,
            after_row=last,
        )
        moved = (
            self.fight is not None
            and abs(points(self.fight.base["p_team0"], last["p_team0"])) >= self.config.threshold_pts
        )
        swings = [self.make_swing(last), card] if moved else [card]
        self.measure_from(last, rift_told=False)
        if self.fight is not None and last is not row:
            self.fight.add(row)
        return swings

    def fight_swing(self, row: Row) -> Swing | None:
        """The swing of the fight going on, if a Mid Boss settles or the fight is over in this second."""
        fight, t_s = self.fight, row["t_s"]
        if fight is None:
            return None
        fight.add(row)
        if fight.mid_boss_s is not None:
            if not self.mid_boss_settled(row):
                return None
            fight.mid_boss_s = None
            team = self.claimer(row)
            if team is not None and (swing := self.mid_boss_swing(team, row)):
                return swing
        quiet = t_s >= fight.last_s + self.config.quiet_s
        if not quiet and t_s < fight.base["t_s"] + self.config.max_fight_s:
            return None
        swing = self.fight_end_swing(row)
        if quiet:
            self.fight = None
        elif swing is not None or abs(points(fight.base["p_team0"], row["p_team0"])) < self.config.threshold_pts:
            self.fight = Fight(row, fight.last_s)
        return swing  # past max_fight_s, a change not yet held for hold_s is measured again next second

    def lanes_over(self, row: Row) -> bool:
        f, t_s = row["features"], row["t_s"]
        if t_s >= self.config.lanes_end_cap_s:
            return True
        enough = f["guardians_0"] + f["guardians_1"] >= self.config.lanes_end_guardians or walkers_down(row) > 0
        return t_s >= self.config.lanes_end_floor_s and enough

    def push_swing(self, row: Row) -> Swing | None:
        """A recap of a Rejuvenator buff, from its first pickup to when it ends (its window runs out
        or its revives are used), sent only once the fight going on is over."""
        t_s, out = row["t_s"], None
        for boss in row.get("mid_bosses") or []:
            key = boss["killed_s"]
            if key in self.pushes_done:
                continue
            if key not in self.pushes and sum(boss["pickups"]) > 0:
                if not self.first_pickup(key):
                    self.pushes_done.add(key)  # its start was not seen: no recap
                    continue
                base = self.previous_or(row)
                self.pushes[key] = Push(first=base, base=base)
            if key not in self.pushes:
                continue
            push = self.pushes[key]
            push.rows.append(row)
            push.team, push.ends_s = boss["claimed_by"], boss["window_end_s"]
            ended = boss["window_end_s"] is not None and t_s >= boss["window_end_s"]
            if ended and not push.due:
                push.due, push.fight = True, self.fight
            if ended and not self.waits(push) and out is None and boss["claimed_by"] is not None:
                self.pushes_done.add(key)
                out = self.recap_swing(self.pushes.pop(key), row)
        return out

    def recaps_from(self, row: Row) -> None:
        """Measure the recap of the buff under way from this second, as a Mid Boss card has just told what
        came before."""
        for push in self.pushes.values():
            push.base, push.rows = row, []

    def recap_swing(self, push: Push, row: Row) -> Swing:
        whole_change = abs(points(push.first["p_team0"], row["p_team0"]))
        extra = push.base is not push.first and whole_change < self.config.threshold_pts
        rows = [push.base, *push.rows]
        return Swing.between(push.base, row, trigger="Rejuv push", team=push.team, extra=extra, rows=rows)

    def first_pickup(self, key: int) -> bool:
        """Whether this second holds the buff's first pickup: the second before it was seen, and
        showed this Mid Boss with no pickup or not yet killed."""
        if len(self.recent) < 2:
            return False
        before = [b for b in self.recent[-2].get("mid_bosses") or [] if b["killed_s"] == key]
        return not before or sum(before[0]["pickups"]) == 0

    def previous_or(self, row: Row) -> Row:
        """The second before the buff began: recent holds this row last, the one before it next."""
        return self.recent[-2] if len(self.recent) >= 2 else row

    def mid_boss_settled(self, row: Row) -> bool:
        bosses = row.get("mid_bosses") or []
        if bosses and sum(bosses[-1]["pickups"]) >= REJUVENATORS:
            return True
        return row["t_s"] >= self.fight.mid_boss_s + self.config.mid_boss_settle_s

    def claimer(self, row: Row) -> int | None:
        """The team holding the last Mid Boss: from the runner's Mid Boss info, else from the claims."""
        bosses = row.get("mid_bosses") or []
        if bosses:
            return bosses[-1]["claimed_by"]
        base, now = self.fight.base["features"], row["features"]
        for team in (0, 1):
            if now[f"mid_boss_claims_{team}"] > base[f"mid_boss_claims_{team}"]:
                return team
        return None

    def mid_boss_swing(self, team: int, row: Row) -> Swing | None:
        """A swing when a Mid Boss settles, if its team gained the threshold since the baseline."""
        if gained(team, self.fight.base["p_team0"], row["p_team0"]) < self.config.threshold_pts:
            return None
        swing = self.make_swing(row, trigger="Mid Boss", team=team)
        self.fight.base, self.fight.rows = row, [row]
        return swing

    def fight_end_swing(self, row: Row) -> Swing | None:
        before = self.fight.base["p_team0"]
        change = points(before, row["p_team0"])
        if abs(change) < self.config.threshold_pts or len(self.recent) < self.config.hold_s:
            return None
        for r in self.recent:
            stayed = points(before, r["p_team0"])
            if abs(stayed) < self.config.threshold_pts or (stayed > 0) != (change > 0):
                return None
        return self.make_swing(row)

    def make_swing(self, row: Row, trigger: str | None = None, team: int | None = None) -> Swing:
        return Swing.between(self.fight.base, row, trigger=trigger, team=team, rows=list(self.fight.rows))


def detect_swings(rows: list[Row], config: SwingConfig, cause: Callable[[Swing], str] | None = None) -> list[Swing]:
    detector = SwingDetector(config, cause)
    return [swing for row in rows for swing in detector.feed(row)]
