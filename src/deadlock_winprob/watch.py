"""One command to watch a live match: container, model, spectate, record, serve, open the pages.

Ctrl-C stops the server, closes the recording and keeps it in recordings/<match>.jsonl.gz, with
the panel's notes next to it in recordings/<match>.notes.jsonl.
"""

import asyncio
import threading
import time
import webbrowser
from contextlib import suppress
from pathlib import Path

from deadlock_winprob.container import ensure_container
from deadlock_winprob.live_events import DEFAULT_SERVER, broadcast_events_url, live_events, until_stopped
from deadlock_winprob.live_runner import DEFAULT_MODEL
from deadlock_winprob.model import load
from deadlock_winprob.preflight import WatchError, check_port, read_configs
from deadlock_winprob.pregame import DEFAULT_HISTORY, DEFAULT_RATINGS, aired_ratings_file, live_night_shift_ratings
from deadlock_winprob.recorder import RECORDINGS, keep_ratings, recorded
from deadlock_winprob.spectates import spectate_logged
from deadlock_winprob.stream_server import PORT, serve_match

STOP_WAIT_S = 10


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
