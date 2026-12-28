"""Raw events from the deadlock-live-events server: SSE parsing, the live client and recordings."""

import gzip
import itertools
import json
import math
import queue
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from typing import Any

from deadlock_winprob.web import fetch

DEFAULT_SERVER = "http://localhost:3000"
TICKS_PER_S = 64  # of nearly every match: see TickRate
# Spectating is limited to 6 matches an hour per IP, so the client spectates once and connects
# through the broadcast URL it gets.
SPECTATE_URL = "https://api.deadlock-api.com/v1/matches/{match_id}/live/url"
# Entity types the state tracker reads. Everything else is left out of the stream.
SUBSCRIBED_ENTITIES = (
    "game_rules_proxy",
    "player_controller",
    "player_pawn",
    "trooper_boss",
    "boss_tier2",
    "destroyable_building",
    "boss_tier3",
)
# Before a match has sent anything and after a lost feed: a try every 5 s, every 30 s once it is silent for
# 5 minutes. After 15 minutes it is given up on, or tried every 5 minutes.
RECONNECT_WAIT_S = 5
SLOW_RECONNECT_WAIT_S, SLOW_AFTER_S = 30, 300
RARE_RECONNECT_WAIT_S, GIVE_UP_AFTER_S = 300, 900
RESTART_EVERY_S = 30  # at most, for the live server's container
ANSWER_TIMEOUT_S = 120
STOP_CHECK_S = 0.25
# Events from this program among those of the match. Neither is recorded.
TROUBLE = "trouble"  # why the feed is lost, "" once the match goes on
WARNING = "warning"  # what went wrong on this computer
NO_SERVER = "The live server is not answering"
NO_VALVE = "No connection to Valve"
NO_DOCKER = "Docker is not running"
NO_MATCH = "Valve no longer has this match, it may be over"
NOT_SENT = "Valve is not sending this match yet, or it is over"  # it gives the same answer for both
NEVER_SENT = "Valve will probably not send this match"
NEVER_SENT_AFTER_S = 180  # some matches are live for half an hour and never sent
NOT_BACK = "The feed did not come back"


class GaveUp(RuntimeError):
    """The live client stopped retrying."""


class NotBack(GaveUp):
    """A match was lost for too long, or never sent anything. Its text is whole sentences."""

    def __init__(self, why: str, started: bool = True) -> None:
        super().__init__(f"{NOT_BACK}. {why}." if started else f"{why}.")


class Lost(Exception):
    """A connection that ended before the match did: why, in words, and what happened."""

    def __init__(self, why: str, problem: object, refused: bool = False) -> None:
        super().__init__(str(problem))
        self.why, self.refused = why, refused


@dataclass(frozen=True)
class RawEvent:
    """One SSE event as received: its name, its data untouched, and the local receive time."""

    name: str
    data: str
    received: float


def parse_sse(lines: Iterable[str], clock: Callable[[], float] = time.time) -> Iterator[RawEvent]:
    """Server-sent events from text lines. Comments are skipped; multi-line data is joined with newlines."""
    name = "message"
    data: list[str] = []
    for raw in lines:
        line = raw.rstrip("\r\n")
        if not line:
            if data:
                yield RawEvent(name, "\n".join(data), clock())
            name, data = "message", []
        elif line.startswith(":"):
            continue
        else:
            field, _, value = line.partition(":")
            value = value[1:] if value.startswith(" ") else value
            if field == "event":
                name = value
            elif field == "data":
                data.append(value)


def spectate(match_id: int) -> str:
    """The broadcast URL of a live match. Each call spectates the match, which is rate limited."""
    return json.loads(fetch(SPECTATE_URL.format(match_id=match_id), timeout_s=60))["broadcast_url"]


def broadcast_events_url(broadcast_url: str, server: str = DEFAULT_SERVER) -> str:
    """The server's events URL for a broadcast. Unlike the server's match id route, connecting to it
    does not spectate again, so reconnects cost nothing."""
    query = urllib.parse.urlencode(
        {"broadcast_url": broadcast_url, "subscribed_entities": ",".join(SUBSCRIBED_ENTITIES)}
    )
    return f"{server}/v1/live/demo/events?{query}"


def not_sent(url: str) -> bool:
    """Whether Valve says at once that it has nothing of this match. The live server asks it twice a second for
    half a minute before it says so. Any other problem is for the live server to find."""
    broadcast_url = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("broadcast_url", [""])[0]
    try:
        with urllib.request.urlopen(
            urllib.request.Request(f"{broadcast_url.rstrip('/')}/sync", method="HEAD"), timeout=RECONNECT_WAIT_S
        ):
            return False
    except urllib.error.HTTPError as error:
        return error.code in (404, 405)  # 405: seen for 40 seconds just before a match came
    except (OSError, HTTPException, ValueError):
        return False


class TickRate:
    """How many times a second the server of a match ticks: 64, but 32 in a few matches. The game time of a tick
    comes with it, so ticks that follow each other say it. Two measures in a row must agree: the game time can skip
    a tick, as it does where a match starts at tick 0."""

    def __init__(self) -> None:
        self.per_s, self.known = TICKS_PER_S, False
        self.tick, self.game_time = 0, 0.0
        self.measured = 0  # by the last two ticks

    def see(self, tick: int, game_time: Any) -> None:
        if self.known or not isinstance(game_time, (int, float)):
            return
        before, self.measured = self.measured, 0
        if self.tick and tick - self.tick <= 4 * TICKS_PER_S:  # else seconds were missed
            self.measured = rate_over(tick - self.tick, game_time - self.game_time)
        if self.measured == before:
            self.settle(before)
        self.tick, self.game_time = tick, game_time

    def settle(self, per_s: int) -> None:
        """The rate is this one, unless it is 0 or known already."""
        if per_s and not self.known:
            self.per_s, self.known = per_s, True


def rate_over(ticks: int, seconds: float) -> int:
    """Ticks a second, 0 where it cannot be a rate: where the clock was set or a pause ended."""
    per_s = round(ticks / seconds) if seconds > 0 else 0
    return per_s if 16 <= per_s <= 256 else 0


def tick_and_time(event: RawEvent) -> tuple[int, Any]:
    """The server's tick count and the game time at a tick_end, else 0 and None."""
    if event.name != "tick_end":
        return 0, None
    try:
        data = json.loads(event.data)
        tick = data["tick"]
    except (ValueError, KeyError, TypeError):
        return 0, None
    return (tick, data.get("game_time")) if isinstance(tick, int) else (0, None)


def without_strays(events: Iterable[RawEvent], rate: TickRate) -> Iterator[RawEvent]:
    """The same events, without the tick_end that comes 3 seconds early: every 7 minutes, and sometimes at joining,
    the feed repeats the whole state of the game under the first tick of the next piece, then goes on where it was.
    Read as it comes, it would pass for 3 missing seconds. When they are really missing, the next tick says so.
    It keeps rate up to date."""
    last, skipped = 0, False
    for event in events:
        tick, game_time = tick_and_time(event)
        if tick:
            rate.see(tick, game_time)
        if tick and last and tick - last > 2 * (rate.measured or rate.per_s) and not skipped:
            skipped = True
            continue
        yield event
        if event.name == "tick_end":
            last, skipped = tick, False


def reason_of(error: urllib.error.HTTPError) -> str:
    """What the server wrote with its error, "" if the connection was cut meanwhile."""
    try:
        return error.read().decode("utf-8", "replace") if error.fp else ""
    except (OSError, HTTPException):
        return ""


def one_connection(url: str, still_open: Callable[[], None]) -> Iterator[RawEvent]:
    """The events of one connection, until `end`; anything else is a Lost. still_open is called at each line,
    also those the server sends to keep a silent connection open."""
    answered, why = False, NO_SERVER

    def lines(response: Iterable[bytes]) -> Iterator[str]:
        for line in response:
            still_open()
            yield line.decode("utf-8", "replace")  # the last one can be cut inside a character

    try:
        with urllib.request.urlopen(url, timeout=ANSWER_TIMEOUT_S) as response:
            answered = True
            for event in parse_sse(lines(response)):
                if event.name == "error":
                    why = NO_VALVE
                yield event
                if event.name == "end":
                    return
        raise Lost(why, "the stream closed before end")
    except urllib.error.HTTPError as error:
        raise Lost(
            NO_MATCH if "404 Not Found" in reason_of(error) else NO_VALVE, f"HTTP {error.code} {error.reason}"
        ) from error
    except (OSError, HTTPException) as error:  # HTTPException: cut inside a chunk
        cause = getattr(error, "reason", error)
        if isinstance(cause, TimeoutError) and not answered:
            why = NO_VALVE  # the server answers once Valve did, and can ask for minutes
        raise Lost(why, error, refused=isinstance(cause, ConnectionRefusedError)) from error


class Reconnector:
    """One match followed over as many connections as it takes. See live_events for its arguments."""

    def __init__(self, url: str, restart: Callable[[], None], forever: bool) -> None:
        self.url, self.restart, self.forever = url, restart, forever
        self.newest = 0  # the latest tick; each connection starts with a tick 0
        self.new_at = time.monotonic()  # when it came
        self.opened_at = 0.0  # when the last connection was made
        self.told = ""  # the reason in the last TROUBLE event
        self.restarted_at, self.no_docker = -math.inf, False

    def silent_s(self) -> float:
        return time.monotonic() - self.new_at

    def still_open(self) -> None:
        """Called while a connection is open: ends it when it brings nothing new for too long."""
        if self.silent_s() < GIVE_UP_AFTER_S or time.monotonic() - self.opened_at < RECONNECT_WAIT_S:
            return  # a connection that was just made can still bring the match back
        if not self.forever:
            raise NotBack(self.told or NO_VALVE, self.newest > 0)
        if time.monotonic() - self.opened_at >= RARE_RECONNECT_WAIT_S:
            raise Lost(NO_VALVE, "no new tick")

    def connection(self) -> Iterator[RawEvent]:
        """The events of the next connection, until `end`; anything else is a Lost."""
        self.opened_at = time.monotonic()
        if not self.newest and not_sent(self.url):
            raise Lost(NO_MATCH, "not sent")
        for event in one_connection(self.url, self.still_open):
            if (tick := tick_and_time(event)[0]) > self.newest:
                self.newest, self.new_at = tick, time.monotonic()
                yield from self.tell("")
            yield event

    def tell(self, why: str) -> Iterator[RawEvent]:
        """A TROUBLE event, if the reason changed."""
        if why != self.told:
            self.told = why
            yield RawEvent(TROUBLE, why, time.time())

    def reason(self, lost: Lost) -> str:
        """Why the feed is lost, once the server was started again if it refused the connection."""
        if lost.refused and time.monotonic() - self.restarted_at >= RESTART_EVERY_S:
            self.restarted_at = time.monotonic()
            try:
                self.restart()
                self.no_docker = False
            except Exception as error:  # whatever it is, the next try may do better
                self.no_docker = str(error).startswith(NO_DOCKER)
        self.no_docker = self.no_docker and lost.refused
        if self.no_docker:
            return NO_DOCKER
        if lost.why == NO_MATCH and not self.newest:
            return NEVER_SENT if self.silent_s() >= NEVER_SENT_AFTER_S else NOT_SENT
        return lost.why


def live_events(
    url: str, stop: threading.Event | None = None, restart: Callable[[], None] = lambda: None, forever: bool = False
) -> Iterator[RawEvent]:
    """Events from the server until `end`. Anything else is a lost feed: the same address is asked again, and
    the server then sends a full snapshot, so the state tracker reports the missing ticks as a gap.

    It gives up GIVE_UP_AFTER_S after the last new tick, or never with forever. A match that never sent one is
    given up on after the same time, also with forever. stop ends the wait between two tries. restart starts
    the server again when it refuses the connection. TROUBLE events say why the feed is lost, and that it is
    back."""
    feed = Reconnector(url, restart, forever)
    while stop is None or not stop.is_set():
        try:
            yield from feed.connection()
            return
        except Lost as lost:
            why = feed.reason(lost)
        given_up = feed.silent_s() >= GIVE_UP_AFTER_S
        never_ends = forever and feed.newest > 0
        yield from feed.tell(NOT_BACK if given_up and never_ends else why)
        if given_up and not never_ends:
            raise NotBack(feed.told, feed.newest > 0)
        (time.sleep if stop is None else stop.wait)(wait_s(feed.silent_s()))


def trying_again(why: str) -> str:
    """The reason of a TROUBLE event, as the pages say it."""
    return why and f"{why}, trying again {'every 5 minutes' if why == NOT_BACK else 'by itself'}"


def wait_s(silent_s: float) -> float:
    """How long until the next try, for a match that sent its last new tick silent_s ago, or was opened then."""
    if silent_s >= GIVE_UP_AFTER_S:
        return RARE_RECONNECT_WAIT_S
    return SLOW_RECONNECT_WAIT_S if silent_s >= SLOW_AFTER_S else RECONNECT_WAIT_S


def until_stopped(follow: Callable[[threading.Event], Iterable[RawEvent]], stop: threading.Event) -> Iterator[RawEvent]:
    """The events of follow(left), ending soon after stop is set, also while they wait for an answer of the
    network. left is set once nobody reads them any more: after stop, or when a Core fell before the `end`."""
    left = threading.Event()
    waiting: queue.Queue[RawEvent | Exception | None] = queue.Queue()

    def read() -> None:
        try:
            for event in follow(left):
                waiting.put(event)
                if left.is_set():
                    return
            waiting.put(None)
        except Exception as error:
            waiting.put(error)

    threading.Thread(target=read, daemon=True).start()
    try:
        while not stop.is_set():
            try:
                event = waiting.get(timeout=STOP_CHECK_S)
            except queue.Empty:
                continue
            if event is None:
                return
            if isinstance(event, Exception):
                raise event
            yield event
    finally:
        left.set()


def write_recording(events: Iterable[RawEvent], path: Path) -> None:
    """Write events as gzipped JSON lines, one per event, flushed as they arrive.

    The file is created at the first event, so a match that never streams leaves no file.
    """
    events = iter(events)
    first = next(events, None)
    if first is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8") as f:
        for event in itertools.chain([first], events):
            f.write(recording_line(event))
            f.flush()


def recording_line(event: RawEvent) -> str:
    """One event as a line of a recording."""
    return json.dumps({"name": event.name, "data": event.data, "received": event.received}, ensure_ascii=False) + "\n"


def read_recording(path: Path) -> Iterator[RawEvent]:
    """Events of a recording. A file cut off mid-write (a recorder that was killed) ends at its last whole line."""
    with gzip.open(path, "rt", encoding="utf-8") as f:
        try:
            for line in f:
                if line.endswith("\n"):
                    row = json.loads(line)
                    yield RawEvent(row["name"], row["data"], row["received"])
        except EOFError:
            return
