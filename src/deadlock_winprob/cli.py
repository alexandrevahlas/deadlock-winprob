"""`winprob`: run a whole evening from one page, find a live match, watch it, follow one in the viewer, check
readiness, and report a session."""

import argparse
import io
import sys
import urllib.error
from pathlib import Path

from deadlock_winprob import doctor
from deadlock_winprob.find_match import active_matches, describe, find_player, hero_names, top
from deadlock_winprob.live_runner import DEFAULT_MODEL
from deadlock_winprob.model import load
from deadlock_winprob.preflight import WatchError
from deadlock_winprob.recorder import RECORDINGS
from deadlock_winprob.session_report import later_parts, official, report
from deadlock_winprob.start import run_start
from deadlock_winprob.stream_server import PORT
from deadlock_winprob.swings import load_config
from deadlock_winprob.viewer import PORT as VIEWER_PORT
from deadlock_winprob.viewer import run_viewer
from deadlock_winprob.watch import watch


def player_matches(player: str) -> tuple[int, list[dict]] | None:
    """find_player, with an unknown name or a failed lookup printed as one line."""
    try:
        return find_player(player)
    except LookupError as error:
        print(f"error: {error}", file=sys.stderr)
    except urllib.error.URLError as error:
        print(f"error: could not look up {player}: {getattr(error, 'reason', error)}", file=sys.stderr)
    return None


def cmd_find(args: argparse.Namespace) -> int:
    heroes = hero_names()
    if args.player:
        if (found := player_matches(args.player)) is None:
            return 1
        player_id, matches = found
        if not matches:
            print(f"account {player_id} is not in a live match of the watch tab (top 200 matches)")
            return 1
        for m in matches:
            print(describe(m, heroes, player=player_id))
        return 0
    for m in top(active_matches(), args.count):
        print(describe(m, heroes))
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    match_id = args.match_id
    if match_id is None:
        if (found := player_matches(args.player)) is None:
            return 1
        _, matches = found
        if not matches:
            print(f"{args.player} is not in a live match of the watch tab (top 200 matches)", file=sys.stderr)
            return 1
        match_id = matches[0]["match_id"]
    try:
        watch(match_id, args.model, port=args.port, open_pages=not args.no_browser, pregame=args.pregame)
    except WatchError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


def cmd_viewer(args: argparse.Namespace) -> int:
    if args.recording and not args.recording.is_file():
        print(f"error: no recording at {args.recording}", file=sys.stderr)
        return 1
    try:
        run_viewer(args.port, not args.no_browser, args.recording, args.speed, args.pregame)
    except WatchError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        print(f"error: could not serve the viewer on port {args.port}: {error}", file=sys.stderr)
        return 1
    return 0


def cmd_start(args: argparse.Namespace) -> int:
    try:
        return run_start(args.port, args.viewer_port, not args.no_browser)
    except WatchError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


def cmd_doctor(args: argparse.Namespace) -> int:
    results = doctor.checks()
    for check in results:
        print(check.line())
    return 0 if all(c.ok for c in results) else 1


def cmd_session_report(args: argparse.Namespace) -> int:
    recording = args.recording or RECORDINGS / f"{args.match_id}.jsonl.gz"
    if not recording.is_file():
        print(f"error: no recording at {recording}", file=sys.stderr)
        return 1
    info = official(args.match_id, RECORDINGS / f"{args.match_id}.metadata.json")
    notes, later = RECORDINGS / f"{args.match_id}.notes.jsonl", [] if args.recording else later_parts(recording)
    text = report(args.match_id, recording, notes, load(args.model), load_config(), info, later)
    out = args.out or RECORDINGS / f"session-{args.match_id}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text)
    print(f"written to {out}")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="winprob", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    s = commands.add_parser(
        "start", help="open the start page: match, teams, overlay, panel and viewer for a whole evening"
    )
    s.add_argument("--port", type=int, default=PORT)
    s.add_argument("--viewer-port", type=int, default=VIEWER_PORT)
    s.add_argument("--no-browser", action="store_true")
    s.set_defaults(run=cmd_start)
    find = commands.add_parser("find", help="find a live match by player, or list the top ones")
    which = find.add_mutually_exclusive_group(required=True)
    which.add_argument("--player", help="account id, SteamID64, profile URL, vanity name, or a name in streamers.toml")
    which.add_argument("--top", action="store_true", help="the live matches with the highest match score")
    find.add_argument("--count", type=int, default=10)
    find.set_defaults(run=cmd_find)
    w = commands.add_parser("watch", help="record and serve a live match, and open the panel")
    target = w.add_mutually_exclusive_group(required=True)
    target.add_argument("match_id", type=int, nargs="?")
    target.add_argument("--player")
    w.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    w.add_argument("--port", type=int, default=PORT)
    w.add_argument("--no-browser", action="store_true")
    w.add_argument(
        "--pregame",
        action="store_true",
        help="Night Shift odds: player ratings and the correction (Night Shift games only)",
    )
    w.set_defaults(run=cmd_watch)
    v = commands.add_parser("viewer", help="open a page that follows a match by its id, with nothing on stream")
    v.add_argument("--port", type=int, default=VIEWER_PORT)
    v.add_argument("--no-browser", action="store_true")
    v.add_argument("--recording", type=Path, help="play a recording made by `winprob watch` instead of a live match")
    v.add_argument("--speed", type=float, default=1.0, help="with --recording")
    v.add_argument("--pregame", action="store_true", help="with --recording: Night Shift odds (Night Shift games only)")
    v.set_defaults(run=cmd_viewer)
    d = commands.add_parser("doctor", help="check everything a live session needs")
    d.set_defaults(run=cmd_doctor)
    r = commands.add_parser("session-report", help="summarise a watched match")
    r.add_argument("match_id", type=int)
    r.add_argument("--recording", type=Path)
    r.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    r.add_argument("--out", type=Path)
    r.set_defaults(run=cmd_session_report)
    return parser.parse_args(argv)


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):  # on Windows a file or another program gets cp1252, without the arrow
        sys.stdout.reconfigure(errors="replace")
    args = parse_args()
    sys.exit(args.run(args))


if __name__ == "__main__":
    main()
