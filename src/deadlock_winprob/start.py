"""`winprob start`: one program for the whole evening. It serves the start page, the panel and the overlay,
and the match viewer on its own port, and goes from one match to the next without a restart.

The start page's WebSocket is /start. It sends {"cmd": "open", "match_id", "night_shift", "teams", "confirmed"},
{"cmd": "stop", "teams", "confirmed"}, with teams only when they were picked for the next match, and the commands
of the tests, the public matches, the panel and what is missing ({"cmd": "setup"}, see first_run.py). It gets
the settings, the state of the match, and a question when a click needs a yes.
"""

import asyncio
import json
import threading
import time
import traceback
import urllib.request
import webbrowser
from collections.abc import Callable, Coroutine, Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from http import HTTPStatus
from http.client import HTTPException
from pathlib import Path
from typing import Any

from websockets.asyncio.server import ServerConnection, broadcast, serve
from websockets.datastructures import Headers
from websockets.http11 import Request, Response

from deadlock_winprob import first_run
from deadlock_winprob.broadcasts import ConfirmSpectate
from deadlock_winprob.container import ensure_container
from deadlock_winprob.delivery import encode, load_saved_settings
from deadlock_winprob.find_match import OTHER_GAME, active_matches, hero_names, public_modes, top
from deadlock_winprob.first_run import UPDATED, Setup
from deadlock_winprob.live_events import TROUBLE, RawEvent, spectate
from deadlock_winprob.live_runner import Players
from deadlock_winprob.model import Model
from deadlock_winprob.preflight import WatchError, check_port_number, port_problem, read_configs
from deadlock_winprob.pregame import (
    LIST_UNREADABLE,
    MIN_RATED,
    NightShiftRatings,
    Ratings,
    night_shift_ratings,
    read_history,
)
from deadlock_winprob.recorder import keep_ratings, recorded
from deadlock_winprob.sides import last_teams
from deadlock_winprob.spectates import spectates_left
from deadlock_winprob.static_files import ASSETS, FRONTEND, PAGES_MESSAGE, allowed_origins, static_page
from deadlock_winprob.stream_server import (
    MAX_MESSAGE_BYTES,
    PORT,
    StreamServer,
    feed,
)
from deadlock_winprob.teams import STARTING_TEAMS, clean_name
from deadlock_winprob.viewer import PORT as VIEWER_PORT
from deadlock_winprob.viewer import Files, Viewer, load_model
from deadlock_winprob.watch import STOP_WAIT_S
from deadlock_winprob.web import Fetch, fetch

PUBLIC_MATCH = "Off: public match"
MARK = "X-Winprob"  # on the start page's answer, so a second start knows the first
PROBE_TIMEOUT_S = 2
TEST_CARD_S = 60
SAMPLE_SPEED = 8
SAMPLE_MESSAGES = ("tick", "event", "swing", "rejuv", "urn", "gap", "end")
PANEL_COMMANDS = ("delay", "pick_team", "add_team", "remove_team", "swap_sides", "keep_sides")
STATUS_EVERY_S = 0.25
# The tallest card there can be, with a team above its header, a credit and two rows, so that every other one fits
# where it stands.
TEST_CARD = {
    "type": "swing", "id": "test", "test": True, "t_s": 1712,
    "before": 0.42, "after": 0.58, "flat": False, "trigger": None,
    "card": {
        "team": 0, "header": "Test Card", "cause": "Comeback", "icon": "Comeback", "header_team": 0,
        "credit": {"team": 0, "text": "has this place"},
        "rows": [{"label": "Souls", "text": ["+10.4k", "+9.6k"]}, {"label": "Kills", "text": ["+4", "+2"]}],
    },
}  # fmt: skip


class Ask(Exception):
    """A click that needs a yes first."""

    def __init__(self, what: str, text: str) -> None:
        super().__init__(text)
        self.what = what


class Refused(Exception):
    """A click that does nothing now, and why."""


class Updated(Exception):
    """The files of this program are new: it ends, to be started again."""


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
    night_shift_says: str = ""  # what the switch really does
    ratings: NightShiftRatings | None = None
    last_teams: dict[int, str] = field(default_factory=dict)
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

    def seen(self, players: Players) -> None:
        if self.match is self.start.match:
            self.start.server.seen(players)
            self.start.count_known(self.match, players)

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
        setup: Setup | None = None,
    ) -> None:
        self.files = files or Files()
        self.setup = setup  # None: nothing is said about what is missing
        self.setup_message: dict[str, Any] | None = None
        self.exit_code = 0
        self.get, self.start_server = get, start_server
        self.viewer = Viewer(self.files, get, get_url, feed, self.start_feed)
        self.config = self.viewer.config
        self.server: StreamServer | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.viewer_on = False
        self.match: Match | None = None  # the one on the panel and the overlay
        self.last_id: int | None = None  # the last match opened, also once it was stopped
        self.opening: Match | None = None  # the one that takes its place once it has opened
        self.tasks: set[asyncio.Task] = set()
        self.viewer_port = VIEWER_PORT
        self.hide_card: asyncio.TimerHandle | None = None
        self.last_status: dict[str, Any] | None = None

    def match_message(self, error: str = "") -> dict[str, Any]:
        match, opening = self.match, self.opening
        real = opening or (match if match and match.state != "sample" else None)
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
            "viewer_port": self.viewer_port,
            "night_shift": match.night_shift_says if match else "",
            "night_shift_on": real.night_shift if real else None,  # where the switch was
        }

    def spectates_left(self) -> int | None:
        """None if the log cannot be read: the page then leaves the number out."""
        try:
            return spectates_left(time.time(), self.files.spectate_log)
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def status(self) -> dict[str, Any]:
        return {
            "type": "status",
            "overlays": len(self.server.overlays),
            "spectates_left": self.spectates_left(),
            "test_card": self.server.test_card is not None,
            "feed": self.server.feed_state(time.monotonic())["state"],
        }

    def send_status(self) -> None:
        """To the start pages, when it changed."""
        status = self.status()
        if status != self.last_status:
            self.last_status = status
            broadcast(self.server.starts, encode(status))

    async def status_loop(self) -> None:
        while True:
            self.send_status()
            await asyncio.sleep(STATUS_EVERY_S)

    def start_feed(self) -> None:
        """Before any match opens, here or in the viewer."""
        if self.setup is not None and (why := self.setup.in_the_way()):
            raise WatchError(why)
        self.start_server()

    async def setup_loop(self) -> None:
        """Tell the start pages what is missing before a live match, and end the program after an update."""
        while True:
            if self.setup is not None and self.server.starts:
                try:
                    lines = await asyncio.to_thread(self.setup.check, self.in_a_match() or self.in_the_viewer())
                except Exception:  # looked at again soon; it must not end a broadcast
                    traceback.print_exc()
                    lines = self.setup_message["lines"] if self.setup_message else []
                if self.setup.updated:
                    raise Updated
                if self.setup_message is None or lines != self.setup_message["lines"]:
                    self.setup_message = {"type": "setup", "lines": lines}
                    broadcast(self.server.starts, encode(self.setup_message))
            await asyncio.sleep(first_run.CHECK_EVERY_S)

    def count_known(self, match: Match, players: Players) -> None:
        """Say how many of the players the ratings know."""
        accounts = [account for side in players for account in side]
        if match.ratings is None or match.ratings.public or not accounts:
            return
        known = sum(account in match.ratings.players for account in accounts)
        on = match.ratings.applied or known >= MIN_RATED
        match.night_shift_says = (
            f"On: {known} of {len(accounts)} players known" if on else f"Off: only {known} players known"
        )
        self.send_match()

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
            raise Ask(
                "delay",
                f"The stream is still {round(behind)} s behind match {self.match.match_id}. "
                "Its last cards would not show.",
            )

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
        self.run_beside(self.start(client, new))

    def run_beside(self, work: Coroutine[Any, Any, None]) -> None:
        """Do this while everything else goes on. The set keeps the task alive until it is done."""
        task = asyncio.create_task(work)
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
        self.server.reset(
            self.files.recordings / f"{new.match_id}.notes.jsonl", same_match=new.match_id == self.last_id
        )
        self.last_id = new.match_id
        if new.teams:
            self.server.set_names(new.teams)
        events, model, ratings = source
        new.ratings, self.server.last_teams = ratings, new.last_teams
        self.send_match()
        self.send_status()
        args = (MatchScreen(self, new), self.loop, events, model, self.config, ratings)
        threading.Thread(target=feed, args=args, daemon=True).start()

    def prepare(self, new: Match) -> tuple[Iterable[RawEvent], Model, Ratings | None]:
        """Everything that must hold before a match opens, with the spectate last. Runs in a thread, and
        returns what feed() needs."""
        model = load_model(self.files.model)
        self.start_feed()
        ratings = self.ratings(new)
        with suppress(OSError, ValueError, KeyError, TypeError, AttributeError):  # then nothing is said about the sides
            new.last_teams = last_teams(read_history(self.files.history))
        url = self.viewer.address(
            new.match_id, "spectate" in new.confirmed, new.stop, lambda text: self.warn(new, text), new.again
        )
        recording = self.files.recordings / f"{new.match_id}.jsonl.gz"
        if recording.exists():
            recording = self.files.recordings / f"{new.match_id}-{time.time_ns() // 1_000_000}.jsonl.gz"
        events = recorded(self.viewer.follow(url, new.stop), recording, new.stop, new.closed)
        return self.with_ratings_kept(events, new, ratings, recording), model, ratings

    def with_ratings_kept(
        self, events: Iterable[RawEvent], match: Match, ratings: Ratings | None, recording: Path
    ) -> Iterator[RawEvent]:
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
            new.night_shift_says = "Off: the public match list could not be checked" if new.night_shift else "Off"
            return None
        if mode == OTHER_GAME:
            raise WatchError(f"it is {OTHER_GAME}, and the model only knows the normal one.")
        if not new.night_shift:
            new.night_shift_says = "Off"
            return None
        try:
            ratings, new.ratings_note = night_shift_ratings(new.match_id, mode, self.files.history, self.files.ratings)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            new.ratings_note = "Night Shift odds stay off: the past results cannot be read, download them again."
            new.night_shift_says = "Off: the past results cannot be read"
            return None
        private = mode in (None, "PrivateLobby")
        new.night_shift_says = (
            "Waiting for the players" if ratings else "Off: no past results yet" if private else PUBLIC_MATCH
        )
        return ratings

    def publish(self, message: dict[str, Any]) -> None:
        self.server.publish(message)
        if message["type"] == "tick":
            if (
                self.match.ratings is not None
                and self.match.ratings.public
                and self.match.night_shift_says != PUBLIC_MATCH
            ):
                self.match.night_shift_says = PUBLIC_MATCH  # the feed says so, whatever the list and the players say
                self.send_match()
            broadcast(self.server.starts, encode({"type": "clock", "t_s": message["t_s"]}))
        if message["type"] == "end":
            self.match.error = message.get("error", "")
            self.match.state, self.match.why = "lost" if self.match.error else "ended", ""
            self.send_match()

    def leave(self) -> None:
        if self.match is not None:
            self.match.stop.set()
            self.match = None

    def stop(self, confirmed: set[str], teams: list[str] | None) -> None:
        """Stop the match that is opening if there is one, else the one on stream. Then nothing is on stream,
        so the teams picked for the next match can take their place."""
        if self.opening is not None:
            self.cancel_opening()
        elif self.match is not None:
            self.check_leaving(confirmed)
            self.leave()
            self.server.reset(None, same_match=True)
            if teams:
                self.server.set_names(teams)
        self.send_match()

    def show_test_card(self, on: bool) -> None:
        if on:
            self.refuse_in_a_match()
        if self.hide_card is not None:
            self.hide_card.cancel()
        self.hide_card = self.loop.call_later(TEST_CARD_S, self.show_test_card, False) if on else None
        self.server.show_test_card(TEST_CARD if on else None)
        self.send_status()

    def in_a_match(self) -> bool:
        return self.opening is not None or (self.match is not None and self.match.state != "sample")

    def in_the_viewer(self) -> bool:
        """Is a live match open there? It uses the live feed too."""
        return self.viewer.session is not None and not self.viewer.session.stop.is_set()

    def refuse_in_a_match(self) -> None:
        if self.in_a_match():
            raise Refused("Not while a match is open: stop it first.")

    def play_sample(self) -> None:
        """The recorded match, on the panel and the overlay."""
        self.refuse_in_a_match()
        found = sorted(self.files.samples.glob("*.jsonl"))
        if not found:
            raise Refused("The recorded match is not on this computer.")
        try:
            messages = [json.loads(line) for line in found[0].read_text(encoding="utf-8").splitlines()]
        except (OSError, ValueError):
            raise Refused("The recorded match cannot be read.") from None
        self.leave()
        self.match, self.last_id = Match(int(found[0].stem), False, None, set(), state="sample"), None
        self.match.closed.set()  # it has no recording
        self.server.reset(None, testing=True)
        self.send_match()
        self.run_beside(self.follow_sample(self.match, [m for m in messages if m["type"] in SAMPLE_MESSAGES]))

    async def follow_sample(self, match: Match, messages: list[dict[str, Any]]) -> None:
        began, first_s = time.monotonic(), next(m["t_s"] for m in messages if m["type"] == "tick")
        for message in messages:
            if message["type"] == "tick":
                await asyncio.sleep(max(0, began + (message["t_s"] - first_s) / SAMPLE_SPEED - time.monotonic()))
            if match is not self.match:
                return
            self.server.publish(message)
        self.match = None
        self.send_match()

    async def send_public(self, client: ServerConnection) -> None:
        """The public matches with the highest score. Reading the list takes no new match."""
        try:
            matches, error = await asyncio.to_thread(self.public_matches), ""
        except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError):
            matches, error = [], "The public matches could not be read. Try again."
        broadcast([client], encode({"type": "public", "matches": matches, "error": error}))

    def public_matches(self) -> list[dict[str, Any]]:
        heroes, now = hero_names(self.get, self.files.heroes), time.time()
        return [
            {
                "match_id": m["match_id"],
                "mode": m.get("match_mode_parsed") or "",
                "minutes": max(0, int(now - m["start_time"])) // 60,
                "teams": [
                    [heroes.get(p["hero_id"], f"hero {p['hero_id']}") for p in m["players"] if p["team"] == team]
                    for team in (0, 1)
                ],
            }
            for m in top(active_matches(self.get))
        ]

    def command(self, client: ServerConnection, message: Any) -> None:
        """What the start page asks for. A malformed message is a KeyError, TypeError, ValueError or AttributeError."""
        cmd, value = message.get("cmd"), message.get("value")
        if cmd == "open":
            self.open(client, self.match_asked(message))
        elif cmd == "again":
            self.open_again(client)
        elif cmd == "stop":
            self.stop(confirmed_in(message), picked_teams(message))
        elif cmd == "test_card":
            self.show_test_card(value is True)
        elif cmd == "sample":
            self.play_sample()
        elif cmd == "setup":
            self.press_setup(value)
        elif cmd == "public":
            self.run_beside(self.send_public(client))
        elif cmd == "match_clock":
            broadcast({client}, encode(self.server.match_clock(value)))
        elif cmd in PANEL_COMMANDS:
            self.server.command(message)

    def match_asked(self, message: dict[str, Any]) -> Match:
        match_id = message["match_id"]
        if type(match_id) is not int or match_id <= 0:
            raise ValueError(match_id)
        if self.setup is not None and (why := self.setup.in_the_way()):
            raise Refused(why)
        return Match(match_id, message.get("night_shift") is not False, picked_teams(message), confirmed_in(message))

    def open_again(self, client: ServerConnection) -> None:
        """The match on stream, whose feed was given up on."""
        lost = self.match
        if lost is not None and lost.state == "lost" and self.opening is None:
            self.open(client, Match(lost.match_id, lost.night_shift, None, {"delay"}, again=True))

    def press_setup(self, button: Any) -> None:
        if self.setup is None:
            return
        if button != "docker":
            self.refuse_in_a_match()
            if self.in_the_viewer():
                raise Refused("Not while a match is open in the viewer: stop it first.")
        self.setup.press(button)

    async def handler(self, client: ServerConnection) -> None:
        if client.request.path != "/start":
            await self.server.handler(client)
            return
        await client.send(PAGES_MESSAGE)
        self.server.starts.add(client)
        try:
            await client.send(encode(self.server.settings_message()))
            await client.send(encode(self.server.teams_message()))
            await client.send(encode(self.server.sides_message()))  # also "": the page may still show an old one
            await client.send(encode(self.match_message()))
            await client.send(encode(self.status()))
            if self.setup_message is not None:
                await client.send(encode(self.setup_message))
            async for text in client:
                try:
                    self.command(client, json.loads(text))
                except Ask as ask:
                    await client.send(encode({"type": "ask", "ask": ask.what, "text": str(ask)}))
                except Refused as refused:
                    await client.send(encode({"type": "refused", "text": str(refused)}))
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

    async def serve(
        self, port: int = PORT, viewer_port: int = VIEWER_PORT, ready: Callable[[], None] = lambda: None
    ) -> None:
        self.loop, self.viewer_port = asyncio.get_running_loop(), viewer_port
        settings, warning = load_saved_settings(self.files.settings, self.files.stream_config)
        self.server = StreamServer(
            settings, None, teams_file=self.files.teams, starting_teams=STARTING_TEAMS, assets=ASSETS,
            settings_file=self.files.settings, warning=warning,
        )  # fmt: skip
        try:
            pages = await serve(
                self.handler,
                "localhost",
                port,
                origins=allowed_origins(port),
                process_request=self.page,
                max_size=MAX_MESSAGE_BYTES,
            )
        except OSError as error:
            raise PortTaken(port, "--port", error) from error
        async with pages:
            try:
                await asyncio.gather(
                    self.serve_viewer(viewer_port, ready),
                    self.server.release_loop(),
                    self.status_loop(),
                    self.setup_loop(),
                )
            except Updated:
                self.exit_code = UPDATED
            finally:
                pages.close()  # no more clicks
                if self.setup is not None:
                    await asyncio.to_thread(self.setup.close)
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
                if isinstance(error, OSError):
                    raise PortTaken(port, "--viewer-port", error) from error
                raise
            traceback.print_exc()
            print("warning: the viewer stopped; the overlay and the panel go on. Start again to get it back.")
            self.viewer_on = False
            self.send_match()


def confirmed_in(message: dict[str, Any]) -> set[str]:
    """The questions already answered with yes."""
    return {str(c) for c in message.get("confirmed", [])}


def picked_teams(message: dict[str, Any]) -> list[str] | None:
    """The teams that came with a click, None to leave them as they are."""
    teams = message.get("teams")
    if teams is None:
        return None
    if not isinstance(teams, list) or len(teams) != 2 or not all(isinstance(t, str) and clean_name(t) for t in teams):
        raise ValueError(teams)
    return [clean_name(t) for t in teams]


def already_running(port: int) -> bool:
    """Is it another `winprob start` that holds this port?"""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=PROBE_TIMEOUT_S) as answer:
            return answer.headers.get(MARK) == "start"
    except (OSError, HTTPException):
        return False


def run_start(port: int = PORT, viewer_port: int = VIEWER_PORT, open_page: bool = True) -> int:
    """Returns the exit code: UPDATED when it has to be started again."""
    url = f"http://localhost:{port}"

    def ready() -> None:
        print(f"start page: {url}  (Ctrl-C stops)")
        if open_page:
            webbrowser.open(url)

    check_port_number(port, "--port")
    check_port_number(viewer_port, "--viewer-port")
    read_configs()
    start = Start(setup=Setup(Files()))
    try:
        asyncio.run(start.serve(port, viewer_port, ready))
    except PortTaken as error:
        if error.port != port or not already_running(port):
            raise
        print(f"already running: {url}")
        if open_page:
            webbrowser.open(url)
    except KeyboardInterrupt:
        pass
    if start.exit_code == UPDATED:
        print("updated: start it again")
    return start.exit_code
