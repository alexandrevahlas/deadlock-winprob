"""How late the live feed is. It sometimes stops for up to a minute, then sends what it missed.

Late is measured on the server's tick count: receive time minus tick time, compared with the smallest
value of the match. The game clock would not do, it stops in a pause and the tick count does not."""

import json
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from deadlock_winprob.live_events import TICKS_PER_S, RawEvent, TickRate, without_strays
from deadlock_winprob.live_state import said_paused

LATE_S = 10  # this far behind, what is shown is late. The feed is normally under 5 s behind, up to 9 s in one recording
LIVE_S = 5  # late ends under this: with one limit alone the odds line would flicker
USUAL_LAG_S = 4  # what comes up to this late keeps its own time. Under LIVE_S, or a late stream would stay late
UNSURE = "The % waits until the dead heroes respawn"
SILENT_S = 6  # shorter silences are normal while the feed catches up (5.6 s at most in the recordings)


@dataclass(frozen=True)
class Moment:
    """A second of the game, a change of pause or the end, as it came."""

    expected_at: float  # when it would have come from a feed that never stops
    arrived_at: float
    counts_from: float  # the delay of the stream counts from here
    paused: bool = False
    ended: bool = False
    unsure: bool = False  # its % cannot be trusted yet, after missed seconds


class FeedClock:
    """Tells when each message should have come. Call heard() and moment() in the order of the feed."""

    def __init__(self) -> None:
        self.tick_s: float | None = None  # the latest tick, in seconds
        self.best = 0.0  # the smallest receive time minus tick time
        self.heard_at = 0.0  # when the last new data came
        self.paused = False
        self.unsure = False
        self.lost = ""  # while the feed is lost: why, as the panel says it
        self.came: dict[int, float] = {}  # second of the game -> its tick, in seconds
        self.last_came: tuple[int, float] | None = None  # the latest of them, also one that a pause made longer
        self.lags: deque[float] = deque(maxlen=60)  # of the last seconds: where the delay counts from, minus the tick
        self.was_paused = False  # since the last second

    def heard(self, now: float, paused: bool | None = None, tick: int | None = None) -> bool:
        """Some data came. True when it says that a pause starts or ends."""
        if tick is not None:
            tick_s = tick / TICKS_PER_S
            if self.tick_s is None or tick_s > self.tick_s:  # not an old snapshot sent again
                self.heard_at = now
            self.best = now - tick_s if self.tick_s is None else min(self.best, now - tick_s)
            self.tick_s = max(tick_s, self.tick_s or 0)  # a new connection starts again with tick 0
        changed = paused is not None and paused != self.paused
        if paused is not None:
            self.paused = paused
            self.was_paused = self.was_paused or paused
        return changed

    def counts_from(self, now: float) -> float:
        """Where the delay of a message that comes now starts, so that a long enough delay hides a stall."""
        return now if self.tick_s is None else min(now, self.best + self.tick_s + USUAL_LAG_S)

    def moment(self, now: float, message: dict[str, Any] | None = None) -> Moment:
        """The place in time of what comes now. A feed that is lost ends when we notice it, not earlier."""
        message = message or {}
        if "error" in message:
            return Moment(now, now, now, ended=True)
        if message.get("type") == "tick":
            self.unsure = message.get("unsure", False)
            self.second_came(message.get("t_s", 0), self.counts_from(now))
        expected_at = now if self.tick_s is None else self.best + self.tick_s
        return Moment(expected_at, now, self.counts_from(now), self.paused, message.get("type") == "end", self.unsure)

    def second_came(self, t_s: int, counts_from: float) -> None:
        tick_s = counts_from if self.tick_s is None else self.tick_s
        self.last_came = (t_s, tick_s)
        self.lags.append(counts_from - tick_s)
        if not self.was_paused:
            self.came[t_s] = tick_s
        self.was_paused = self.paused

    def second_at(self, t_s: int) -> float | None:
        """When this second of the game comes at the earliest, also one that has not come yet. The feed is uneven:
        a delay counted from the quickest of the last seconds shows no % before its picture, and is the same for
        any second. None if the feed missed it, or if a pause made it longer: the stream shows it for the
        whole pause."""
        if self.last_came and t_s > self.last_came[0]:
            tick_s = self.last_came[1] + t_s - self.last_came[0]
        else:
            tick_s = self.came.get(t_s)
        return None if tick_s is None else tick_s + min(self.lags)


def clock_of_same_match(old: FeedClock) -> FeedClock:
    """For a match that is opened again: what was its best second still is, so an old one does not look live."""
    clock = FeedClock()
    clock.tick_s, clock.best = old.tick_s, old.best
    return clock


class Shown:
    """What a page shows after its delay, and whether that is late: live, late, paused, waiting or ended."""

    def __init__(self, clock: FeedClock) -> None:
        self.clock = clock
        self.coming: deque[Moment] = deque()
        self.last: Moment | None = None
        self.late = False

    def add(self, moment: Moment) -> None:
        self.coming.append(moment)

    def state(self, now: float, delay_s: float = 0) -> dict[str, Any]:
        while self.coming and self.coming[0].counts_from + delay_s <= now:
            self.last = self.coming.popleft()
        was_late, self.late = self.late, False
        if self.last is None:
            return {"state": "waiting", **({"why": self.clock.lost} if self.clock.lost else {})}
        if self.last.ended:
            return {"state": "ended"}
        if self.last.paused:
            silent_s = whole_s(now - delay_s - self.clock.heard_at)  # its data can stop too
            behind_s = silent_s = silent_s if silent_s >= LATE_S else 0
            late = silent_s > 0 and self.clock.lost != ""  # the game may go on without us
        else:
            behind_s = whole_s(now - delay_s - self.last.expected_at)
            silent_s = whole_s(now - max(self.last.arrived_at, self.last.counts_from + delay_s))
            late = behind_s >= (LIVE_S if was_late else LATE_S)
        self.late = late or self.last.unsure
        if not self.late:
            return {"state": "paused", "silent_s": silent_s} if self.last.paused else {"state": "live"}
        out = {
            "state": "late",
            "silent_s": silent_s if late and silent_s >= SILENT_S else 0,
            "behind_s": behind_s if late else 0,
        }
        why = self.clock.lost or (UNSURE if self.last.unsure else "")
        return {**out, "why": why} if why else out


def whole_s(seconds: float) -> int:
    return int(round(seconds, 2))


def noted(events: Iterable[RawEvent], heard: Callable[[bool | None, int | None], None]) -> Iterator[RawEvent]:
    """The same events, without the ticks that come too early: they would make the feed look 3 seconds late from
    then on. What they say of a pause, and the tick each group of them ends with, goes to heard. It counts
    TICKS_PER_S ticks a second, whatever the match does."""
    rate = TickRate()
    for event in without_strays(events, rate):
        paused = said_paused(event)
        tick = json.loads(event.data).get("tick") if event.name == "tick_end" else None
        tick = tick * TICKS_PER_S // rate.per_s if isinstance(tick, int) and rate.known else None
        if paused is not None or tick is not None:
            heard(paused, tick)
        yield event
