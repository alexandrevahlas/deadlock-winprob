"""Live win probability from a match, or from a recording of one: a JSON line per second of game time.

Usage:
  uv run python -m deadlock_winprob.live_runner record <match_id> [--broadcast-url URL] [--server URL]
  uv run python -m deadlock_winprob.live_runner live <match_id> [--broadcast-url URL] [--model PATH] [--out FILE]
  uv run python -m deadlock_winprob.live_runner replay <recording> [--model PATH] [--out FILE] [--speed N | --fast]

The server is the deadlock-live-events image built with server/live-events.patch (see docs/developing.md).
The match is spectated once for its broadcast URL, unless --broadcast-url gives it; the stream and
every reconnect then go through that URL.
"""

import argparse
import json
import sys
import time
import urllib.error
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any, TextIO

from deadlock_winprob.features import GameState, features
from deadlock_winprob.live_events import (
    DEFAULT_SERVER,
    TROUBLE,
    GaveUp,
    RawEvent,
    broadcast_events_url,
    live_events,
    read_recording,
    spectate,
    write_recording,
)
from deadlock_winprob.live_state import TEAM0, TEAM1, End, Gap, Tracker, timeline
from deadlock_winprob.model import Model, load
from deadlock_winprob.pregame import (
    DEFAULT_RATINGS,
    NightShiftRatings,
    Ratings,
    add_prior,
    live_night_shift_ratings,
    night_shift_model,
    prior_logit,
    ratings_for_recording,
)

DEFAULT_MODEL = Path(__file__).resolve().parents[2] / "models" / "model.json"


Players = tuple[tuple[int, ...], tuple[int, ...]]  # the account ids of Team0 and Team1


def run(
    events: Iterable[RawEvent],
    model: Model,
    ratings: Ratings | None = None,
    seen: Callable[[Players], None] = lambda players: None,
) -> Iterator[dict[str, Any]]:
    """Rows for every second: its features, P(Team0 wins), the second the stream was joined at
    (Mid Boss and Base Guardian kills before it are unknown) and the Mid Bosses seen, with their
    Rejuvenator pickups, the rifts and Soul Urns seen, and each team's souls and kills (information for the cards, never a model
    input); a row per gap; a last row {"end": true} with the winner once a Core falls, or the error if the
    stream stopped early. After missed seconds, "unsure" marks the rows whose p_team0 cannot be trusted
    yet: a hero is dead, and nobody saw since when.

    With ratings that apply to the match, p_team0 also carries the pre-game edge of the two rosters,
    fading out by pregame.FADE_S; the row then keeps the game-state model's own probability in p_model
    and the edge's part of the logit in prior_logit. NightShiftRatings also bring the Night Shift
    correction: it multiplies both parts of the logit, and night_shift says how many players the edge
    counts. The feed's match mode can rule both out. Ratings are read at the stream's first receive
    time (the match start, or the join time for a stream joined late)."""
    joined_at_s = None
    corrected = night_shift_model(model)
    tracker = Tracker()
    first_received: list[float] = []

    def stamped(raw: Iterable[RawEvent]) -> Iterator[RawEvent]:
        for event in raw:
            if not first_received:
                first_received.append(event.received or time.time())
            yield event

    for item in timeline(stamped(events), tracker):
        if isinstance(item, GameState):
            joined_at_s = item.t_s if joined_at_s is None else joined_at_s
            row = features(item)
            extra: dict[str, Any] = {}
            if isinstance(ratings, NightShiftRatings):
                ratings.see_mode(tracker.match_mode())
            players = tracker.accounts(TEAM0), tracker.accounts(TEAM1)
            seen(players)
            edge = 0.0 if ratings is None else ratings.edge(*players, int(first_received[0]))
            if ratings is None or not ratings.applied:
                p_shown = model.predict(row)
            else:
                night_shift = isinstance(ratings, NightShiftRatings)
                used = corrected if night_shift else model
                p_model = used.predict(row)
                prior = used.slope_at(item.t_s) * prior_logit(edge, item.t_s)
                p_shown = add_prior(p_model, prior)
                extra = {"p_model": round(p_model, 6), "prior_logit": round(prior, 6)} | (
                    {"night_shift": ratings.most_players} if night_shift else {}
                )
            yield {
                "t_s": item.t_s,
                "joined_at_s": joined_at_s,
                "features": row,
                "p_team0": round(p_shown, 6),
                **extra,
                **({"unsure": True} if tracker.unsure else {}),
                "mid_bosses": [boss.info(item.t_s) for boss in tracker.mid_bosses],
                "rifts": [rift.info() for rift in tracker.rifts],
                "urns": [urn.info() for urn in tracker.urns],
                "totals": {
                    "souls": [item.team0.net_worth, item.team1.net_worth],
                    "kills": [item.team0.kills, item.team1.kills],
                },
            }
        elif isinstance(item, Gap):
            yield {"gap_from_s": item.from_s, "gap_to_s": item.to_s}
        elif isinstance(item, End):
            last: dict[str, Any] = {"end": True}
            if item.winner is not None:
                last["winner"] = item.winner
            if item.error is not None:
                last["error"] = item.error
            yield last


def paced(events: Iterable[RawEvent], speed: float, from_s: float = 0) -> Iterator[RawEvent]:
    """Events at `speed` times the pace they were received, those before game second from_s at once."""
    start_clock = start_received = None
    skipping = from_s > 0
    for event in events:
        if skipping:
            skipping = event.name != "tick_end" or (json.loads(event.data).get("game_time") or 0) < from_s
            yield event
            continue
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


def replay(
    recording: Path,
    model_path: Path,
    out: Path | None,
    speed: float | None = None,
    fast: bool = False,
    pregame: bool = False,
) -> None:
    """Feed a recording through the same code as a live match. Without --fast it plays at real time.
    With pregame, a recorded Night Shift game gets the odds it was shown with."""
    events: Iterable[RawEvent] = read_recording(recording)
    if not fast:
        events = paced(events, speed or 1.0)
    ratings, note = ratings_for_recording(recording) if pregame else (None, "")
    if note:
        print(note, file=sys.stderr)  # the rows go to stdout
    _write(run(events, load(model_path), ratings), out)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Live win probability from deadlock-live-events.")
    commands = parser.add_subparsers(dest="command", required=True)
    record = commands.add_parser("record", help="save every raw event of a live match")
    record.add_argument("--out", type=Path, help="default: recordings/<match_id>.jsonl.gz")
    live = commands.add_parser("live", help="probabilities for a live match")
    live.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    live.add_argument(
        "--pregame",
        action="store_true",
        help="Night Shift odds: player ratings and the correction (Night Shift games only)",
    )
    live.add_argument("--ratings", type=Path, default=DEFAULT_RATINGS, help="pre-game player ratings, with --pregame")
    for command in (record, live):
        command.add_argument("match_id", type=int)
        command.add_argument("--broadcast-url", help="the match's broadcast URL; skips spectating")
        command.add_argument("--server", default=DEFAULT_SERVER)
    live.add_argument("--out", type=Path)
    play = commands.add_parser("replay", help="probabilities from a recording")
    play.add_argument("recording", type=Path)
    play.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    play.add_argument(
        "--pregame",
        action="store_true",
        help="Night Shift odds: player ratings and the correction (Night Shift games only)",
    )
    play.add_argument("--out", type=Path)
    pace = play.add_mutually_exclusive_group()
    pace.add_argument("--speed", type=float)
    pace.add_argument("--fast", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.command == "replay":
        replay(args.recording, args.model, args.out, args.speed, args.fast, args.pregame)
        return
    try:
        url = broadcast_events_url(args.broadcast_url or spectate(args.match_id), args.server)
        events = (event for event in live_events(url) if event.name != TROUBLE)
        if args.command == "record":
            out = args.out or Path("recordings") / f"{args.match_id}.jsonl.gz"
            write_recording(events, out)
        else:
            ratings, note = (
                live_night_shift_ratings(args.match_id, ratings=args.ratings) if args.pregame else (None, "")
            )
            if note:
                print(note, file=sys.stderr)  # the rows go to stdout
            _write(run(events, load(args.model), ratings), args.out)
    except (GaveUp, urllib.error.URLError) as error:
        raise SystemExit(f"match {args.match_id}: {error}") from error


if __name__ == "__main__":
    main()
