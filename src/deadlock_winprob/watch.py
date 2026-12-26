"""One command to watch a live match: container, model, spectate, record, serve, open the pages.

Ctrl-C stops the server, closes the recording and keeps it in recordings/<match>.jsonl.gz, with
the panel's notes next to it in recordings/<match>.notes.jsonl.
"""

import asyncio
import errno
import gzip
import json
import os
import socket
import subprocess
import threading
import time
import urllib.error
import webbrowser
from collections.abc import Callable, Iterable, Iterator
from contextlib import suppress
from http.client import HTTPException
from pathlib import Path
from typing import BinaryIO

from deadlock_winprob.delivery import StreamSettings, load_stream_settings
from deadlock_winprob.files import ROOT, append_line, reason
from deadlock_winprob.live_events import (
    DEFAULT_SERVER,
    NO_DOCKER,
    TROUBLE,
    RawEvent,
    broadcast_events_url,
    live_events,
    recording_line,
    spectate,
    until_stopped,
)
from deadlock_winprob.live_runner import DEFAULT_MODEL
from deadlock_winprob.model import load
from deadlock_winprob.pregame import (
    DEFAULT_HISTORY,
    DEFAULT_RATINGS,
    Ratings,
    aired_ratings_file,
    live_night_shift_ratings,
    save_ratings,
)
from deadlock_winprob.stream_server import PORT, WARNING, serve_match
from deadlock_winprob.swings import SwingConfig, load_config

CONTAINER = "live-events-patched"
IMAGE = "live-events-patched:local"
RECORDINGS = ROOT / "recordings"  # the same from any folder, so spectates are counted once
SPECTATE_LOG = RECORDINGS / "spectates.jsonl"
SPECTATES_PER_HOUR = 6
STOP_WAIT_S = 10

Run = Callable[[list[str]], subprocess.CompletedProcess]


def run_command(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=60)


class WatchError(RuntimeError):
    """A problem the user can fix; the message says what to do."""


def container_state(run: Run = run_command) -> str:
    """One of "running", "stopped", "missing", or "no docker"."""
    try:
        result = run(["docker", "inspect", "-f", "{{.State.Running}}", CONTAINER])
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return "no docker"
    if result.returncode != 0:
        if "Cannot connect" in result.stderr or "daemon" in result.stderr:
            return "no docker"
        return "missing"
    return "running" if result.stdout.strip() == "true" else "stopped"


def ensure_container(run: Run = run_command) -> None:
    state = container_state(run)
    if state == "running":
        return
    if state == "no docker":
        raise WatchError(f"{NO_DOCKER}: start Docker Desktop, then try again.")
    args = (
        ["docker", "start", CONTAINER]
        if state == "stopped"
        else ["docker", "run", "-d", "--pull=never", "--name", CONTAINER, "-p", "127.0.0.1:3000:3000", IMAGE]
    )
    result = run(args)
    if "No such image" in result.stderr:
        raise WatchError("the live feed is not installed: press Install on the page of `winprob start`.")
    if result.returncode != 0:
        raise WatchError(f"could not start the live-events container ({' '.join(args)}): {result.stderr.strip()}")


def spectates_last_hour(now: float, log: Path = SPECTATE_LOG) -> list[float]:
    if not log.exists():
        return []
    times = []
    for line in log.read_text().splitlines():
        try:
            times.append(json.loads(line)["time"])
        except ValueError:
            continue  # cut off by a crash
    return [t for t in times if now - t < 3600]


def spectates_left(now: float, log: Path = SPECTATE_LOG) -> int:
    """Spectates left this hour by our own log; the API sends no quota headers."""
    return max(0, SPECTATES_PER_HOUR - len(spectates_last_hour(now, log)))


def spectate_logged(
    match_id: int,
    now: float,
    log: Path = SPECTATE_LOG,
    get_url: Callable[[int], str] = spectate,
    warn: Callable[[str], None] = lambda text: None,
) -> str:
    """Spectate a match, logging it, with clear errors for the limit, a match that is over, and a
    private match."""
    try:
        url = get_url(match_id)
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", "replace")[:200] if error.fp else ""
        if error.code == 429:
            recent = spectates_last_hour(now, log)
            wait = f", next one in about {int((min(recent) + 3600 - now) // 60) + 1} min" if recent else ""
            raise WatchError(f"spectate limit reached (6 an hour per IP){wait}.") from error
        raise WatchError(
            f"match {match_id} cannot be spectated (HTTP {error.code}): it may be over or private. {body}".strip()
        ) from error
    except urllib.error.URLError as error:
        raise WatchError(f"cannot reach the deadlock-api spectate endpoint: {error.reason}") from error
    except (OSError, HTTPException, ValueError, KeyError, TypeError) as error:
        log_spectate(match_id, now, log)  # the request got through, so it may have counted
        raise WatchError(f"no usable answer from the deadlock-api spectate endpoint: {error!r}") from error
    log_spectate(match_id, now, log, warn)
    return url


def log_spectate(match_id: int, now: float, log: Path, warn: Callable[[str], None] = lambda text: None) -> None:
    """Count a spectate. It is already used, so a log that cannot be written must not stop the match:
    the terminal says it, and so does warn, for a page."""
    try:
        append_line(log, json.dumps({"match_id": match_id, "time": now}))
    except OSError as error:
        problem = f"This match is not counted among the {SPECTATES_PER_HOUR} of the hour: {reason(error)}."
        print(f"warning: {problem} File: {log}")
        warn(problem)


class Recording:
    """A gzipped recording, flushed per event. The file is created at the first event, so a match that
    never streams leaves none. The first write that fails ends it for good: what was written until then
    can be read, and a second try would leave a hole that hides everything after it."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.file: BinaryIO | None = None
        self.gzip: gzip.GzipFile | None = None
        self.events = 0
        self.problem = ""  # why it stopped before the end

    def write(self, event: RawEvent) -> None:
        if self.problem:
            return
        try:
            if self.gzip is None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.file = self.path.open("wb")
                self.gzip = gzip.GzipFile(fileobj=self.file, mode="wb")
            self.gzip.write(recording_line(event).encode())
            self.gzip.flush()
            self.events += 1
        except (OSError, ValueError) as error:
            self.fail(error)

    def fail(self, error: Exception) -> None:
        self.problem = f"The recording stopped: {reason(error)}. The match goes on."
        print(f"warning: {self.problem} File: {self.path}")
        if self.file is not None:
            with suppress(OSError):
                self.file.close()  # not the gzip file, which would write again
            if not self.events:
                with suppress(OSError):
                    self.path.unlink()

    def close(self) -> None:
        if self.gzip is None or self.problem:
            return
        try:
            self.gzip.close()
            self.file.close()
        except OSError as error:
            self.fail(error)


def recorded(
    events: Iterable[RawEvent], path: Path, stop: threading.Event, closed: threading.Event | None = None
) -> Iterator[RawEvent]:
    """Pass events on while recording them. Ends at the feed's end or at the first event after stop is
    set, which is not written: the match may be open again by then, with the same file. Always closes
    the file. A recording that fails gives one warning event, and the match goes on."""
    recording, warned = Recording(path), False
    try:
        for event in events:
            if stop.is_set():
                return
            if event.name != TROUBLE:
                recording.write(event)
            if recording.problem and not warned:
                warned = True
                yield RawEvent(WARNING, recording.problem, event.received)
            yield event
            if stop.is_set():
                return
    finally:
        recording.close()
        if closed is not None:
            closed.set()


def keep_ratings(ratings: Ratings, recording: Path, warn: Callable[[str], None] = lambda text: None) -> None:
    """Save the ratings a match is shown with, for the session report and replays. A failure is told to
    the terminal and to warn, for a page."""
    path = aired_ratings_file(recording)
    try:
        save_ratings(ratings, path)
    except OSError as error:
        problem = f"The player ratings of this match are not saved: {reason(error)}."
        print(f"warning: {problem} File: {path}")
        warn(problem)
        with suppress(OSError):
            path.unlink(missing_ok=True)  # half a file would stop the session report


def port_problem(port: int, option: str, error: Exception) -> str:
    if isinstance(error, OSError) and error.errno == errno.EADDRINUSE:
        return f"port {port} is used by another program: close it, or choose another port with {option}."
    return f"port {port} cannot be used ({reason(error)}): choose another port with {option}."


def check_port_number(port: int, option: str) -> None:
    """Linux does not refuse a number that is too large: it takes another port."""
    if not 0 <= port <= 65535:
        raise WatchError(f"port {port} does not exist: choose one from 0 to 65535 with {option}.")


def check_port(port: int) -> None:
    """Fail before a spectate is taken, not after."""
    check_port_number(port, "--port")
    for family, kind, _, _, address in socket.getaddrinfo("localhost", port, type=socket.SOCK_STREAM):
        with socket.socket(family, kind) as s:
            if os.name == "posix":
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # as the server does
            try:
                s.bind(address)
            except OSError as error:
                if error.errno == errno.EADDRNOTAVAIL:
                    continue  # this computer has no such address (no IPv6), and the server skips it too
                raise WatchError(port_problem(port, "--port", error)) from error


def read_configs() -> tuple[SwingConfig, StreamSettings]:
    """The two config files. A mistake in them must show before a spectate is taken."""
    try:
        return load_config(), load_stream_settings()
    except (OSError, ValueError, TypeError) as error:
        raise WatchError(f"a file in config/ has a mistake: {error}") from error


def watch(
    match_id: int,
    model_path: Path = DEFAULT_MODEL,
    server: str = DEFAULT_SERVER,
    port: int = PORT,
    open_pages: bool = True,
    pregame: bool = False,
) -> Path:
    """Watch a match. pregame adds the player ratings and the Night Shift correction, to Night Shift games only."""
    check_port(port)
    config, settings = read_configs()
    ensure_container()
    if not model_path.exists():
        raise WatchError(f"no model at {model_path}: run `uv run python -m deadlock_winprob.train_model` first.")
    model = load(model_path)
    ratings, note = live_night_shift_ratings(match_id, DEFAULT_HISTORY, DEFAULT_RATINGS) if pregame else (None, "")
    if note:
        print(note)
    broadcast = spectate_logged(match_id, time.time())
    recording = RECORDINGS / f"{match_id}.jsonl.gz"
    if recording.exists():
        recording = RECORDINGS / f"{match_id}-{int(time.time())}.jsonl.gz"
    notes = RECORDINGS / f"{match_id}.notes.jsonl"
    if ratings is not None:
        keep_ratings(ratings, recording)
    stop, closed = threading.Event(), threading.Event()
    url = broadcast_events_url(broadcast, server)
    # forever: there is no page here to open the match again from
    events = recorded(
        until_stopped(lambda left: live_events(url, left, ensure_container, True), stop), recording, stop, closed
    )
    print(f"recording to {recording}, notes to {notes}; Ctrl-C stops")
    if open_pages:
        # Not the overlay: a tab with it would count as the stream, and cards would be on air with OBS closed.
        threading.Timer(1.0, lambda: webbrowser.open(f"http://localhost:{port}/panel.html")).start()
    try:
        asyncio.run(serve_match(events, model, config, settings, port, notes, ratings))
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        closed.wait(STOP_WAIT_S)
        if not recording.exists():
            with suppress(OSError):
                aired_ratings_file(recording).unlink(missing_ok=True)
    print(f"stopped; recording kept at {recording}" if recording.exists() else "stopped; nothing was recorded")
    return recording
