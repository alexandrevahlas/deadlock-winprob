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
TROUBLE = "trouble"  # an event from this program, never recorded: why the feed is lost, "" once the match goes on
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
    url = SPECTATE_URL.format(match_id=match_id)
    request = urllib.request.Request(url, headers={"User-Agent": "deadlock-winprob"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)["broadcast_url"]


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
    comes with it, so the first two ticks that follow each other say it."""

    def __init__(self) -> None:
        self.per_s, self.known = TICKS_PER_S, False
        self.tick, self.game_time = 0, 0.0

    def see(self, tick: int, game_time: Any) -> None:
        if self.known or not isinstance(game_time, (int, float)):
            return
        if self.tick and tick - self.tick <= 4 * TICKS_PER_S:  # else seconds were missed
            self.measure(tick - self.tick, game_time - self.game_time)
        self.tick, self.game_time = tick, game_time

    def measure(self, ticks: int, seconds: float) -> None:
        """Unless it is known. It goes wrong where the clock was set or a pause ended: that is not a rate."""
        per_s = round(ticks / seconds) if seconds > 0 else 0
        if not self.known and 16 <= per_s <= 256:
            self.per_s, self.known = per_s, True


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
        if tick and last and tick - last > 2 * rate.per_s and not skipped:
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


def live_events(
    url: str, stop: threading.Event | None = None, restart: Callable[[], None] = lambda: None, forever: bool = False
) -> Iterator[RawEvent]:
    """Events from the server until `end`. Anything else is a lost feed: the same address is asked again, and
    the server then sends a full snapshot, so the state tracker reports the missing ticks as a gap.

    It gives up GIVE_UP_AFTER_S after the last new tick, or never with forever. A match that never sent one is
    given up on after the same time, also with forever. stop ends the wait between two tries. restart starts
    the server again when it refuses the connection. TROUBLE events say why the feed is lost, and that it is
    back."""
    newest, new_at = 0, time.monotonic()  # the latest tick and when it came. Each connection starts with a tick 0
    told = ""  # the reason in the last TROUBLE event
    restarted_at, no_docker = -math.inf, False
    opened_at = 0.0

    def silent_s() -> float:
        return time.monotonic() - new_at

    def still_open() -> None:
        if silent_s() < GIVE_UP_AFTER_S or time.monotonic() - opened_at < RECONNECT_WAIT_S:
            return  # a connection that was just made can still bring the match back
        if not forever:
            raise NotBack(told or NO_VALVE, newest > 0)
        if time.monotonic() - opened_at >= RARE_RECONNECT_WAIT_S:
            raise Lost(NO_VALVE, "no new tick")

    while stop is None or not stop.is_set():
        opened_at = time.monotonic()
        try:
            if not newest and not_sent(url):
                raise Lost(NO_MATCH, "not sent")
            for event in one_connection(url, still_open):
                if (tick := tick_and_time(event)[0]) > newest:
                    newest, new_at = tick, time.monotonic()
                    if told:
                        told = ""
                        yield RawEvent(TROUBLE, "", time.time())
                yield event
                if event.name == "end":
                    return
        except Lost as lost:
            why = lost.why
            if why == NO_MATCH and not newest:
                why = NEVER_SENT if silent_s() >= NEVER_SENT_AFTER_S else NOT_SENT
            if lost.refused and time.monotonic() - restarted_at >= RESTART_EVERY_S:
                restarted_at = time.monotonic()
                try:
                    restart()
                    no_docker = False
                except Exception as error:  # whatever it is, the next try may do better
                    no_docker = str(error).startswith(NO_DOCKER)
            no_docker = no_docker and lost.refused
            if no_docker:
                why = NO_DOCKER
        given_up = silent_s() >= GIVE_UP_AFTER_S
        if given_up and forever and newest:
            why = NOT_BACK
        if why != told:
            told = why
            yield RawEvent(TROUBLE, why, time.time())
        if given_up and not (forever and newest):
            raise NotBack(told, newest > 0)
        (time.sleep if stop is None else stop.wait)(wait_s(silent_s()))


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
