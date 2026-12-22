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

DEFAULT_SERVER = "http://localhost:3000"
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
# After a lost feed: a try every 5 s, every 30 s once it is silent for 5 minutes. After 15 minutes it is given
# up on, or tried every 5 minutes.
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
NOT_BACK = "The feed did not come back"
# A broadcast that has not produced a tick after this many attempts is given up on.
MAX_START_ATTEMPTS = 3
START_RETRY_WAIT_S = 60.0


class GaveUp(RuntimeError):
    """The live client stopped retrying."""


class NotBack(GaveUp):
    """A match that had started was lost for too long. Its text is a whole sentence."""

    def __init__(self, why: str) -> None:
        super().__init__(f"{NOT_BACK}. {why}.")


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
    query = urllib.parse.urlencode({"broadcast_url": broadcast_url, "subscribed_entities": ",".join(SUBSCRIBED_ENTITIES)})
    return f"{server}/v1/live/demo/events?{query}"


def tick_of(event: RawEvent) -> int:
    """The server's tick count at a tick_end, else 0."""
    if event.name != "tick_end":
        return 0
    try:
        tick = json.loads(event.data)["tick"]
    except (ValueError, KeyError, TypeError):
        return 0
    return tick if isinstance(tick, int) else 0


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
        raise Lost(NO_MATCH if "404 Not Found" in reason_of(error) else NO_VALVE, f"HTTP {error.code} {error.reason}") from error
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

    It gives up GIVE_UP_AFTER_S after the last new tick, or never with forever. stop ends the wait between two
    tries. restart starts the server again when it refuses the connection. TROUBLE events say why the feed is
    lost, and that it is back."""
    newest, new_at = 0, 0.0  # the latest tick and when it came. Each connection starts with a tick 0
    told = ""  # the reason in the last TROUBLE event
    restarted_at, no_docker = -math.inf, False
    attempts, opened_at = 0, 0.0

    def silent_s() -> float:
        return time.monotonic() - new_at if newest else 0.0

    def still_open() -> None:
        if silent_s() < GIVE_UP_AFTER_S or time.monotonic() - opened_at < RECONNECT_WAIT_S:
            return  # a connection that was just made can still bring the match back
        if not forever:
            raise NotBack(told or NO_VALVE)
        if time.monotonic() - opened_at >= RARE_RECONNECT_WAIT_S:
            raise Lost(NO_VALVE, "no new tick")

    while stop is None or not stop.is_set():
        attempts += 1
        opened_at = time.monotonic()
        try:
            for event in one_connection(url, still_open):
                if tick_of(event) > newest:
                    newest, new_at = tick_of(event), time.monotonic()
                    if told:
                        told = ""
                        yield RawEvent(TROUBLE, "", time.time())
                yield event
                if event.name == "end":
                    return
        except Lost as lost:
            why, problem = lost.why, str(lost)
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
        if not newest and attempts >= MAX_START_ATTEMPTS:
            raise GaveUp(f"gave up after {attempts} attempts. {why} ({problem})")
        if forever and silent_s() >= GIVE_UP_AFTER_S:
            why = NOT_BACK
        if why != told:
            told = why
            yield RawEvent(TROUBLE, why, time.time())
        if silent_s() >= GIVE_UP_AFTER_S and not forever:
            raise NotBack(told)
        (time.sleep if stop is None else stop.wait)(wait_s(silent_s()) if newest else START_RETRY_WAIT_S)


def wait_s(silent_s: float) -> float:
    """How long until the next try, for a match that sent its last new tick silent_s ago."""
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
