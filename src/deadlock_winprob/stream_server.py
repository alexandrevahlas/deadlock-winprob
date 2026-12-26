"""Local server for the overlay and the caster panel.

It plays a match (live, or a recording at game speed) through the swing pipeline and serves:
- http://localhost:PORT/overlay.html and /panel.html, the pages in frontend/;
- ws://localhost:PORT/panel: every message at once, plus the settings and a status (what happened to
  each card, whether the feed is late, and how many overlay pages are open); the panel sends commands back
  (send, drop, mode, delay, display, names, overlay_rejuv, note, sync, add_team, remove_team, pick_team,
  swap_sides, keep_sides);
- ws://localhost:PORT/overlay: the messages that passed the gate, after the stream delay, and whether
  what is on stream is late.
"""

import argparse
import asyncio
import errno
import hashlib
import json
import math
import os
import re
import threading
import time
import traceback
import urllib.error
from collections.abc import Callable, Generator, Iterable, Iterator
from contextlib import suppress
from http import HTTPStatus
from pathlib import Path
from typing import Any, Protocol

from websockets.asyncio.server import ServerConnection, broadcast, serve
from websockets.datastructures import Headers
from websockets.http11 import Request, Response

from deadlock_winprob.card_log import CardLog
from deadlock_winprob.delivery import (
    DISPLAYS,
    MAX_DELAY_S,
    NO_CARDS,
    DelayBuffer,
    Gate,
    StreamSettings,
    encode,
    load_stream_settings,
    pipeline,
    save_settings,
)
from deadlock_winprob.feed_clock import FeedClock, Moment, Shown, clock_of_same_match, noted
from deadlock_winprob.live_events import (
    DEFAULT_SERVER,
    TROUBLE,
    GaveUp,
    NotBack,
    RawEvent,
    broadcast_events_url,
    live_events,
    read_recording,
    spectate,
    trying_again,
)
from deadlock_winprob.live_runner import DEFAULT_MODEL, Players, paced
from deadlock_winprob.model import Model, load
from deadlock_winprob.pregame import DEFAULT_RATINGS, Ratings, live_night_shift_ratings, ratings_for_recording
from deadlock_winprob.sides import swapped_sides, wrong_teams
from deadlock_winprob.swings import SwingConfig, load_config
from deadlock_winprob.teams import (
    IMAGE_TYPES,
    STARTING_TEAMS,
    TEAMS_FILE,
    clean_name,
    load_teams,
    save_logo,
    save_teams,
)

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
PAGES = {
    f"/{name}": name
    for name in ("overlay.html", "panel.html", "style.css", "start.css", "start.js", "dial.css", "dial.js")
}
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
}
ASSETS = FRONTEND / "assets"
FONTS = FRONTEND / "fonts"
FONT_TYPES = {".ttf": "font/ttf"}
# A team logo is a file someone sent: if it is an SVG opened as a page, none of its scripts run.
ASSET_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
    "X-Content-Type-Options": "nosniff",
}
RELEASE_EVERY_S = 0.1
MAX_MESSAGE_BYTES = 4_000_000  # room for a team logo as text
WARNING = "warning"  # an event from this program, not from the live feed
NOTE_KINDS = ("card right", "card wrong", "missed swing", "% looks off", "text", "sync")


def pages_version(folder: Path) -> str:
    files = [path for path in sorted(folder.rglob("*")) if path.suffix in CONTENT_TYPES]
    return hashlib.sha256(b"".join(path.read_bytes() for path in files)).hexdigest()[:12]


# The first message of every connection. A page left open while the program was updated and started again
# finds another version than its own, and loads its new files.
PAGES_MESSAGE = json.dumps({"type": "pages", "version": pages_version(FRONTEND)})


def sync_offset(stream_clock_s: float, feed_clock_s: float) -> dict[str, float]:
    """How far our feed is behind the stream, from the game clock read on stream and ours at the same
    moment. A feed ahead of the stream (negative offset) needs that much overlay delay."""
    offset = stream_clock_s - feed_clock_s
    return {"offset_s": offset, "suggested_delay_s": max(0.0, -offset)}


def describe_offset(offset_s: float) -> str:
    """The sync result in words: offset_s is the stream clock minus our feed's clock."""
    if offset_s >= 0:
        return f"feed {offset_s:.0f} s behind the stream"
    return f"feed {-offset_s:.0f} s ahead of the stream: overlay delay {-offset_s:.0f} s"


def parse_clock(text: str) -> float:
    """A game clock as typed: "12:34" or seconds."""
    minutes, _, seconds = str(text).strip().rpartition(":")
    return (int(minutes) * 60 if minutes else 0) + float(seconds)


GAME_CLOCK = re.compile(r"([0-9]{1,3}):([0-5][0-9])")


def reason(error: Exception) -> str:
    """Why a file could not be written, in words: "No space left on device"."""
    return (error.strerror if isinstance(error, OSError) else None) or str(error)


def append_line(path: Path, line: str) -> None:
    """Add a line to a file, whole or not at all: half of one, left by a full disk, would damage the next."""
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_bytes() if path.exists() else b""
    cut = bool(old) and not old.endswith(b"\n")  # a crash left half a line
    data = (("\n" if cut else "") + line + "\n").encode()
    with path.open("ab", buffering=0) as f:
        size = f.tell()
        if f.write(data) < len(data):
            f.truncate(size)
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))


class StreamServer:
    def __init__(
        self,
        settings: StreamSettings,
        notes: Path | None = None,
        wall_clock: Callable[[], float] = time.time,
        teams_file: Path | None = None,
        starting_teams: Path | None = None,
        assets: Path = ASSETS,
        settings_file: Path | None = None,
        warning: str = "",
    ) -> None:
        self.settings = settings
        self.warning = warning  # about the settings it starts with, until the delay is set
        self.unsaved = ""  # why the last change was not saved
        self.settings_file = settings_file  # None: settings last only as long as the server
        self.notes = notes
        self.teams_file = teams_file  # None: teams last only as long as the server
        self.teams = load_teams(teams_file, starting_teams) if teams_file else {}  # name -> logo file, "" without one
        self.assets = assets
        self.wall_clock = wall_clock
        self.last_tick: dict[str, Any] | None = None
        self.last_card: dict[str, Any] | None = None
        self.gate = Gate(settings.mode)
        self.delay = DelayBuffer(settings.delay_s)
        self.swung_at: dict[
            str, float
        ] = {}  # swing id -> where its delay counts from, for the cards waiting in manual mode
        self.card_log = CardLog(settings.card_s)
        self.clock = FeedClock()
        self.on_panels = Shown(self.clock)
        self.on_overlays = Shown(self.clock)
        self.told_late = False  # what the overlays know: hide the live odds and the Rejuv countdown
        self.last_status: dict[str, Any] | None = None
        self.history: list[dict[str, Any]] = []  # every message, for a panel that connects late
        self.panels: set[ServerConnection] = set()
        self.overlays: set[ServerConnection] = set()
        self.on_stream: dict[
            str, dict[str, Any]
        ] = {}  # the last tick and rejuv the overlays got, for one that connects late
        self.starts: set[ServerConnection] = set()  # start pages, which show the settings too
        self.last_teams: dict[int, str] = {}  # account id -> the team they last played for, for this match
        self.players: Players = ((), ())
        self.kept: tuple[str, str] | None = None  # the picks the caster kept although they look wrong
        self.sides = ""  # what the pages say about them
        self.wrong_teams = False  # it says that a team is wrong: swapping would not help
        self.testing = False  # the recorded match plays: everything says TEST, with no delay
        self.test_card: dict[str, Any] | None = None

    def reset(self, notes: Path | None, same_match: bool = False, testing: bool = False) -> None:
        """Forget the match shown so far, before another one: its cards, what waits, and its notes file. The
        same match opened again only keeps what tells an old second from a new one, and the teams the caster kept."""
        shown = bool(self.history)
        self.notes = notes
        self.last_tick = self.last_card = None
        self.gate = Gate(self.settings.mode)
        self.testing = testing
        self.delay = DelayBuffer(0 if testing else self.settings.delay_s)
        self.card_log = CardLog(self.settings.card_s)
        self.clock = clock_of_same_match(self.clock) if same_match else FeedClock()
        self.on_panels, self.on_overlays = Shown(self.clock), Shown(self.clock)
        self.told_late = False
        self.swung_at, self.history, self.on_stream = {}, [], {}
        if shown:
            broadcast(self.panels | self.overlays, encode({"type": "reset"}))
        self.show_test_card(None)
        self.players, self.last_teams = ((), ()), {}
        self.kept = self.kept if same_match else None
        self.check_sides()
        self.send_status()

    def show_test_card(self, card: dict[str, Any] | None) -> None:
        """At once, whatever the delay: it only shows where the cards stand."""
        if card != self.test_card:
            self.test_card = card
            broadcast(self.overlays, encode({"type": "test_card", "card": card}))

    def seen(self, players: Players) -> None:
        """Who plays on each side, when it changed."""
        self.players = players
        self.check_sides()

    def check_sides(self) -> None:
        """Tell the pages when the players say that the picks are wrong. Nothing changes by itself."""
        swapped = wrong = ""
        if self.names() != self.kept:
            swapped = swapped_sides(self.last_teams, self.players, self.names())
            wrong = "" if swapped else wrong_teams(self.last_teams, self.players, self.names())
        if (swapped or wrong) != self.sides:
            self.sides, self.wrong_teams = swapped or wrong, bool(wrong)
            broadcast(self.panels | self.starts, encode(self.sides_message()))

    def sides_message(self) -> dict[str, Any]:
        return {"type": "sides", "text": self.sides, "wrong_teams": self.wrong_teams}

    def behind_s(self, now: float) -> float:
        """How long until everything on its way to the overlay is out."""
        return self.delay.waiting[-1][0] + self.delay.delay_s - now if self.delay.waiting else 0.0

    def names(self) -> tuple[str, str]:
        return (self.settings.team_names[0], self.settings.team_names[1])

    def publish(self, message: dict[str, Any]) -> None:
        """A new message from the pipeline: to the panels now, to the overlays through the gate and the delay."""
        now = time.monotonic()
        if self.testing:
            message = {**message, "test": True}
        self.history.append(message)
        if message["type"] == "warning":
            broadcast(self.panels, encode(message))
            return  # for the caster only
        moment = self.clock.moment(now, message)
        if message["type"] in ("tick", "end"):
            self.add_moment(moment)
        if message["type"] == "tick":
            self.last_tick = message
        elif message["type"] == "swing":
            self.last_card = message
            if message.get("on_air") is False:
                self.card_log.settle(message["id"], "held", why=message["held"])
        broadcast(self.panels, encode(message))
        for passed in self.gate.offer(message):
            self.delay.push(passed, moment.counts_from)
        if message["type"] == "swing" and message["id"] in self.gate.pending():
            self.swung_at[message["id"]] = moment.counts_from
        self.send_status()

    def heard(self, paused: bool | None = None, tick: int | None = None) -> None:
        """Some data came from the feed: what it said about a pause and the server's tick, if it did."""
        now = time.monotonic()
        if self.clock.heard(now, paused, tick) and self.last_tick is not None:
            self.add_moment(self.clock.moment(now))

    def trouble(self, text: str) -> None:
        """Why the feed is lost, as the panel says it, "" once it is back."""
        self.clock.lost = text

    def add_moment(self, moment: Moment) -> None:
        self.on_panels.add(moment)
        self.on_overlays.add(moment)

    def feed_state(self, now: float) -> dict[str, Any]:
        """For the panels, which have no delay. on_stream: do the viewers see that it is late?"""
        state = self.on_panels.state(now)
        return {**state, "on_stream": self.told_late} if state["state"] == "late" else state

    def status(self) -> dict[str, Any]:
        """What happened to each card, whether the feed is alive, and how many overlay pages are open: the
        server keeps it, so every panel says the same."""
        now = time.monotonic()
        leaving = {m["id"]: came_at + self.delay.delay_s for came_at, m in self.delay.waiting if m["type"] == "swing"}
        waiting = {card_id: self.swung_at[card_id] for card_id in self.gate.pending()}
        cards = self.card_log.states(now, leaving, waiting, self.delay.delay_s)
        return {"feed": self.feed_state(now), "cards": cards, "overlays": len(self.overlays)}

    def send_status(self) -> None:
        """To the panels, when it changed: at most once a second while a card or a silence counts."""
        status = self.status()
        if status != self.last_status:
            self.last_status = status
            broadcast(self.panels, encode({"type": "status", **status}))

    def send_settings(self) -> None:
        if self.settings_file:
            try:
                save_settings(self.settings, self.settings_file, delay_known=not self.warning)
                self.unsaved = ""
            except (OSError, UnicodeEncodeError) as error:  # a full disk must not cost the choice, or the match
                self.unsaved = f"The settings are not saved, so a restart would lose them: {reason(error)}."
                print(f"warning: {self.unsaved} File: {self.settings_file}")
        broadcast(self.panels | self.starts, encode(self.settings_message()))
        broadcast(self.overlays, encode(self.settings.public()))

    def settings_message(self) -> dict[str, Any]:
        """The settings for the caster's pages, with what is wrong with the saved ones."""
        warning = " ".join(text for text in (self.warning, self.unsaved) if text)
        return {**self.settings.public(), "warning": warning} if warning else self.settings.public()

    def teams_message(self, error: str = "") -> dict[str, Any]:
        return {"type": "teams", "teams": self.teams, "error": error}

    def change_teams(self, change: Callable[[], dict[str, str]]) -> None:
        """Save the changed list and send it to the panels, or the old one with the reason it failed."""
        error = ""
        try:
            teams = change()
            if self.teams_file:
                save_teams(teams, self.teams_file)
            self.teams = teams
        except (ValueError, OSError) as failure:
            error = str(failure)
        broadcast(self.panels | self.starts, encode(self.teams_message(error)))

    def with_team(self, name: str, value: dict[str, Any]) -> dict[str, str]:
        """The list with this team registered. Without a file it keeps the logo it has, in the list or on stream."""
        if not name:
            raise ValueError("a team needs a name")
        if value.get("file"):
            logo = save_logo(str(value["file"]), str(value.get("data", "")), self.assets)
        else:
            on_stream = dict(zip(self.settings.team_names, self.settings.team_logos))
            logo = self.teams.get(name, on_stream.get(name, ""))
        return {**self.teams, name: logo}

    def set_names(self, names: list[str]) -> None:
        """Both team names, each with its registered logo, or the one it had on either side. A new name that is
        not registered has none: the last team's logo must not stay beside it."""
        logos = {**dict(zip(self.settings.team_names, self.settings.team_logos)), **self.teams}
        self.settings.team_logos = [logos.get(name, "") for name in names]
        self.settings.team_names = names
        self.send_settings()
        self.check_sides()

    def command(self, message: Any) -> None:
        if not isinstance(message, dict):
            return
        cmd, value = message.get("cmd"), message.get("value")
        if cmd == "send":
            for passed in self.gate.send(str(value)):
                self.delay.push(
                    passed, self.swung_at.pop(passed["id"])
                )  # the delay counts from the swing, not from the click
            self.send_status()
        elif cmd == "drop":
            if str(value) in self.gate.pending():
                self.card_log.settle(str(value), "dropped")
            self.gate.drop(str(value))
            self.swung_at.pop(str(value), None)
            self.send_status()
        elif cmd == "mode":
            self.gate.set_mode(str(value))
            self.settings.mode = self.gate.mode
            self.send_settings()
        elif cmd == "delay":
            delay = float(value)
            if not math.isfinite(delay) or not 0 <= delay <= MAX_DELAY_S:
                return
            self.settings.delay_s = delay
            self.warning = ""
            if not self.testing:
                self.delay.set_delay(self.settings.delay_s)
            self.send_settings()
        elif cmd == "display" and value in DISPLAYS:
            self.settings.display = value
            self.send_settings()
        elif cmd == "names" and isinstance(value, list) and len(value) == 2:
            self.set_names([clean_name(v) or old for v, old in zip(value, self.settings.team_names)])
        elif (
            cmd == "pick_team"
            and isinstance(value, dict)
            and value.get("side") in (0, 1)
            and value.get("name") in self.teams
        ):
            names = list(self.settings.team_names)
            names[value["side"]] = value["name"]
            self.set_names(names)
        elif cmd == "add_team" and isinstance(value, dict):
            name = clean_name(value.get("name"))
            self.change_teams(lambda: self.with_team(name, value))
            if name in self.settings.team_names:
                self.set_names(self.settings.team_names)
        elif cmd == "remove_team" and value in self.teams:
            self.change_teams(lambda: {name: logo for name, logo in self.teams.items() if name != value})
        elif cmd == "swap_sides":
            self.set_names(self.settings.team_names[::-1])
        elif cmd == "keep_sides":
            self.kept = self.names()
            self.check_sides()
        elif cmd == "overlay_rejuv":
            self.settings.overlay_rejuv = bool(value)
            self.send_settings()
        elif cmd == "note" and isinstance(value, dict) and value.get("kind") in NOTE_KINDS:
            self.save_note(value["kind"], str(value.get("text", ""))[:500])
        elif cmd == "sync" and self.last_tick is not None:
            feed = self.feed_state(time.monotonic())
            if feed["state"] == "late" and feed["behind_s"]:  # the clock of the feed is an old one
                error = f"the feed is {feed['behind_s']} s behind, so the delay would be wrong"
                broadcast(self.panels, encode({"type": "sync", "error": error}))
                return
            stream_s = parse_clock(value)
            if not math.isfinite(stream_s):
                return  # "nan" or "1e400" would be written to the notes as invalid JSON
            result = sync_offset(stream_s, self.last_tick["t_s"])
            broadcast(self.panels, encode({"type": "sync", **result}))
            self.save_note("sync", describe_offset(result["offset_s"]), **result)

    def match_clock(self, typed: Any) -> dict[str, Any]:
        """The stream shows this game time now: set the delay with which that second leaves now. The answer is
        for the page that asked: why nothing changed, or how far the stream is ahead of the feed."""
        now = time.monotonic()
        try:
            behind_s = self.stream_behind_s(typed, now)
        except ValueError as error:
            return {"type": "clock_matched", "error": str(error), "ahead_s": 0}
        self.command({"cmd": "delay", "value": max(0, round(behind_s))})
        return {"type": "clock_matched", "error": "", "ahead_s": max(0, round(-behind_s))}

    def stream_behind_s(self, typed: Any, now: float) -> float:
        """How far the stream that shows this game time is behind the feed. ValueError says why nobody can tell."""
        found = GAME_CLOCK.fullmatch(typed) if isinstance(typed, str) else None
        if not found:
            raise ValueError("Type the game clock, like 12:34.")
        t_s = int(found[1]) * 60 + int(found[2])
        feed = self.feed_state(now)
        if self.testing or self.last_tick is None or feed["state"] == "ended":
            raise ValueError("No match is live.")
        if feed["state"] == "late" and feed["behind_s"]:
            raise ValueError("The feed is late. Try again once it is back.")
        if self.clock.paused and t_s > self.last_tick["t_s"]:
            raise ValueError("The game is paused. Try again once it goes on.")
        came_at = self.clock.second_at(t_s)
        if came_at is None:
            raise ValueError("The feed does not have that second. Type a later time.")
        if abs(now - came_at) > MAX_DELAY_S:
            raise ValueError(f"That is over {MAX_DELAY_S} s away. Check the time.")
        return now - came_at

    def save_note(self, kind: str, text: str, **extra: float) -> None:
        """Append a note with game time, wall time, the current % and the last card; written at once. The
        panels hear that it is saved, or why it is not."""
        if self.notes is None:
            broadcast(self.panels, encode({"type": "note", "kind": kind, "error": "no live match is open"}))
            return
        tick, card = self.last_tick or {}, self.last_card or {}
        note = {
            "kind": kind,
            "text": text,
            "game_s": tick.get("t_s"),
            "wall_time": round(self.wall_clock(), 3),
            "p_team0": tick.get("p_team0"),
            "last_card": {"id": card["id"], "lines": card["card"]["lines"]} if card else None,
            **extra,
        }
        message = {"type": "note", **note}
        try:
            append_line(self.notes, encode(note))
        except (OSError, UnicodeEncodeError) as error:
            message = {"type": "note", "kind": kind, "error": reason(error)}
        broadcast(self.panels, encode(message))

    def release(self) -> None:
        """Send the overlays what the delay lets out, and keep what happens to its cards."""
        now = time.monotonic()
        self.follow_cards(now)  # a page that closed is free before the next card goes out
        out = self.delay.release(now)
        self.on_overlays.state(now, self.delay.delay_s)
        if self.on_overlays.late:
            self.tell_overlays(late=True)  # before a second they must not show
        for message in out:
            broadcast(self.overlays, encode(message))
            if message["type"] in ("tick", "rejuv"):
                self.on_stream[message["type"]] = message
            elif message["type"] == "end":
                self.on_stream = {}
                if "error" not in message:  # after a lost feed the game goes on
                    self.close_waiting()
            elif message["type"] == "swing":
                self.card_log.released(message["id"], now, self.overlays, patron=message.get("trigger") == "Patron")
        if not self.on_overlays.late:
            self.tell_overlays(late=False)
        self.follow_cards(now)
        self.send_status()

    def close_waiting(self) -> None:
        """The end of the game is on stream: a card sent now would come after it."""
        for card_id in self.gate.pending():
            self.gate.drop(card_id)
            self.swung_at.pop(card_id)
            self.card_log.settle(card_id, "not sent")

    def tell_overlays(self, late: bool) -> None:
        if late != self.told_late:
            self.told_late = late
            broadcast(self.overlays, encode(self.late_message()))

    def late_message(self) -> dict[str, Any]:
        return {"type": "late", "late": self.told_late}

    def follow_cards(self, now: float) -> None:
        self.card_log.update(
            now, self.overlays, NO_CARDS.get(self.settings.display), self.last_tick["t_s"] if self.last_tick else None
        )

    async def release_loop(self) -> None:
        while True:
            self.release()
            await asyncio.sleep(RELEASE_EVERY_S)

    async def handler(self, connection: ServerConnection) -> None:
        path = connection.request.path if connection.request else ""
        if path == "/panel":
            await connection.send(PAGES_MESSAGE)
            self.panels.add(connection)
            await connection.send(encode(self.settings_message()))
            await connection.send(encode(self.teams_message()))
            if self.sides:
                await connection.send(encode(self.sides_message()))
            history = self.history
            for message in history:
                if self.history is not history:
                    break  # another match began while this one was being sent
                await connection.send(encode(message))
            await connection.send(encode({"type": "status", **self.status()}))
            try:
                async for raw in connection:
                    try:
                        self.command(json.loads(raw))
                    except (ValueError, TypeError):
                        continue
            finally:
                self.panels.discard(connection)
        elif path == "/overlay":
            await connection.send(PAGES_MESSAGE)
            self.overlays.add(connection)
            await connection.send(encode(self.settings.public()))
            if self.test_card:
                broadcast([connection], encode({"type": "test_card", "card": self.test_card}))
            if self.told_late:
                broadcast([connection], encode(self.late_message()))
            for message in self.on_stream.values():  # broadcast does not wait, so no newer message gets in between
                broadcast([connection], encode(message))
            try:
                await connection.wait_closed()
            finally:
                self.overlays.discard(connection)


def allowed_origins(port: int) -> list[str | None]:
    """Who may open a WebSocket: our own pages (an OBS browser source is one, with the same address)
    and programs, which send no Origin. Any other website open in the browser could otherwise send
    panel commands and save files."""
    return [f"http://localhost:{port}", f"http://127.0.0.1:{port}", None]


def static_page(connection: ServerConnection, request: Request) -> Response | None:
    """Serve the frontend pages over plain HTTP; WebSocket paths go on to the handler."""
    if request.path in ("/panel", "/overlay"):
        return None
    url_path = request.path.split("?")[0]
    if url_path.startswith("/assets/"):
        return asset(connection, ASSETS, url_path.removeprefix("/assets/"), IMAGE_TYPES)
    if url_path.startswith("/fonts/"):
        return asset(connection, FONTS, url_path.removeprefix("/fonts/"), FONT_TYPES)
    name = PAGES.get(url_path)
    if name is None:
        return connection.respond(HTTPStatus.NOT_FOUND, "not found\n")
    path = FRONTEND / name
    headers = Headers({"Content-Type": CONTENT_TYPES[path.suffix], "Cache-Control": "no-store"})
    return Response(HTTPStatus.OK, "OK", headers, path.read_bytes())


def asset(connection: ServerConnection, folder: Path, name: str, types: dict[str, str]) -> Response:
    """A file from one frontend folder, by plain file name only."""
    path = folder / name
    if "/" in name or "\\" in name or name.startswith(".") or path.suffix not in types or not path.is_file():
        return connection.respond(HTTPStatus.NOT_FOUND, "not found\n")
    return Response(
        HTTPStatus.OK, "OK", Headers({"Content-Type": types[path.suffix], **ASSET_HEADERS}), path.read_bytes()
    )


def until_lost(messages: Iterable[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    """The messages, then an end message with the reason if they fail, whatever the failure."""
    try:
        yield from messages
    except Exception as error:
        traceback.print_exc()
        reason = error if isinstance(error, (GaveUp, OSError)) else repr(error)
        yield {"type": "end", "error": str(error) if isinstance(error, NotBack) else f"live feed lost: {reason}"}


def only_the_match(
    events: Iterable[RawEvent], publish: Callable[[dict[str, Any]], Any], trouble: Callable[[str], Any]
) -> Iterator[RawEvent]:
    """The events of the match, without what this program puts among them: a warning of the recording goes to
    the panel, and so does why the feed is lost."""
    for event in events:
        if event.name == WARNING:
            publish({"type": "warning", "text": event.data})
        elif event.name == TROUBLE:
            trouble(trying_again(event.data))
        else:
            yield event


class Screen(Protocol):
    """Where feed() sends a match: the server itself, or one match's way to it."""

    def names(self) -> tuple[str, str]: ...
    def heard(self, paused: bool | None = None, tick: int | None = None) -> None: ...
    def trouble(self, text: str) -> None: ...
    def seen(self, players: Players) -> None: ...
    def publish(self, message: dict[str, Any]) -> None: ...


def feed(
    server: Screen,
    loop: asyncio.AbstractEventLoop,
    events: Iterable[RawEvent],
    model: Model,
    config: SwingConfig,
    ratings: Ratings | None = None,
    from_s: float = 0,
) -> None:
    """Run the blocking pipeline in a thread and hand each message to the event loop. If the feed
    fails, the panel and overlay get an end message with the error instead of a frozen number. The cards
    before game second from_s count for the rules but are not sent."""

    def publish(message: dict[str, Any]) -> None:
        loop.call_soon_threadsafe(server.publish, message)

    def heard(paused: bool | None, tick: int | None) -> None:  # in the same queue: a second goes with its own tick
        with suppress(RuntimeError):  # the server is stopping: the next message ends the feed
            loop.call_soon_threadsafe(server.heard, paused, tick)

    def trouble(text: str) -> None:
        with suppress(RuntimeError):
            loop.call_soon_threadsafe(server.trouble, text)

    last_seen: Players | None = None

    def seen(players: Players) -> None:
        nonlocal last_seen
        if players != last_seen:
            last_seen = players
            with suppress(RuntimeError):
                loop.call_soon_threadsafe(server.seen, players)

    match = noted(only_the_match(events, publish, trouble), heard)
    try:
        for message in until_lost(pipeline(match, model, config, server.names, ratings, seen)):
            if message["type"] != "swing" or message["t_s"] >= from_s:
                publish(message)
    except RuntimeError:
        return  # the event loop closed: the server is stopping
    finally:
        if isinstance(events, Generator):
            events.close()  # a Core fell before the end of the feed: nobody follows it any more


async def serve_match(
    events: Iterable[RawEvent],
    model: Model,
    config: SwingConfig,
    settings: StreamSettings,
    port: int,
    notes: Path | None = None,
    ratings: Ratings | None = None,
    from_s: float = 0,
) -> None:
    server = StreamServer(settings, notes, teams_file=TEAMS_FILE, starting_teams=STARTING_TEAMS, assets=ASSETS)
    loop = asyncio.get_running_loop()
    async with serve(
        server.handler,
        "localhost",
        port,
        process_request=static_page,
        origins=allowed_origins(port),
        max_size=MAX_MESSAGE_BYTES,
    ):
        print(f"overlay: http://localhost:{port}/overlay.html  panel: http://localhost:{port}/panel.html")
        threading.Thread(target=feed, args=(server, loop, events, model, config, ratings, from_s), daemon=True).start()
        await server.release_loop()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Serve the swing overlay and caster panel.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--match-id", type=int, help="a live match")
    source.add_argument("--recording", type=Path, help="a recording, played at game speed")
    parser.add_argument("--broadcast-url", help="the live match's broadcast URL; skips spectating")
    parser.add_argument("--server", default=DEFAULT_SERVER, help="the deadlock-live-events server")
    parser.add_argument("--speed", type=float, default=1.0, help="replay speed for --recording")
    parser.add_argument(
        "--from",
        dest="from_s",
        type=parse_clock,
        default=0,
        metavar="12:34",
        help="with --recording: play from this game time, without the cards before it",
    )
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument(
        "--pregame",
        action="store_true",
        help="Night Shift odds: player ratings and the correction (Night Shift games only)",
    )
    parser.add_argument(
        "--ratings", type=Path, default=DEFAULT_RATINGS, help="player ratings, with --match-id and --pregame"
    )
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.from_s and not args.recording:
        parser.error("--from needs --recording")
    return args


def main() -> None:
    args = parse_args()
    ratings = None
    if args.recording:
        events: Iterable[RawEvent] = paced(read_recording(args.recording), args.speed, args.from_s)
        if args.pregame:
            ratings, note = ratings_for_recording(args.recording)
            if note:
                print(note)
    else:
        if args.pregame:
            ratings, note = live_night_shift_ratings(args.match_id, ratings=args.ratings)
            if note:
                print(note)
        try:
            events = live_events(broadcast_events_url(args.broadcast_url or spectate(args.match_id), args.server))
        except urllib.error.URLError as error:
            raise SystemExit(f"match {args.match_id}: {error}") from error
    try:
        asyncio.run(
            serve_match(
                events,
                load(args.model),
                load_config(),
                load_stream_settings(),
                args.port,
                ratings=ratings,
                from_s=args.from_s,
            )
        )
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
