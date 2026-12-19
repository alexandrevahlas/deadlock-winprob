"""Live win probability from a match, or from a recording of one: a JSON line per second of game time.

Usage:
  uv run python -m deadlock_winprob.live_runner record <match_id> [--server URL]
  uv run python -m deadlock_winprob.live_runner live <match_id> [--model PATH] [--out FILE]
  uv run python -m deadlock_winprob.live_runner replay <recording> [--model PATH] [--out FILE] [--speed N | --fast]

The server is the deadlock-live-events image built with server/live-events.patch (see the README).
"""

import argparse
import json
import sys
import time
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any, TextIO

from deadlock_winprob.features import GameState, features
from deadlock_winprob.live_events import DEFAULT_SERVER, GaveUp, RawEvent, events_url, live_events, read_recording, write_recording
from deadlock_winprob.live_state import Gap, timeline
from deadlock_winprob.model import Model, load

DEFAULT_MODEL = Path("models/model.json")


def run(events: Iterable[RawEvent], model: Model) -> Iterator[dict[str, Any]]:
    """Rows for every second: its features and P(Team0 wins); a row per gap; a last row {"end": true}."""
    for item in timeline(events):
        if isinstance(item, GameState):
            row = features(item)
            yield {"t_s": item.t_s, "features": row, "p_team0": round(model.predict(row), 6)}
        elif isinstance(item, Gap):
            yield {"gap_from_s": item.from_s, "gap_to_s": item.to_s}
    yield {"end": True}


def paced(events: Iterable[RawEvent], speed: float) -> Iterator[RawEvent]:
    """Events at `speed` times the pace they were received."""
    start_clock = start_received = None
    for event in events:
        if start_clock is None:
            start_clock, start_received = time.monotonic(), event.received
        wait = (event.received - start_received) / speed - (time.monotonic() - start_clock)
        if wait > 0:
            time.sleep(wait)
        yield event


def write_rows(rows: Iterable[dict[str, Any]], out: TextIO) -> None:
    for row in rows:
        out.write(json.dumps(row) + "\n")
        out.flush()


def _write(rows: Iterable[dict[str, Any]], out: Path | None) -> None:
    if out is None:
        write_rows(rows, sys.stdout)
        return
    with out.open("w", encoding="utf-8") as f:
        write_rows(rows, f)


def replay(recording: Path, model_path: Path, out: Path | None, speed: float | None = None, fast: bool = False) -> None:
    """Feed a recording through the same code as a live match. Without --fast it plays at real time."""
    events: Iterable[RawEvent] = read_recording(recording)
    if not fast:
        events = paced(events, speed or 1.0)
    _write(run(events, load(model_path)), out)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Live win probability from deadlock-live-events.")
    commands = parser.add_subparsers(dest="command", required=True)
    record = commands.add_parser("record", help="save every raw event of a live match")
    record.add_argument("match_id", type=int)
    record.add_argument("--server", default=DEFAULT_SERVER)
    record.add_argument("--out", type=Path, help="default: recordings/<match_id>.jsonl.gz")
    live = commands.add_parser("live", help="probabilities for a live match")
    live.add_argument("match_id", type=int)
    live.add_argument("--server", default=DEFAULT_SERVER)
    live.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    live.add_argument("--out", type=Path)
    play = commands.add_parser("replay", help="probabilities from a recording")
    play.add_argument("recording", type=Path)
    play.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    play.add_argument("--out", type=Path)
    pace = play.add_mutually_exclusive_group()
    pace.add_argument("--speed", type=float)
    pace.add_argument("--fast", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    try:
        if args.command == "record":
            out = args.out or Path("recordings") / f"{args.match_id}.jsonl.gz"
            write_recording(live_events(events_url(args.match_id, args.server)), out)
        elif args.command == "live":
            _write(run(live_events(events_url(args.match_id, args.server)), load(args.model)), args.out)
    except GaveUp as error:
        raise SystemExit(f"match {args.match_id}: {error}") from error
    if args.command == "replay":
        replay(args.recording, args.model, args.out, args.speed, args.fast)


if __name__ == "__main__":
    main()
