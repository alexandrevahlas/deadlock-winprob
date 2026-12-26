"""One match followed in the viewer: its feed, its messages, the file they are saved to and the
spoiler delay."""

import json
import os
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import suppress
from pathlib import Path
from typing import Any

from deadlock_winprob.delivery import DelayBuffer, pipeline
from deadlock_winprob.feed_clock import FeedClock, Shown
from deadlock_winprob.live_events import TROUBLE, GaveUp, NotBack, RawEvent, trying_again
from deadlock_winprob.model import Model
from deadlock_winprob.pregame import PRIVATE_LOBBY, NightShiftRatings
from deadlock_winprob.swings import SwingConfig

STREAM_TEAMS = {2: 0, 3: 1}
PLAYERS = 12
MODES = {1: "Unranked", PRIVATE_LOBBY: "Private lobby", 4: "Ranked"}  # ECitadelMatchMode
MAX_DELAY_S = 600
SETTINGS = "viewer.json"  # in the folder of the saved matches
Publish = Callable[[dict[str, Any]], None]
Heard = Callable[[bool | None, int | None], None]


class Roster:
    """Players and heroes, read from the feed's player controllers until all twelve are known."""

    def __init__(self, heroes: dict[int, str]) -> None:
        self.heroes = heroes
        self.players: dict[int, dict[str, Any]] = {}

    def feed(self, event: RawEvent) -> bool:
        """True when the event added a player."""
        if len(self.players) >= PLAYERS or not event.name.startswith("player_controller_entity_"):
            return False
        data = json.loads(event.data)
        account, team, hero = data.get("steam_id"), STREAM_TEAMS.get(data.get("team")), data.get("hero_id")
        if not account or team is None or not hero or account in self.players:
            return False
        self.players[account] = {
            "team": team,
            "name": data.get("steam_name") or "",
            "hero": self.heroes.get(hero, f"Hero {hero}"),
        }
        return True


def mode_in(event: RawEvent) -> str | None:
    """The match mode if the event is game rules that give one of MODES."""
    if not event.name.startswith("game_rules_proxy_entity_"):
        return None
    return MODES.get(json.loads(event.data).get("match_mode"))


def followed(events: Iterable[RawEvent], roster: Roster, stop: threading.Event, publish: Publish) -> Iterator[RawEvent]:
    """Events until stop is set, with a roster message each time a player becomes known, and one message
    for the match mode, which does not change."""
    mode = None
    for event in events:
        if stop.is_set():
            return
        if event.name == TROUBLE:
            publish({"type": "trouble", "text": trying_again(event.data)})
            continue
        if mode is None and (mode := mode_in(event)) is not None:
            publish({"type": "mode", "mode": mode})
        if roster.feed(event):
            publish({"type": "roster", "players": list(roster.players.values())})
        yield event


def run_feed(
    events: Iterable[RawEvent],
    model: Model,
    config: SwingConfig,
    ratings: NightShiftRatings | None,
    roster: Roster,
    stop: threading.Event,
    publish: Publish,
) -> None:
    """The blocking pipeline, run in a thread. Whatever happens, it finishes with an end message: the
    page must never keep a frozen number that looks live."""
    told = None
    ended = False
    problem = "The feed stopped before the end of the match."
    try:
        for message in pipeline(followed(events, roster, stop, publish), model, config, ratings=ratings):
            if ratings is not None:
                state = {"type": "ratings", "applied": ratings.applied, **({"public": True} if ratings.public else {})}
                if state != told:
                    told = state
                    publish(state)
            publish(message)
            ended = ended or message["type"] == "end"
    except (GaveUp, OSError) as error:
        problem = str(error) if isinstance(error, NotBack) else f"The live feed was lost: {error}"
    finally:
        if not ended:
            publish({"type": "end", "error": problem})


class Session:
    """The messages of one match. Each is saved at once and shown after the spoiler delay, and so is the state
    of the feed, which is not saved."""

    def __init__(self, header: dict[str, Any], folder: Path | None, delay_s: float = 0) -> None:
        self.header = header
        self.stop = threading.Event()
        self.shown: list[dict[str, Any]] = []
        self.delay = DelayBuffer(delay_s)
        self.measure_with(FeedClock())
        self.feed: dict[str, Any] = {"state": "live"}  # late or paused, as far as the page may know
        self.started = False
        self.path: Path | None = None
        self.saving = True
        self.file = None
        self.closed_at: float | None = None  # unix time, to know when its spoiler delay is over
        if folder is not None:
            self.path = folder / f"{header['match_id']}.jsonl"
            if self.path.exists():
                self.path = folder / f"{header['match_id']}-{int(time.time())}.jsonl"

    def measure_with(self, clock: FeedClock) -> None:
        self.clock = clock
        self.on_page = Shown(clock)

    def save(self, message: dict[str, Any]) -> None:
        """Append to the match's file, created at the first message so a match that never streams leaves none."""
        if self.path is None or not self.saving:
            return
        try:
            if self.file is None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.file = self.path.open("a", encoding="utf-8")
                self.file.write(json.dumps(self.header, ensure_ascii=False) + "\n")
            if not self.file.closed:
                self.file.write(json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n")
                self.file.flush()
        except OSError as error:  # a full disk must not freeze the page
            self.stop_saving(error)

    def stop_saving(self, error: OSError) -> None:
        print(f"match {self.header['match_id']} is no longer saved: {error}", file=sys.stderr)
        self.close_file()
        self.saving = False

    def close_file(self) -> None:
        if self.file is not None:
            with suppress(OSError):
                self.file.close()

    def set_teams(self, names: list[str]) -> None:
        """Name the two sides. It is kept with a saved match, also when picked after the match."""
        self.header["teams"] = names
        if self.saving and self.path is not None and self.path.exists():
            line = json.dumps({"type": "teams", "names": names}, ensure_ascii=False).encode() + b"\n"
            try:
                cut = not self.path.read_bytes().endswith(b"\n")  # a crash left half a line
                with self.path.open("ab") as f:
                    f.write(b"\n" + line if cut else line)
            except OSError as error:
                self.stop_saving(error)

    def heard(self, now: float, paused: bool | None = None, tick: int | None = None) -> None:
        """Some data came from the feed: what it said about a pause and the server's tick, if it did."""
        if self.clock.heard(now, paused, tick) and self.started:
            self.on_page.add(self.clock.moment(now))

    def publish(self, message: dict[str, Any], now: float) -> None:
        if self.stop.is_set():
            return
        if message["type"] == "trouble":
            self.clock.lost = message["text"]
            return
        moment = self.clock.moment(now, message)
        if message["type"] in ("tick", "end"):
            self.started = True
            self.on_page.add(moment)
        if message["type"] != "end" or self.file is not None:
            saving = self.saving
            self.save(message)
            if saving and not self.saving:
                self.delay.push({"type": "unsaved"}, moment.counts_from)
        self.delay.push(message, moment.counts_from)
        if message["type"] == "end":
            self.close()

    def release(self, now: float) -> list[dict[str, Any]]:
        """Messages whose delay is over, and the state of the feed when it changed."""
        out = self.delay.release(now)
        self.shown.extend(out)
        state = self.on_page.state(now, self.delay.delay_s)
        if (
            state["state"] == "ended"
            or state == self.feed
            or (state == {"state": "waiting"} and "why" not in self.feed)
        ):
            return out
        self.feed = state
        return [*out, {"type": "feed", **state}]

    def close(self) -> None:
        self.stop.set()
        self.closed_at = time.time()
        self.close_file()


def load_settings(folder: Path) -> tuple[float, dict[Path, float]]:
    """The spoiler delay and when each saved match ended (unix time), kept over a restart."""
    try:
        data = json.loads((folder / SETTINGS).read_bytes())
        delay_s = float(data["delay_s"])
        if not 0 <= delay_s <= MAX_DELAY_S:
            raise ValueError(delay_s)
        return delay_s, {folder / name: float(at) for name, at in data["closed"].items()}
    except FileNotFoundError:
        return 0.0, {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
        print(f"the saved spoiler delay cannot be read, so it is 0: {error!r}", file=sys.stderr)
        return 0.0, {}


def save_settings(folder: Path, delay_s: float, closed: dict[Path, float]) -> None:
    """Write the settings in one step, without the matches whose file was deleted."""
    kept = {path.name: at for path, at in closed.items() if path.exists()}
    part = folder / f"{SETTINGS}.part"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        part.write_text(json.dumps({"delay_s": delay_s, "closed": kept}, ensure_ascii=False), encoding="utf-8")
        os.replace(part, folder / SETTINGS)
    except OSError as error:
        print(f"the spoiler delay is not saved: {error}", file=sys.stderr)


def read_lines(path: Path) -> list[dict[str, Any]]:
    """Messages of a saved match, without a line cut off by a crash. Split on newline bytes only: a
    player name may hold other characters that Python takes for line ends."""
    out = []
    for line in path.read_bytes().split(b"\n"):
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def load_session(path: Path, keep_teams: bool = True) -> Session:
    """A saved match to look at again. With keep_teams, the teams picked for it are written to its file."""
    header, *messages = read_lines(path)
    session = Session({**header, "state": "saved"}, None)
    session.path = path if keep_teams else None
    session.shown = [m for m in messages if m["type"] != "teams"]
    for message in messages:
        if message["type"] == "teams":
            session.header["teams"] = message["names"]
    session.stop.set()
    return session


def saved_sessions(folder: Path, count: int = 30) -> list[dict[str, Any]]:
    """Saved matches, newest first. Results are left out, so the list does not spoil them."""
    out = []
    for path in sorted(folder.glob("*.jsonl"), key=lambda p: -p.stat().st_mtime)[:count]:
        with path.open("rb") as f:
            try:
                header = json.loads(f.readline())
            except ValueError:
                continue
        out.append({"match_id": header.get("match_id"), "opened_at": header.get("opened_at"), "name": path.name})
    return out
