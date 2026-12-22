"""`winprob start`: one program for the whole evening. It serves the start page, the panel and the overlay,
and the match viewer on its own port, and goes from one match to the next without a restart.

The start page's WebSocket is /start. It sends {"cmd": "open", "match_id", "night_shift", "teams", "confirmed"}
and {"cmd": "stop", "confirmed"}. It gets the settings, the state of the match, and a question when a click
needs a yes.
"""

import asyncio
import json
import threading
import time
import traceback
import urllib.request
import webbrowser
from collections.abc import Callable, Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from http import HTTPStatus
from http.client import HTTPException
from pathlib import Path
from typing import Any

from websockets.asyncio.server import ServerConnection, broadcast, serve
from websockets.datastructures import Headers
from websockets.http11 import Request, Response

from deadlock_winprob.broadcasts import ConfirmSpectate
from deadlock_winprob.delivery import encode, load_saved_settings
from deadlock_winprob.find_match import OTHER_GAME, Fetch, fetch, public_modes
from deadlock_winprob.live_events import TROUBLE, RawEvent, spectate
from deadlock_winprob.model import Model
from deadlock_winprob.pregame import LIST_UNREADABLE, Ratings, night_shift_ratings
from deadlock_winprob.stream_server import ASSETS, FRONTEND, MAX_MESSAGE_BYTES, StreamServer, allowed_origins, feed, static_page
from deadlock_winprob.teams import STARTING_TEAMS, clean_name
from deadlock_winprob.viewer import PORT as VIEWER_PORT
from deadlock_winprob.viewer import Files, Viewer, load_model
from deadlock_winprob.watch import (
    STOP_WAIT_S,
    WatchError,
    check_port_number,
    ensure_container,
    keep_ratings,
    port_problem,
    read_configs,
    recorded,
)

PORT = 8765
MARK = "X-Winprob"  # on the start page's answer, so a second start knows the first
PROBE_TIMEOUT_S = 2


class Ask(Exception):
    """A click that needs a yes first."""

    def __init__(self, what: str, text: str) -> None:
        super().__init__(text)
        self.what = what


class PortTaken(WatchError):
    def __init__(self, port: int, option: str, error: Exception) -> None:
        super().__init__(port_problem(port, option, error))
        self.port = port


@dataclass
class Match:
    match_id: int
    night_shift: bool
    teams: list[str] | None
    confirmed: set[str]
    state: str = "live"  # then "ended", or "lost" when the live feed gave up, with the reason in error
    error: str = ""
    why: str = ""  # its feed is lost for now: why, as the page says it
    again: bool = False  # Try again: the address it had, and never a new match of the 6 an hour
    ratings_note: str = ""
    warnings: list[str] = field(default_factory=list)  # what could not be saved, for the start page
    stop: threading.Event = field(default_factory=threading.Event)
    closed: threading.Event = field(default_factory=threading.Event)  # its recording is closed


class MatchScreen:
    """One match's way to the panel and the overlay, for feed(). Once another match has taken its place,
    what its feed still sends is dropped."""

    def __init__(self, start: "Start", match: Match) -> None:
        self.start, self.match = start, match

    def names(self) -> tuple[str, str]:
        return self.start.server.names()

    def heard(self, paused: bool | None = None, tick: int | None = None) -> None:
        if self.match is self.start.match:
            self.start.server.heard(paused, tick)

    def trouble(self, text: str) -> None:
        if self.match is self.start.match:
            self.match.why = text
            self.start.server.trouble(text)
            self.start.send_match()

    def publish(self, message: dict[str, Any]) -> None:
        if self.match is self.start.match:
            self.start.publish(message)


class Start:
    def __init__(
        self,
        files: Files | None = None,
        get: Fetch = fetch,
        get_url: Callable[[int], str] = spectate,
        feed: Callable[[str], Iterable[RawEvent]] | None = None,
        start_server: Callable[[], None] = ensure_container,
    ) -> None:
        self.files = files or Files()
        self.get, self.start_server = get, start_server
        self.viewer = Viewer(self.files, get, get_url, feed, start_server)
        self.config = self.viewer.config
        self.server: StreamServer | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.viewer_on = False
        self.match: Match | None = None  # the one on the panel and the overlay
        self.last_id: int | None = None  # the last match opened, also once it was stopped
        self.opening: Match | None = None  # the one that takes its place once it has opened
        self.tasks: set[asyncio.Task] = set()

    def match_message(self, error: str = "") -> dict[str, Any]:
        match, opening = self.match, self.opening
        return {
            "type": "match",
            "match_id": match and match.match_id,
            "state": match.state if match else "none",
            "opening": opening and opening.match_id,
            "ratings_note": match.ratings_note if match else "",
            "why": match.why if match else "",
            "error": error or (match.error if match else ""),
            "warnings": match.warnings if match else [],
            "viewer": self.viewer_on,
        }

    def send_match(self, error: str = "") -> None:
        broadcast(self.server.starts, encode(self.match_message(error)))

    def check_leaving(self, confirmed: set[str]) -> None:
        """Ask before the match on stream goes: live, or over but still behind the delay."""
        if self.match is None:
            return
        if self.match.state == "live" and "live" not in confirmed:
            raise Ask("live", f"Match {self.match.match_id} is still live. Leave it?")
        behind = self.server.behind_s(time.monotonic())
        if self.match.state != "live" and behind > 0 and not confirmed & {"live", "delay"}:
            raise Ask("delay", f"The stream is still {round(behind)} s behind match {self.match.match_id}. Its last cards would not show.")

    def open(self, client: ServerConnection, new: Match) -> None:
        """Opening takes a while, so it runs on its own. The match on stream plays on until it is done."""
        if self.match is not None and self.match.match_id == new.match_id and self.match.state == "live":
            self.cancel_opening()  # back to the match on stream
            self.send_match()
            return
        self.check_leaving(new.confirmed)
        self.cancel_opening()
        self.opening = new
        self.send_match()
        task = asyncio.create_task(self.start(client, new))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    def cancel_opening(self) -> None:
        if self.opening is not None:
            self.opening.stop.set()
            self.opening = None

    async def start(self, client: ServerConnection, new: Match) -> None:
        try:
            source = await asyncio.to_thread(self.prepare, new)
        except Exception as error:  # whatever went wrong, the page has to say it
            if new is not self.opening:
                return
            self.opening = None
            if isinstance(error, ConfirmSpectate):
                broadcast([client], encode({"type": "ask", "ask": "spectate", "text": str(error)}))
                self.send_match()
            else:
                self.send_match(f"Match {new.match_id} did not open: {error or type(error).__name__}")
            return
        if new is not self.opening:
            return
        self.opening = None
        self.leave()
        self.match = new
        self.server.reset(self.files.recordings / f"{new.match_id}.notes.jsonl", same_match=new.match_id == self.last_id)
        self.last_id = new.match_id
        if new.teams:
            self.server.set_names(new.teams)
        self.send_match()
        events, model, ratings = source
        args = (MatchScreen(self, new), self.loop, events, model, self.config, ratings)
        threading.Thread(target=feed, args=args, daemon=True).start()

    def prepare(self, new: Match) -> tuple[Iterable[RawEvent], Model, Ratings | None]:
        """Everything that must hold before a match opens, with the spectate last. Runs in a thread, and
        returns what feed() needs."""
        model = load_model(self.files.model)
        self.start_server()
        ratings = self.ratings(new)
        url = self.viewer.address(new.match_id, "spectate" in new.confirmed, new.stop, lambda text: self.warn(new, text), new.again)
        recording = self.files.recordings / f"{new.match_id}.jsonl.gz"
        if recording.exists():
            recording = self.files.recordings / f"{new.match_id}-{time.time_ns() // 1_000_000}.jsonl.gz"
        events = recorded(self.viewer.follow(url, new.stop), recording, new.stop, new.closed)
        return self.with_ratings_kept(events, new, ratings, recording), model, ratings

    def with_ratings_kept(self, events: Iterable[RawEvent], match: Match, ratings: Ratings | None, recording: Path) -> Iterator[RawEvent]:
        """The same events. The ratings are saved once the recording has its first one, so a match that
        never sends anything leaves no file behind."""
        waiting = ratings is not None
        for event in events:
            if waiting and event.name != TROUBLE:
                waiting = False
                if recording.exists():
                    keep_ratings(ratings, recording, lambda text: self.warn(match, text))
            yield event

    def warn(self, match: Match, text: str) -> None:
        """Tell the start page what could not be saved. Called from the threads that open and play a match."""

        def add() -> None:
            match.warnings.append(text)
            if match is self.match:
                self.send_match()

        with suppress(RuntimeError):  # the program is closing
            self.loop.call_soon_threadsafe(add)

    def ratings(self, new: Match) -> Ratings | None:
        try:
            mode = public_modes(self.get).get(new.match_id)
        except (OSError, HTTPException, ValueError, KeyError, TypeError):
            new.ratings_note = LIST_UNREADABLE if new.night_shift else ""
            return None
        if mode == OTHER_GAME:
            raise WatchError(f"it is {OTHER_GAME}, and the model only knows the normal one.")
        if not new.night_shift:
            return None
        try:
            ratings, new.ratings_note = night_shift_ratings(new.match_id, mode, self.files.history, self.files.ratings)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            new.ratings_note = "Night Shift odds stay off: the past results cannot be read, download them again."
            return None
        return ratings

    def publish(self, message: dict[str, Any]) -> None:
        self.server.publish(message)
        if message["type"] == "end":
            self.match.error = message.get("error", "")
            self.match.state, self.match.why = "lost" if self.match.error else "ended", ""
            self.send_match()

    def leave(self) -> None:
        if self.match is not None:
            self.match.stop.set()
            self.match = None

    def stop(self, confirmed: set[str]) -> None:
        """Stop the match that is opening if there is one, else the one on stream."""
        if self.opening is not None:
            self.cancel_opening()
        elif self.match is not None:
            self.check_leaving(confirmed)
            self.leave()
            self.server.reset(None, same_match=True)
        self.send_match()

    def command(self, client: ServerConnection, message: Any) -> None:
        confirmed = {str(c) for c in message.get("confirmed", [])}
        if message.get("cmd") == "open":
            match_id, teams = message["match_id"], message.get("teams")
            if type(match_id) is not int or match_id <= 0:
                raise ValueError(match_id)
            if teams is not None:
                if not isinstance(teams, list) or len(teams) != 2 or not all(isinstance(t, str) and clean_name(t) for t in teams):
                    raise ValueError(teams)
                teams = [clean_name(t) for t in teams]
            self.open(client, Match(match_id, message.get("night_shift") is not False, teams, confirmed))
        elif message.get("cmd") == "again":
            if self.match is not None and self.match.state == "lost" and self.opening is None:
                self.open(client, Match(self.match.match_id, self.match.night_shift, None, {"delay"}, again=True))
        elif message.get("cmd") == "stop":
            self.stop(confirmed)

    async def handler(self, client: ServerConnection) -> None:
        if client.request.path != "/start":
            await self.server.handler(client)
            return
        self.server.starts.add(client)
        try:
            await client.send(encode(self.server.settings_message()))
            await client.send(encode(self.match_message()))
            async for text in client:
                try:
                    self.command(client, json.loads(text))
                except Ask as ask:
                    await client.send(encode({"type": "ask", "ask": ask.what, "text": str(ask)}))
                except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
                    continue  # a malformed command
        finally:
            self.server.starts.discard(client)

    def page(self, connection: ServerConnection, request: Request) -> Response | None:
        path = request.path.partition("?")[0]
        if path == "/start":
            return None
        if path == "/":
            headers = Headers({"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store", MARK: "start"})
            return Response(HTTPStatus.OK, "OK", headers, (FRONTEND / "start.html").read_bytes())
        return static_page(connection, request)

    async def serve(self, port: int = PORT, viewer_port: int = VIEWER_PORT, ready: Callable[[], None] = lambda: None) -> None:
        self.loop = asyncio.get_running_loop()
        settings, warning = load_saved_settings(self.files.settings, self.files.stream_config)
        self.server = StreamServer(
            settings, None, teams_file=self.files.teams, starting_teams=STARTING_TEAMS, assets=ASSETS,
            settings_file=self.files.settings, warning=warning,
        )  # fmt: skip
        try:
            pages = await serve(
                self.handler, "localhost", port, origins=allowed_origins(port), process_request=self.page, max_size=MAX_MESSAGE_BYTES
            )
        except OSError as error:
            raise PortTaken(port, "--port", error) from error
        async with pages:
            try:
                await asyncio.gather(self.serve_viewer(viewer_port, ready), self.server.release_loop())
            finally:
                pages.close()  # no more clicks
                last = self.match
                self.cancel_opening()
                self.leave()
                if last is not None:
                    await asyncio.to_thread(last.closed.wait, STOP_WAIT_S)

    async def serve_viewer(self, port: int, ready: Callable[[], None]) -> None:
        """Run the viewer. Once it has started, a failure of its own ends it alone: the overlay goes on."""

        def started() -> None:
            self.viewer_on = True
            self.send_match()
            ready()

        try:
            await self.viewer.serve(port, started)
        except Exception as error:
            if not self.viewer_on:
                raise PortTaken(port, "--viewer-port", error) if isinstance(error, OSError) else error
            traceback.print_exc()
            print("warning: the viewer stopped; the overlay and the panel go on. Start again to get it back.")
            self.viewer_on = False
            self.send_match()


def already_running(port: int) -> bool:
    """Is it another `winprob start` that holds this port?"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=PROBE_TIMEOUT_S) as answer:
            return answer.headers.get(MARK) == "start"
    except (OSError, HTTPException):
        return False


def run_start(port: int = PORT, viewer_port: int = VIEWER_PORT, open_page: bool = True) -> None:
    url = f"http://localhost:{port}"

    def ready() -> None:
        print(f"start page: {url}  (Ctrl-C stops)")
        if open_page:
            webbrowser.open(url)

    check_port_number(port, "--port")
    check_port_number(viewer_port, "--viewer-port")
    read_configs()
    try:
        asyncio.run(Start().serve(port, viewer_port, ready))
    except PortTaken as error:
        if error.port != port or not already_running(port):
            raise
        print(f"already running: {url}")
        if open_page:
            webbrowser.open(url)
    except KeyboardInterrupt:
        pass
