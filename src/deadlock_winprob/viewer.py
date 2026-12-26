"""The match viewer: `winprob viewer`, then http://localhost:8780. A page to follow a match by its id,
with nothing on stream; it runs beside `winprob watch`.

One WebSocket carries everything. The page sends {"cmd": ...}: home, open, open_saved, stop, delay, teams.
The server sends the saved matches, teams and spectates left, the followed match with everything shown
so far, then its new messages. One match is followed at a time; opening another stops the first.
"""

import asyncio
import json
import math
import re
import threading
import time
import webbrowser
from collections.abc import Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass
from http import HTTPStatus
from http.client import HTTPException
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from websockets.asyncio.server import ServerConnection, broadcast, serve
from websockets.datastructures import Headers
from websockets.http11 import Request, Response

from deadlock_winprob.attribution import HERO_TIMES_S, draft_odds, hero_curves
from deadlock_winprob.broadcasts import BROADCAST_MAX_AGE_S, ConfirmSpectate, broadcast_for, open_broadcasts
from deadlock_winprob.container import ensure_container
from deadlock_winprob.delivery import STREAM_CONFIG, load_stream_settings
from deadlock_winprob.feed_clock import clock_of_same_match, noted
from deadlock_winprob.find_match import HEROES_CACHE, OTHER_GAME, hero_names, public_modes
from deadlock_winprob.live_events import (
    RawEvent,
    broadcast_events_url,
    live_events,
    read_recording,
    spectate,
    until_stopped,
)
from deadlock_winprob.live_runner import DEFAULT_MODEL, paced
from deadlock_winprob.model import Model, load
from deadlock_winprob.portraits import PORTRAITS, Portraits
from deadlock_winprob.preflight import WatchError, check_port_number
from deadlock_winprob.pregame import (
    DEFAULT_HISTORY,
    DEFAULT_RATINGS,
    LIST_UNREADABLE,
    night_shift_ratings,
    ratings_for_recording,
)
from deadlock_winprob.recorder import RECORDINGS
from deadlock_winprob.spectates import SPECTATE_LOG, spectates_left
from deadlock_winprob.stream_server import ASSETS, CONTENT_TYPES, FONT_TYPES, FONTS, FRONTEND, PAGES_MESSAGE, asset
from deadlock_winprob.swings import load_config
from deadlock_winprob.teams import IMAGE_TYPES, STARTING_TEAMS, TEAMS_FILE, load_teams
from deadlock_winprob.viewer_session import (
    MAX_DELAY_S,
    Heard,
    Publish,
    Roster,
    Session,
    load_session,
    load_settings,
    run_feed,
    save_settings,
    saved_sessions,
)
from deadlock_winprob.web import Fetch, fetch

PORT = 8780
PAGES = {  # path -> file in frontend/; dial.css and dial.js are also the overlay's and the panel's
    "/": "viewer/index.html",
    **{f"/{name}": f"viewer/{name}" for name in ("style.css", "app.js", "chart.js")},
    **{f"/{name}": name for name in ("dial.css", "dial.js")},
}
SAMPLES = FRONTEND.parent / "samples"
RELEASE_EVERY_S = 0.25
TRAIN = "`uv run python -m deadlock_winprob.train_model`"


@dataclass
class Files:
    """Every file outside the code, so a test can point them at a temporary folder."""

    model: Path = DEFAULT_MODEL
    heroes: Path = HEROES_CACHE
    ratings: Path = DEFAULT_RATINGS
    history: Path = DEFAULT_HISTORY
    spectate_log: Path = SPECTATE_LOG
    sessions: Path = RECORDINGS / "viewer"
    samples: Path = SAMPLES
    portraits: Path = PORTRAITS
    teams: Path = TEAMS_FILE
    recordings: Path = RECORDINGS
    settings: Path = TEAMS_FILE.with_name("stream.json")
    stream_config: Path = STREAM_CONFIG


def load_model(path: Path) -> Model:
    if not path.exists():
        raise FileNotFoundError(f"No model at {path}: train one with {TRAIN}.")
    try:
        return load(path)
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(
            f"The model at {path} does not fit this version of the code: train it again with {TRAIN}."
        ) from error


class Viewer:
    def __init__(
        self,
        files: Files | None = None,
        get: Fetch = fetch,
        get_url: Callable[[int], str] = spectate,
        feed: Callable[[str], Iterable[RawEvent]] | None = None,
        start_server: Callable[[], None] = ensure_container,
    ) -> None:
        self.files = files or Files()
        self.get = get
        self.get_url = get_url
        self.feed = feed
        self.start_server = start_server
        self.config = load_config()
        self.icons = load_stream_settings().icons  # what fell -> its picture, as on the stream card
        self.portraits = Portraits(self.files.portraits, get)
        self.clients: set[ServerConnection] = set()
        self.session: Session | None = None
        self.opening: set[asyncio.Task] = set()
        self.spectating = threading.Lock()  # one at a time, so the count of the hour is right
        self.addresses: dict[int, tuple[str, float]] = {}  # match id -> address already obtained here, and when
        self.delay_s, self.closed = load_settings(self.files.sessions)  # closed: when each saved match ended

    def teams(self) -> dict[str, str]:
        """The caster panel's team list, read each time: a team added there shows on the next refresh."""
        return load_teams(self.files.teams, STARTING_TEAMS)

    def home_message(self) -> dict[str, Any]:
        saved = [m for m in saved_sessions(self.files.sessions) if not self.held(self.files.sessions / m["name"])]
        samples = [{**sample, "sample": True} for sample in saved_sessions(self.files.samples)]
        return {
            "type": "home",
            "spectates_left": spectates_left(time.time(), self.files.spectate_log),
            "saved": saved + samples,
            "teams": self.teams(),
            "icons": self.icons,
            "threshold_pts": self.config.threshold_pts,
        }

    def send_home(self) -> None:
        broadcast(self.clients, json.dumps(self.home_message()))

    def header(self, match_id: int, pregame: bool) -> dict[str, Any]:
        return {
            "type": "match",
            "match_id": match_id,
            "mode": None,  # its mode in the public match list, None if it is not listed or the list was not read
            "opened_at": time.time(),
            "teams": ["", ""],  # the team picked for each side, "" for Amber or Sapphire
            "asked_ratings": pregame,
            "ratings": False,
            "ratings_note": "",
            "state": "connecting",
            "error": None,
        }

    def prepare(
        self, session: Session, pregame: bool, confirmed: bool, recording: Path | None, speed: float
    ) -> Callable[[Publish, Heard], None]:
        """Everything that must hold before a match is followed, with the spectate last. Runs in a
        thread and returns the function that runs the feed."""
        header = session.header
        match_id = header["match_id"]
        model = load_model(self.files.model)
        if recording is None:
            self.start_server()
        heroes = hero_names(self.get, self.files.heroes)
        ratings = None
        listed = True
        if recording is None:
            try:
                header["mode"] = public_modes(self.get).get(match_id)
            except (OSError, HTTPException, ValueError, KeyError, TypeError):
                listed = False
            if header["mode"] == OTHER_GAME:
                raise WatchError(f"This match is {OTHER_GAME}: the model only knows the normal one.")
        if pregame and recording is not None:
            ratings, header["ratings_note"] = ratings_for_recording(recording, self.files.history)
        elif pregame and listed:
            ratings, header["ratings_note"] = night_shift_ratings(
                match_id, header["mode"], self.files.history, self.files.ratings
            )
        elif pregame:
            header["ratings_note"] = LIST_UNREADABLE
        header["ratings"] = ratings is not None
        if recording is not None:
            events = paced(read_recording(recording), speed)
        else:
            events = self.follow(self.address(match_id, confirmed, session.stop), session.stop)
        return lambda publish, heard: run_feed(
            noted(events, heard), model, self.config, ratings, Roster(heroes), session.stop, publish
        )

    def follow(self, url: str, stop: threading.Event) -> Iterable[RawEvent]:
        """The live events of a broadcast, until stop is set."""
        if self.feed is not None:
            return self.feed(url)
        return until_stopped(lambda left: live_events(broadcast_events_url(url), left, self.start_server), stop)

    def address(
        self,
        match_id: int,
        confirmed: bool,
        stop: threading.Event,
        warn: Callable[[str], None] = lambda text: None,
        again: bool = False,
    ) -> str:
        """The broadcast address of a match: one already open, one obtained here before, else a spectate.
        warn hears about a spectate that could not be counted. again: a match that was open here, whose
        address is used whatever its age, so it never takes a spectate."""
        try:
            broadcasts = open_broadcasts(self.get)
        except (OSError, HTTPException, ValueError, TypeError):
            broadcasts = {}
        with self.spectating:
            if stop.is_set():
                raise WatchError("Stopped before it was opened.")
            now = time.time()
            held = {m: url for m, (url, at) in self.addresses.items() if again or now - at < BROADCAST_MAX_AGE_S}
            url = broadcast_for(
                match_id, held | broadcasts, self.files.spectate_log, now, confirmed, self.get_url, warn
            )
            if match_id not in held:
                self.addresses[match_id] = (url, now)
            return url

    def open(
        self,
        match_id: int,
        pregame: bool = False,
        confirmed: bool = False,
        recording: Path | None = None,
        speed: float = 1.0,
    ) -> None:
        """Follow a match in place of the current one. Opening takes a while (container, spectate), so
        it runs on its own: a stop or another match must get through meanwhile."""
        current = self.session
        if (
            current is not None
            and current.header["match_id"] == match_id
            and (not current.stop.is_set() or self.ended_unseen())
        ):
            return
        session = Session(self.header(match_id, pregame), None if recording else self.files.sessions, self.delay_s)
        if (
            current is not None
            and current.header["match_id"] == match_id
            and current.path is not None
            and recording is None
        ):
            session.measure_with(clock_of_same_match(current.clock))
        self.replace(session)
        if session.path in self.closed:  # the time of a match whose file was deleted
            del self.closed[session.path]
            save_settings(self.files.sessions, self.delay_s, self.closed)
        task = asyncio.create_task(self.start(session, pregame, confirmed, recording, speed))
        self.opening.add(task)
        task.add_done_callback(self.opening.discard)

    def replace(self, session: Session) -> None:
        """Show another match, and stop the one followed so far."""
        self.stop()
        self.keep_closing_time()
        self.session = session
        self.send_session()

    async def start(
        self, session: Session, pregame: bool, confirmed: bool, recording: Path | None, speed: float
    ) -> None:
        try:
            run = await asyncio.to_thread(self.prepare, session, pregame, confirmed, recording, speed)
        except Exception as error:  # whatever went wrong, the page has to say it instead of "Connecting"
            if session.stop.is_set():
                return  # nobody waits for it any more
            session.close()
            state = "confirm" if isinstance(error, ConfirmSpectate) else "error"
            session.header.update(state=state, error=str(error) or type(error).__name__)
            self.send_session()
            return
        if session.stop.is_set():
            return  # stopped, or replaced by another match, while it was opening
        session.header["state"] = "live"
        self.send_session()
        self.send_home()
        loop = asyncio.get_running_loop()

        def publish(message: dict[str, Any]) -> None:
            try:
                loop.call_soon_threadsafe(session.publish, message, time.monotonic())
            except RuntimeError:
                session.stop.set()  # the server is closing

        def heard(paused: bool | None, tick: int | None) -> None:  # in the same queue: a second goes with its own tick
            with suppress(RuntimeError):  # the server is closing: the next message stops the feed
                loop.call_soon_threadsafe(session.heard, time.monotonic(), paused, tick)

        threading.Thread(target=run, args=(publish, heard), daemon=True).start()

    def keep_closing_time(self) -> None:
        """Save when the followed match ended: a restart must not show its result early."""
        session = self.session
        if session is None or session.closed_at is None or session.path is None:
            return
        if self.closed.get(session.path) != session.closed_at and session.path.exists():
            self.closed[session.path] = session.closed_at
            save_settings(self.files.sessions, self.delay_s, self.closed)

    def held(self, path: Path) -> bool:
        """Is this saved match still followed, or its end still behind the spoiler delay? Its file
        already holds what the page may not show yet. A match cut by a crash has no closing time, only
        the last write to its file."""
        if self.session is not None and self.session.path == path and not self.session.stop.is_set():
            return True
        closed_at = self.closed[path] if path in self.closed else path.stat().st_mtime
        return abs(time.time() - closed_at) < self.delay_s  # abs: a clock set back must not hide it for ever

    def open_saved(self, name: str) -> None:
        """Open a match watched before, or a sample. Teams picked on a sample are not written to it."""
        if "/" in name or "\\" in name or not name.endswith(".jsonl"):
            return
        saved = self.files.sessions / name
        if saved.is_file():
            if self.held(saved):
                return
            if saved not in self.closed:  # before the teams picked on it change its last write
                self.closed[saved] = saved.stat().st_mtime
                save_settings(self.files.sessions, self.delay_s, self.closed)
            self.replace(load_session(saved))
        elif (self.files.samples / name).is_file():
            self.replace(load_session(self.files.samples / name, keep_teams=False))

    def stop(self) -> None:
        if self.session is None or (self.session.stop.is_set() and not self.ended_unseen()):
            return
        if not self.session.stop.is_set():
            self.session.publish({"type": "end", "error": "Stopped here."}, time.monotonic())
        self.session.header["stopping"] = True
        broadcast(self.clients, json.dumps({"type": "stopping"}))

    def ended_unseen(self) -> bool:
        """The match is over, but only behind the spoiler delay. The page must behave as if it were live."""
        session = self.session
        return (
            session is not None
            and session.stop.is_set()
            and bool(session.delay.waiting)
            and not session.header.get("stopping")
        )

    def session_message(self) -> dict[str, Any]:
        session = self.session
        return {
            "type": "session",
            "header": session and session.header,
            "messages": session.shown if session else [],
            "feed": session and session.feed,
            "delay_s": self.delay_s,
        }

    def send_session(self) -> None:
        broadcast(self.clients, json.dumps(self.session_message()))

    def set_delay(self, value: Any) -> None:
        delay = float(value)
        if math.isfinite(delay) and 0 <= delay <= MAX_DELAY_S:
            self.delay_s = delay
            save_settings(self.files.sessions, self.delay_s, self.closed)
            if self.session is not None:
                self.session.delay.set_delay(delay)
            broadcast(self.clients, json.dumps({"type": "delay", "delay_s": delay}))

    def set_teams(self, names: Any) -> None:
        """The team on each side, "" for Amber or Sapphire. A name that is not in the list, or already
        on the other side, counts as none."""
        if self.session is None or not isinstance(names, list) or len(names) != 2:
            return
        teams = self.teams()
        first, second = (name if isinstance(name, str) and name in teams else "" for name in names)
        self.session.set_teams([first, "" if second == first else second])
        broadcast(self.clients, json.dumps({"type": "teams", "names": self.session.header["teams"]}))

    def hero_message(self, teams: list[list[str]]) -> dict[str, Any]:
        """What the model gives the heroes of each team when the game is level. A hero it does not know has
        no points, and then there is no total."""
        model = load_model(self.files.model)
        names = hero_names(self.get, self.files.heroes)
        curves = dict(hero_curves(model, names))
        ids = {name: hero_id for hero_id, name in names.items() if name in curves}
        known = all(name in ids for team in teams for name in team)
        return {
            "type": "heroes",
            "teams": teams,
            "minutes": [t_s // 60 for t_s in HERO_TIMES_S],
            "points": {name: curves[name] for team in teams for name in team if name in ids},
            "together": draft_odds(model, *([ids[name] for name in team] for team in teams)) if known else None,
        }

    async def release_loop(self) -> None:
        while True:
            self.keep_closing_time()
            if self.session is not None and (messages := self.session.release(time.monotonic())):
                broadcast(self.clients, json.dumps({"type": "messages", "messages": messages}))
                if messages[-1]["type"] == "end":
                    self.send_home()  # it can be opened again from now on
            await asyncio.sleep(RELEASE_EVERY_S)

    # Connections

    async def command(self, client: ServerConnection, message: dict[str, Any]) -> None:
        cmd = message.get("cmd")
        if cmd == "home":
            await client.send(json.dumps(self.home_message()))
        elif cmd == "open":
            self.open(int(message["match_id"]), message.get("pregame") is True, message.get("confirmed") is True)
        elif cmd == "open_saved":
            self.open_saved(str(message["name"]))
        elif cmd == "stop":
            self.stop()
        elif cmd == "delay":
            self.set_delay(message["value"])
        elif cmd == "teams":
            self.set_teams(message["names"])
        elif cmd == "heroes":
            amber, sapphire = message["teams"]
            with suppress(OSError, HTTPException):  # no model or no hero names: the heroes cannot be clicked
                await client.send(json.dumps(await asyncio.to_thread(self.hero_message, [list(amber), list(sapphire)])))

    async def handler(self, client: ServerConnection) -> None:
        await client.send(PAGES_MESSAGE)
        self.clients.add(client)
        try:
            await client.send(json.dumps(self.session_message()))
            async for text in client:
                try:
                    message = json.loads(text)
                    if isinstance(message, dict):
                        await self.command(client, message)
                except (KeyError, TypeError, ValueError, OverflowError):
                    continue  # a malformed command
        finally:
            self.clients.discard(client)

    async def serve(self, port: int = PORT, ready: Callable[[], None] = lambda: None) -> None:
        # Only the viewer's own page may connect: another site open in the browser must not be able
        # to spend a spectate.
        origins = [f"http://localhost:{port}", f"http://127.0.0.1:{port}"]
        async with serve(self.handler, "localhost", port, origins=origins, process_request=self.page):
            ready()
            try:
                await self.release_loop()
            finally:
                self.keep_closing_time()
                if self.session is not None:
                    self.session.stop.set()  # a match still opening must not take a spectate now

    async def page(self, connection: ServerConnection, request: Request) -> Response | None:
        path = unquote(request.path.partition("?")[0])
        if path == "/ws":
            return None
        if path.startswith("/portrait/"):
            image = await asyncio.to_thread(self.portraits.image, path.removeprefix("/portrait/"))
            if image is None:
                return connection.respond(HTTPStatus.NOT_FOUND, "not found\n")
            return Response(
                HTTPStatus.OK, "OK", Headers({"Content-Type": "image/webp", "Cache-Control": "max-age=86400"}), image
            )
        if path.startswith("/assets/"):
            return asset(connection, ASSETS, path.removeprefix("/assets/"), IMAGE_TYPES)
        if path.startswith("/fonts/"):
            return asset(connection, FONTS, path.removeprefix("/fonts/"), FONT_TYPES)
        if path not in PAGES:
            return connection.respond(HTTPStatus.NOT_FOUND, "not found\n")
        file = FRONTEND / PAGES[path]
        headers = {
            "Content-Type": CONTENT_TYPES[file.suffix],
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'self'",
        }
        return Response(HTTPStatus.OK, "OK", Headers(headers), file.read_bytes())


def run_viewer(
    port: int = PORT, open_page: bool = True, recording: Path | None = None, speed: float = 1.0, pregame: bool = False
) -> None:
    """Serve the viewer until Ctrl-C. A recording starts playing at once; a live match is opened from the page."""
    check_port_number(port, "--port")
    viewer = Viewer()
    url = f"http://localhost:{port}"

    def ready() -> None:
        print(f"viewer: {url}  (Ctrl-C stops)")
        if open_page:
            webbrowser.open(url)

    async def run() -> None:
        if recording is not None:
            found = re.search(r"\d+", recording.name)
            viewer.open(int(found.group()) if found else 0, pregame, recording=recording, speed=speed)
        await viewer.serve(port, ready)

    with suppress(KeyboardInterrupt):
        asyncio.run(run())
