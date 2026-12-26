"""What a live match leaves in recordings/: its events, and the player ratings it was shown with."""

import gzip
import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import suppress
from pathlib import Path
from typing import BinaryIO

from deadlock_winprob.files import ROOT, reason
from deadlock_winprob.live_events import TROUBLE, WARNING, RawEvent, recording_line
from deadlock_winprob.pregame import Ratings, aired_ratings_file, save_ratings

RECORDINGS = ROOT / "recordings"  # the same from any folder, so spectates are counted once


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
