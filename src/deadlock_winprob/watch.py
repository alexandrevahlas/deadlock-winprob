"""One command to watch a live match: container, model, spectate, record, serve, open the pages.

Ctrl-C stops the server, closes the recording and keeps it in recordings/<match>.jsonl.gz, with
the panel's notes next to it in recordings/<match>.notes.jsonl.
"""

import asyncio
import gzip
import json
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

from deadlock_winprob.delivery import load_stream_settings
from deadlock_winprob.live_events import DEFAULT_SERVER, RawEvent, broadcast_events_url, live_events, recording_line, spectate
from deadlock_winprob.live_runner import DEFAULT_MODEL
from deadlock_winprob.model import load
from deadlock_winprob.pregame import DEFAULT_HISTORY, DEFAULT_RATINGS, Ratings, aired_ratings_file, live_night_shift_ratings, save_ratings
from deadlock_winprob.stream_server import WARNING, append_line, reason, serve_match
from deadlock_winprob.swings import load_config

CONTAINER = "live-events-patched"
IMAGE = "live-events-patched:local"
RECORDINGS = Path(__file__).resolve().parents[2] / "recordings"  # the same from any folder, so spectates are counted once
SPECTATE_LOG = RECORDINGS / "spectates.jsonl"
SPECTATES_PER_HOUR = 6
STOP_WAIT_S = 10

Run = Callable[[list[str]], subprocess.CompletedProcess]


def run_command(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=60)


class WatchError(RuntimeError):
    """A problem the user can fix; the message says what to do."""


def container_state(run: Run = run_command) -> str:
    """"running", "stopped", "missing", or "no docker"."""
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
        raise WatchError("Docker is not running: start Docker Desktop, then try again.")
    args = ["docker", "start", CONTAINER] if state == "stopped" else ["docker", "run", "-d", "--name", CONTAINER, "-p", "3000:3000", IMAGE]
    result = run(args)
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


def spectate_logged(match_id: int, now: float, log: Path = SPECTATE_LOG, get_url: Callable[[int], str] = spectate) -> str:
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
        raise WatchError(f"match {match_id} cannot be spectated (HTTP {error.code}): it may be over or private. {body}".strip()) from error
    except urllib.error.URLError as error:
        raise WatchError(f"cannot reach the deadlock-api spectate endpoint: {error.reason}") from error
    except (OSError, HTTPException, ValueError, KeyError, TypeError) as error:
        log_spectate(match_id, now, log)  # the request got through, so it may have counted
        raise WatchError(f"no usable answer from the deadlock-api spectate endpoint: {error!r}") from error
    log_spectate(match_id, now, log)
    return url


def log_spectate(match_id: int, now: float, log: Path) -> None:
    """Count a spectate. It is already used, so a log that cannot be written must not stop the match."""
    try:
        append_line(log, json.dumps({"match_id": match_id, "time": now}))
    except OSError as error:
        print(f"warning: this match is not counted among the {SPECTATES_PER_HOUR} of the hour, {log} cannot be written: {reason(error)}.")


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


def recorded(events: Iterable[RawEvent], path: Path, stop: threading.Event, closed: threading.Event | None = None) -> Iterator[RawEvent]:
    """Pass events on while recording them. Ends at the feed's end or at the first event after stop is
    set, and always closes the file. A recording that fails gives one warning event, and the match goes on."""
    recording, warned = Recording(path), False
    try:
        for event in events:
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


def keep_ratings(ratings: Ratings, recording: Path) -> None:
    """Save the ratings a match is shown with, for the session report and replays."""
    path = aired_ratings_file(recording)
    try:
        save_ratings(ratings, path)
    except OSError as error:
        print(f"warning: the player ratings of this match are not saved: {reason(error)}. File: {path}")
        with suppress(OSError):
            path.unlink(missing_ok=True)  # half a file would stop the session report


def watch(
    match_id: int,
    model_path: Path = DEFAULT_MODEL,
    server: str = DEFAULT_SERVER,
    port: int = 8765,
    open_pages: bool = True,
    pregame: bool = False,
) -> Path:
    """Watch a match. pregame adds the player ratings and the Night Shift correction, to Night Shift games only."""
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
    events = recorded(live_events(broadcast_events_url(broadcast, server)), recording, stop, closed)
    print(f"recording to {recording}, notes to {notes}; Ctrl-C stops")
    if open_pages:
        threading.Timer(1.0, lambda: [webbrowser.open(f"http://localhost:{port}/{page}.html") for page in ("panel", "overlay")]).start()
    try:
        asyncio.run(serve_match(events, model, load_config(), load_stream_settings(), port, notes, ratings))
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
