"""How late the live feed is. It sometimes stops for up to a minute, then sends what it missed.

Late is measured on the server's tick count: receive time minus tick time, compared with the smallest
value of the match. The game clock would not do, it stops in a pause and the tick count does not."""

import json
import math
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
        self.lags: deque[float] = deque(maxlen=60)  # of the last seconds: when each came, minus its tick
        self.was_paused = False  # since the last second
        self.stream_best: float | None = None  # once the stream is matched: the best at that time
        self.stream_lag_s = 0.0  # and the smallest of the lags
        self.stream_sure = False  # is the delay still right for the stream?
        self.counted: dict[int, float] = {}  # second of the game -> where its delay counts from
        self.last_from = 0.0  # where the delay of the last message counts from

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

    def base(self) -> float:
        """What a feed that never stops adds to its ticks: the best of the match, or what it was at Match."""
        return self.best if self.stream_best is None else self.stream_best

    def counts_from(self, now: float) -> float:
        """Where the delay of a message that comes now starts, so that a long enough delay hides a stall. Once the
        stream is matched, it is as steady as the stream: the feed comes a few seconds sooner or later, and what
        comes sooner must not show before its picture. A feed that gets slower for good may be a stream that does
        too. Never before the message that came before."""
        if self.tick_s is None:
            counts_from = now
        elif self.stream_best is None:
            counts_from = self.tick_s + self.lag_s(now)
        else:
            slower_s = max(0, min(self.lags, default=self.stream_lag_s) - self.stream_lag_s)
            counts_from = self.tick_s + self.stream_best + slower_s
        self.last_from = max(self.last_from, counts_from)
        return self.last_from

    def lag_s(self, now: float) -> float:
        """How long after its tick a message comes now, without what a stall adds."""
        return min(now - self.tick_s, self.best + USUAL_LAG_S)

    def match(self) -> None:
        """The delay is right for the stream now: from here on it counts from the ticks. The best only gets
        smaller, so what waits already never leaves sooner for it."""
        self.stream_best, self.stream_lag_s, self.stream_sure = self.best, min(self.lags), True

    def short_by_s(self) -> int:
        """What the delay that Match found lacks for another match, since the feed was quicker later in this one."""
        return 0 if self.stream_best is None else math.ceil(self.stream_best - self.best)

    def moment(self, now: float, message: dict[str, Any] | None = None) -> Moment:
        """The place in time of what comes now. A feed that is lost ends when we notice it, not earlier."""
        message = message or {}
        if "error" in message:
            return Moment(now, now, max(now, self.last_from), ended=True)
        if message.get("type") == "tick":
            self.unsure = message.get("unsure", False)
            self.second_came(message.get("t_s", 0), now)
        expected_at = now if self.tick_s is None else self.base() + self.tick_s
        return Moment(expected_at, now, self.counts_from(now), self.paused, message.get("type") == "end", self.unsure)

    def second_came(self, t_s: int, now: float) -> None:
        if self.tick_s is not None:
            if now - self.tick_s >= self.best + LATE_S:
                self.stream_sure = False  # what stopped the feed may have stopped the stream too
            self.last_came = (t_s, self.tick_s)
            self.lags.append(self.lag_s(now))
            if not self.was_paused:
                self.came[t_s] = self.tick_s
        self.counted[t_s] = self.counts_from(now)
        self.was_paused = self.paused

    def second_at(self, t_s: int) -> float | None:
        """When the clock of the game turns to this second for a stream without a delay, also one that has not come
        yet. The feed sends a second once it is over, and is uneven: the quickest of the match counts, so that the
        answer is the same for any second and at any time. None if the feed missed it, or if a pause made it longer: the
        stream shows it for the whole pause."""
        if self.last_came and t_s > self.last_came[0]:
            tick_s = self.last_came[1] + t_s - self.last_came[0]
        else:
            tick_s = self.came.get(t_s)
        return None if tick_s is None else tick_s + self.best - 1


def clock_of_same_match(old: FeedClock) -> FeedClock:
    """For a match that is opened again: what was its best second still is, so an old one does not look live,
    and the stream stays matched."""
    clock = FeedClock()
    clock.tick_s, clock.best = old.tick_s, old.best
    clock.stream_best, clock.stream_lag_s, clock.stream_sure = old.stream_best, old.stream_lag_s, old.stream_sure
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
