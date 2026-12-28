"""The whole viewer over its WebSocket, with a hand-written feed and no network."""

import asyncio
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import replace
from http.client import IncompleteRead
from pathlib import Path
from types import SimpleNamespace

import pytest
from viewer_feed import match_feed
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from deadlock_winprob import cli, container, doctor, watch
from deadlock_winprob import viewer as viewer_module
from deadlock_winprob.container import ensure_container
from deadlock_winprob.live_events import GaveUp
from deadlock_winprob.model import Model, save
from deadlock_winprob.preflight import WatchError
from deadlock_winprob.pregame import aired_ratings_file
from deadlock_winprob.recorder import recorded
from deadlock_winprob.spectates import SPECTATE_LOG, spectates_left
from deadlock_winprob.static_files import ASSETS
from deadlock_winprob.viewer import SAMPLES, Files, Viewer


class Api:
    """Stands in for the deadlock-api, and counts spectates."""

    def __init__(self, active=(), broadcasts=()):
        self.active, self.broadcasts, self.spectated = list(active), list(broadcasts), 0

    def __call__(self, url):
        if url.endswith("/matches/active"):
            return json.dumps(self.active).encode()
        if url.endswith("/live/urls"):
            return json.dumps(self.broadcasts).encode()
        if url.endswith("/assets/heroes"):
            return b"[]"
        raise AssertionError(url)

    def spectate(self, match_id):
        self.spectated += 1
        return "http://spectated"


@pytest.fixture
def files(tmp_path):
    save(Model("constant"), tmp_path / "model.json")
    (tmp_path / "heroes.json").write_text(json.dumps({"1": "Infernus"}))
    players = {str(100 + i): [2.0 if i < 6 else -2.0, 0] for i in range(12)}
    (tmp_path / "ratings.json").write_text(json.dumps({"k": 0.3, "half_life_days": None, "players": players}))
    return Files(
        model=tmp_path / "model.json", heroes=tmp_path / "heroes.json", ratings=tmp_path / "ratings.json",
        history=tmp_path / "none.json", spectate_log=tmp_path / "spectates.jsonl", sessions=tmp_path / "sessions",
        samples=tmp_path / "samples", portraits=tmp_path / "portraits", teams=tmp_path / "teams.json",
    )  # fmt: skip


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def follow(viewer, *commands, until="end"):
    """Send commands, then collect messages until one of the given type, or a session in that state."""

    async def go():
        port, ready = free_port(), asyncio.Event()
        server = asyncio.create_task(viewer.serve(port, ready.set))
        await asyncio.wait_for(ready.wait(), 5)
        seen, header = [], None
        async with connect(f"ws://127.0.0.1:{port}/ws", origin=f"http://localhost:{port}") as ws:
            for command in commands:
                await ws.send(json.dumps(command))
            while True:
                message = json.loads(await asyncio.wait_for(ws.recv(), 20))
                if message["type"] == "session":
                    header = message["header"] or header
                    seen = list(message["messages"])
                    if header and header["state"] == until:
                        break
                elif message["type"] == "messages":
                    seen += message["messages"]
                if any(m["type"] == until for m in seen):
                    break
        server.cancel()
        return header, seen

    return asyncio.run(go())


def viewer_for(files, api, feed=lambda url: match_feed(), start_server=lambda: None):
    return Viewer(files, api, api.spectate, feed, start_server)


def test_a_match_id_is_followed_to_the_end_and_saved(files):
    api = Api()
    header, seen = follow(viewer_for(files, api), {"cmd": "open", "match_id": 158000001})
    ticks = [m for m in seen if m["type"] == "tick"]
    assert len(ticks) >= 55
    assert ticks[0]["p_team0"] == 0.5
    roster = [m for m in seen if m["type"] == "roster"][-1]["players"]
    assert len(roster) == 12
    assert {"team": 0, "name": "<b>player 0</b>", "hero": "Infernus"} in roster
    assert header["mode"] is None and header["ratings"] is False
    assert api.spectated == 1
    saved = (files.sessions / "158000001.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line) for line in saved[1:]] == seen


def test_an_already_open_broadcast_costs_no_spectate(files):
    url = "http://dist1-ord1.steamcontent.com/tv/158000001_1"
    api = Api(broadcasts=[{"match_id": 158000001, "broadcast_url": url, "updated_at": 4_000_000_000}])
    used = []
    viewer = viewer_for(files, api, lambda broadcast: used.append(broadcast) or match_feed())
    follow(viewer, {"cmd": "open", "match_id": 158000001})
    assert used == [url]
    assert api.spectated == 0


def test_ratings_are_off_by_default(files):
    header, seen = follow(viewer_for(files, Api()), {"cmd": "open", "match_id": 158000001})
    assert header["ratings"] is False
    assert {m["p_team0"] for m in seen if m["type"] == "tick"} == {0.5}


def test_ratings_move_a_night_shift_game_when_asked(files):
    header, seen = follow(viewer_for(files, Api()), {"cmd": "open", "match_id": 158000001, "pregame": True})
    assert header["ratings"] is True
    assert {"type": "ratings", "applied": True} in seen
    assert max(m["p_team0"] for m in seen if m["type"] == "tick") > 0.9


def test_ratings_never_move_a_ranked_match_even_when_asked(files):
    api = Api(active=[{"match_id": 158000001, "match_mode_parsed": "Ranked"}])
    header, seen = follow(viewer_for(files, api), {"cmd": "open", "match_id": 158000001, "pregame": True})
    assert header["mode"] == "Ranked"
    assert header["ratings"] is False
    assert "stay off" in header["ratings_note"]
    assert {m["p_team0"] for m in seen if m["type"] == "tick"} == {0.5}


def test_ratings_never_move_an_unlisted_match_without_night_shift_players(files):
    viewer = viewer_for(files, Api(), lambda url: match_feed(first_account=9000))
    _, seen = follow(viewer, {"cmd": "open", "match_id": 158000001, "pregame": True})
    assert {"type": "ratings", "applied": False} in seen
    assert {m["p_team0"] for m in seen if m["type"] == "tick"} == {0.5}


def test_no_spectate_is_spent_when_the_live_server_is_down(files):
    def no_docker():
        raise WatchError("Docker is not running")

    api = Api()
    header, _ = follow(
        viewer_for(files, api, start_server=no_docker), {"cmd": "open", "match_id": 158000001}, until="error"
    )
    assert header["error"] == "Docker is not running"
    assert api.spectated == 0
    assert spectates_left(0, files.spectate_log) == 6


def test_a_lost_feed_ends_with_its_error(files):
    def lost(url):
        yield from list(match_feed(20))[:-1]
        raise urllib.error.URLError("refused")

    _, seen = follow(viewer_for(files, Api(), lost), {"cmd": "open", "match_id": 158000001})
    assert "The live feed was lost" in seen[-1]["error"]


def test_saved_matches_open_only_from_their_folder(files):
    files.sessions.mkdir()
    outside = files.sessions.parent / "secret.jsonl"
    outside.write_text('{"match_id": 1}\n')
    viewer = viewer_for(files, Api())
    viewer.open_saved("../secret.jsonl")
    assert viewer.session is None


def test_an_unexpected_failure_is_shown_instead_of_connecting_forever(files):
    def broken():
        raise RuntimeError("no idea")

    header, _ = follow(
        viewer_for(files, Api(), start_server=broken), {"cmd": "open", "match_id": 158000001}, until="error"
    )
    assert header["error"] == "no idea"


def test_a_missing_model_says_how_to_train_one(files):
    files.model.unlink()
    api = Api()
    header, _ = follow(viewer_for(files, api), {"cmd": "open", "match_id": 158000001}, until="error")
    assert "deadlock_winprob.train_model" in header["error"]
    assert api.spectated == 0


def test_the_last_spectates_are_asked_for_and_taken_once_confirmed(files):
    now = 4_000_000_000  # in the future, so all five count as in the last hour
    files.spectate_log.write_text("".join(json.dumps({"match_id": i, "time": now}) + "\n" for i in range(5)))
    api = Api()
    header, _ = follow(viewer_for(files, api), {"cmd": "open", "match_id": 158000001}, until="confirm")
    assert "1 of the 1 spectates" in header["error"] and api.spectated == 0
    follow(viewer_for(files, api), {"cmd": "open", "match_id": 158000001, "confirmed": True})
    assert api.spectated == 1


def test_the_page_gets_the_swing_threshold_from_the_config(files):
    viewer = viewer_for(files, Api())
    viewer.config = replace(viewer.config, threshold_pts=6)
    assert viewer.home_message()["threshold_pts"] == 6


def test_teams_come_from_the_panels_list_only(files):
    files.teams.write_text(json.dumps({"Évol": "", "Cloud9": "cloud9.webp"}))
    viewer = viewer_for(files, Api())
    viewer.set_teams(["Évol", "Cloud9"])  # no match is open yet
    assert viewer.home_message()["teams"] == {"Évol": "", "Cloud9": "cloud9.webp"}
    viewer.session = viewer_module.Session(viewer.header(5, False), None)
    for asked, kept in [
        (["Évol", "Cloud9"], ["Évol", "Cloud9"]),
        (["Nobody", "Cloud9"], ["", "Cloud9"]),
        (["Cloud9", "Cloud9"], ["Cloud9", ""]),
        ([["Cloud9"], None], ["", ""]),
    ]:
        viewer.set_teams(asked)
        assert viewer.session.header["teams"] == kept
    viewer.set_teams("Cloud9")
    assert viewer.session.header["teams"] == ["", ""]


def test_the_teams_that_come_with_the_repo_are_offered_before_any_is_registered(files):
    teams = viewer_for(files, Api()).home_message()["teams"]
    assert "Leviathan" in teams
    assert all((ASSETS / logo).is_file() for logo in teams.values() if logo)


def test_the_sample_match_opens_without_model_docker_or_network_and_is_never_written(files):
    def refuse(*args):
        raise AssertionError("nothing may be fetched, started or spectated")

    files.model.unlink()
    files.samples = SAMPLES
    viewer = Viewer(files, refuse, refuse, refuse, refuse)
    sample = next(m for m in viewer.home_message()["saved"] if m.get("sample"))
    before = (SAMPLES / sample["name"]).read_bytes()
    viewer.open_saved(sample["name"])
    viewer.set_teams(["Leviathan", "Cloud9"])
    types = {m["type"] for m in viewer.session.shown}
    assert {"tick", "event", "swing", "roster", "end"} <= types
    assert viewer.session.header["teams"] == ["Leviathan", "Cloud9"]
    assert (SAMPLES / sample["name"]).read_bytes() == before


def test_the_sample_match_holds_no_player_name_or_account():
    for path in SAMPLES.glob("*.jsonl"):
        messages = [json.loads(line) for line in path.read_text().splitlines()]
        players = [p for m in messages if m["type"] == "roster" for p in m["players"]]
        assert players and all(set(p) == {"team", "name", "hero"} and p["name"] == "" for p in players)
        assert "steam" not in path.read_text() and "account" not in path.read_text()


def test_a_spectate_from_the_viewer_counts_in_doctor_and_watch_from_any_folder(files, tmp_path, monkeypatch):
    assert viewer_module.SPECTATE_LOG == doctor.SPECTATE_LOG == SPECTATE_LOG
    for path in (
        SPECTATE_LOG,
        Files().sessions,
        Files().portraits,
        Files().model,
        Files().heroes,
        Files().ratings,
        Files().history,
        doctor.PATCH,
    ):
        assert path.is_absolute()
    follow(viewer_for(files, Api()), {"cmd": "open", "match_id": 158000001})
    monkeypatch.chdir(tmp_path)
    assert doctor.check_quota(time.time(), files.spectate_log).message == "5 of 6 spectates left this hour"


def test_neither_watch_nor_the_viewer_ever_stops_the_container(files):
    commands = []

    def run(args):
        commands.append(args)
        return subprocess.CompletedProcess(args, 0, stdout="false\n", stderr="")

    viewer = viewer_for(files, Api(), start_server=lambda: ensure_container(run))
    follow(viewer, {"cmd": "open", "match_id": 158000001})
    viewer.stop()
    assert [c[1] for c in commands] == ["inspect", "start"]
    for module in (container, watch, viewer_module):
        source = Path(module.__file__).read_text(encoding="utf-8")
        assert not re.search(r"[\"'](stop|kill|rm|restart|down)[\"']\s*,\s*CONTAINER", source)
        assert source.count('"docker"') == (3 if module is container else 0)  # inspect, start and run


def test_pages_portraits_and_files_outside_their_folder(files):
    async def go():
        port, ready = free_port(), asyncio.Event()
        server = asyncio.create_task(viewer_for(files, Api()).serve(port, ready.set))
        await asyncio.wait_for(ready.wait(), 5)

        def status(path):
            try:
                with urllib.request.urlopen(f"http://localhost:{port}{path}", timeout=5) as response:
                    return response.status, response.headers["Content-Security-Policy"]
            except urllib.error.HTTPError as error:
                return error.code, None

        paths = [*viewer_module.PAGES, "/fonts/BarlowCondensed-SemiBold.ttf", "/assets/cloud9.webp", "/portrait/Nobody", "/nothing",
                 "/assets/../viewer/app.js", "/assets/%2e%2e/style.css", "/fonts/OFL.txt", "/viewer.py"]  # fmt: skip
        out = {path: await asyncio.to_thread(status, path) for path in paths}
        server.cancel()
        return out

    found = asyncio.run(go())
    for path in viewer_module.PAGES:
        assert found[path] == (200, "default-src 'self'"), path
    assert found["/fonts/BarlowCondensed-SemiBold.ttf"][0] == found["/assets/cloud9.webp"][0] == 200
    for path in (
        "/portrait/Nobody",
        "/nothing",
        "/assets/../viewer/app.js",
        "/assets/%2e%2e/style.css",
        "/fonts/OFL.txt",
        "/viewer.py",
    ):
        assert found[path][0] == 404, path


def test_the_command_reports_a_port_in_use_and_a_missing_recording_in_one_line(capsys, tmp_path):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        args = cli.parse_args(["viewer", "--no-browser", "--port", str(taken.getsockname()[1])])
        assert cli.cmd_viewer(args) == 1
    assert cli.cmd_viewer(cli.parse_args(["viewer", "--recording", str(tmp_path / "none.jsonl.gz")])) == 1
    err = capsys.readouterr().err.strip().splitlines()
    assert [line.split(":")[0] for line in err] == ["error", "error"]


@pytest.mark.parametrize("port", [99999, -1])
def test_the_viewer_refuses_a_port_that_does_not_exist(monkeypatch, capsys, port):
    """Linux would take another one, and the page would be at another address than the one shown."""
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    args = cli.parse_args(["viewer", "--port", str(port)])
    assert args.run(args) == 1
    assert capsys.readouterr().err == f"error: port {port} does not exist: choose one from 0 to 65535 with --port.\n"
    assert opened == []


class Page:
    """A page connected to a running viewer: what it was told, and what it shows."""

    def __init__(self, ws):
        self.ws, self.header, self.shown, self.told = ws, None, [], []

    async def send(self, cmd, **fields):
        await self.ws.send(json.dumps({"cmd": cmd, **fields}))

    async def read(self, seconds):
        """Take in everything that comes for some time."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            try:
                message = json.loads(await asyncio.wait_for(self.ws.recv(), left))
            except TimeoutError:
                return
            self.told.append(message)
            if message["type"] == "session":
                self.header, self.shown = message["header"], list(message["messages"])
            elif message["type"] == "messages":
                self.shown += message["messages"]

    async def until(self, done, seconds=10):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, self.told[-3:]
            await self.read(0.05)

    def last(self, kind):
        return next(m for m in reversed(self.told) if m["type"] == kind)


def with_pages(viewer, play, pages=1):
    """Run play(page, ...) with pages connected to the viewer."""

    async def go():
        port, ready = free_port(), asyncio.Event()
        server = asyncio.create_task(viewer.serve(port, ready.set))
        await asyncio.wait_for(ready.wait(), 5)
        links = [await connect(f"ws://127.0.0.1:{port}/ws", origin=f"http://localhost:{port}") for _ in range(pages)]
        try:
            await play(*[Page(link) for link in links])
        finally:
            for link in links:
                await link.close()
            server.cancel()
            await asyncio.gather(server, return_exceptions=True)

    asyncio.run(go())


def endless(url):
    """A live match: a minute at once, then a second of the match every 10 ms."""
    for event in match_feed(100_000):
        if event.name == "tick_end" and event.received > 60:
            time.sleep(0.01)
        yield event


def test_a_viewer_whose_feed_stops_says_so_until_it_has_caught_up(files, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(
        viewer_module, "time", SimpleNamespace(time=time.time, sleep=time.sleep, monotonic=lambda: clock[0])
    )

    feeds, up_to_date = [], {"type": "feed", "state": "live"}

    def catching_up(m):
        return m["state"] == "late" and m["silent_s"] == 0 and m["behind_s"] >= 35

    def wait_until_told(found):
        for _ in range(1000):
            if any(found(m) for m in feeds[-1:]):
                return
            time.sleep(0.01)

    def stalled(url):
        """A minute of the match, 40 s of nothing, then five seconds of it each second."""
        for event in match_feed(130):
            s = event.received
            clock[0] = s if s <= 60 or s >= 110 else 100 + (s - 61) / 5
            if event.name != "tick_end" or s < 60:
                yield event
                continue
            time.sleep(0.02)
            yield event
            if s == 60:
                clock[0] = 94  # 34 s after the last data
                wait_until_told(lambda m: m == {"type": "feed", "state": "late", "silent_s": 34, "behind_s": 34})
            elif s == 62:
                wait_until_told(catching_up)
            elif s == 129:
                wait_until_told(lambda m: m == up_to_date)

    def ended(page):
        feeds[:] = [m for m in page.shown if m["type"] == "feed"]
        return any(m["type"] == "end" for m in page.shown)

    async def play(page):
        await page.send("open", match_id=158000001)
        await page.until(lambda: ended(page), 40)
        states = [m for m in page.shown if m["type"] == "feed"]
        assert {"type": "feed", "state": "late", "silent_s": 34, "behind_s": 34} in states
        assert any(catching_up(m) for m in states)
        assert states[-1] == up_to_date
        assert viewer.session_message()["feed"] == {"state": "live"}  # for a page that opens now

    viewer = viewer_for(files, Api(), feed=stalled)
    with_pages(viewer, play)


@pytest.mark.parametrize(("next_match", "state"), [(158000001, "late"), (158000002, "live")])
def test_a_match_40_s_behind_that_is_opened_again_does_not_look_live(files, monkeypatch, next_match, state):
    clock = [0.0]
    monkeypatch.setattr(
        viewer_module, "time", SimpleNamespace(time=time.time, sleep=time.sleep, monotonic=lambda: clock[0])
    )
    behind_s = [0, 40]

    def feed(url):
        late = behind_s.pop(0)
        for event in match_feed(60 + late):
            clock[0] = event.received + late
            yield event
            if event.name == "tick_end":
                time.sleep(0.005)
        if not late:
            raise GaveUp("lost")

    async def play(page):
        await page.send("open", match_id=158000001)
        await page.until(lambda: any(m["type"] == "end" for m in page.shown))
        await page.send("open", match_id=next_match)
        await page.until(
            lambda: (
                page.header["match_id"] == next_match
                and any(m.get("t_s", 0) > 90 for m in page.shown)
                and behind_s == []
            )
        )
        told = {m["state"] for m in page.shown if m["type"] == "feed"}
        assert (told or {"live"}) == {state}  # the page is told only what is not live

    with_pages(viewer_for(files, Api(), feed=feed), play)


def test_nothing_of_a_match_leaks_before_the_spoiler_delay(files):
    api = Api()
    viewer = viewer_for(files, api)
    own_file = files.sessions / "158000001.jsonl"

    async def play(page, second):
        await page.send("delay", value=600)
        await page.send("open", match_id=158000001)
        await page.until(lambda: own_file.exists() and '"end"' in own_file.read_text())
        await page.send("open_saved", name=own_file.name)  # its file already holds the result
        await page.send("home")
        await second.read(0.5)
        await page.read(0.6)
        assert (
            page.shown == second.shown == viewer.session_message()["messages"] == []
        )  # the last is what a reloaded page gets
        assert page.last("home")["saved"] == []
        await page.send("open", match_id=158000001)  # ignored, as if the match were still live
        await page.read(0.3)
        assert api.spectated == 1
        for bad in (float("nan"), -1, 1e9, None, ""):
            await page.send("delay", value=bad)
        await page.read(0.6)
        assert page.shown == [] and viewer.delay_s == 600
        await page.send("delay", value=0)
        await page.until(lambda: any(m["type"] == "end" for m in page.shown))
        await page.until(lambda: page.last("home")["saved"])  # sent without being asked for

    with_pages(viewer, play, pages=2)


def test_stop_answers_the_same_when_the_match_ended_behind_the_delay(files):
    viewer = viewer_for(files, Api())

    async def play(page):
        await page.send("delay", value=600)
        await page.send("open", match_id=158000001)
        await page.until(lambda: viewer.session and viewer.session.stop.is_set())
        await page.send("stop")
        await page.until(lambda: any(m["type"] == "stopping" for m in page.told))
        assert page.shown == []

    with_pages(viewer, play)


def restarted(files):
    """The viewer started again on the same files."""
    return viewer_for(files, Api())


def listed(viewer):
    return [m["name"] for m in viewer.home_message()["saved"]]


def opens(viewer, name):
    viewer.open_saved(name)
    return viewer.session is not None


def test_the_spoiler_delay_is_kept_over_a_restart(files):
    viewer = viewer_for(files, Api())
    assert viewer.delay_s == 0
    viewer.set_delay(600)
    viewer.set_delay("nan")

    assert restarted(files).delay_s == 600


def test_a_result_still_behind_the_delay_stays_hidden_after_a_restart(files):
    viewer = viewer_for(files, Api())
    own_file = files.sessions / "158000001.jsonl"

    async def play(page):
        await page.send("delay", value=600)
        await page.send("open", match_id=158000001)
        await page.until(lambda: viewer.session and viewer.session.stop.is_set())
        await page.read(0.6)

    with_pages(viewer, play)
    os.utime(own_file, (0, 0))  # the time its end was seen counts, not the file's

    again = restarted(files)
    assert listed(again) == [] and not opens(again, own_file.name)
    again.closed[own_file] -= 601
    assert listed(again) == [own_file.name] and opens(again, own_file.name)


def test_a_match_cut_by_a_crash_is_hidden_until_the_delay_after_its_last_message(files):
    files.sessions.mkdir()
    own_file = files.sessions / "158000001.jsonl"
    own_file.write_text(
        '{"type": "match", "match_id": 158000001, "opened_at": 1.0}\n{"type": "tick", "t_s": 1, "p_team0": 0.5}\n'
    )
    viewer_for(files, Api()).set_delay(600)

    assert listed(restarted(files)) == [] and not opens(restarted(files), own_file.name)
    os.utime(own_file, (time.time() - 601,) * 2)
    assert listed(restarted(files)) == [own_file.name] and opens(restarted(files), own_file.name)


def test_picking_teams_on_an_old_match_does_not_hide_it_again(files):
    files.sessions.mkdir()
    old = files.sessions / "158000001.jsonl"  # saved before closing times were kept
    old.write_text('{"type": "match", "match_id": 158000001, "opened_at": 1.0}\n{"type": "end", "winner": 0}\n')
    os.utime(old, (time.time() - 5000,) * 2)
    viewer = viewer_for(files, Api())
    viewer.set_delay(600)
    assert opens(viewer, old.name)
    viewer.set_teams(["Cloud9", "Leviathan"])

    assert '"Cloud9"' in old.read_text()
    assert listed(viewer) == listed(restarted(files)) == [old.name]


def test_the_sample_match_is_never_held_by_the_spoiler_delay(files):
    files.samples.mkdir()
    sample = files.samples / "157337251.jsonl"  # a fresh clone writes it just now
    sample.write_bytes((SAMPLES / sample.name).read_bytes())
    viewer = viewer_for(files, Api())
    viewer.set_delay(600)

    assert listed(viewer) == [sample.name] and opens(viewer, sample.name)


def test_the_closing_time_of_a_deleted_match_is_dropped(files):
    for match_id in (158000001, 158000002):
        follow(viewer_for(files, Api()), {"cmd": "open", "match_id": match_id})
    assert {path.name for path in restarted(files).closed} == {"158000001.jsonl", "158000002.jsonl"}
    (files.sessions / "158000001.jsonl").unlink()
    restarted(files).set_delay(5)

    assert {path.name for path in restarted(files).closed} == {"158000002.jsonl"}


def test_a_match_followed_again_after_its_file_was_deleted_is_hidden_again(files):
    own_file = files.sessions / "158000001.jsonl"
    follow(viewer_for(files, Api()), {"cmd": "open", "match_id": 158000001})
    own_file.unlink()
    viewer = viewer_for(files, Api(), endless)
    viewer.closed[own_file] = time.time() - 5000

    async def play(page):
        await page.send("open", match_id=158000001)
        await page.until(own_file.exists)
        await page.send("delay", value=600)  # saves the settings while the match runs
        await page.until(lambda: {"type": "delay", "delay_s": 600} in page.told)

    with_pages(viewer, play)
    assert listed(restarted(files)) == [] and not opens(restarted(files), own_file.name)


def test_a_clock_set_back_does_not_hide_a_match_for_ever(files):
    follow(viewer_for(files, Api()), {"cmd": "open", "match_id": 158000001})
    viewer = restarted(files)
    viewer.set_delay(600)
    viewer.closed[files.sessions / "158000001.jsonl"] = time.time() + 30 * 86400

    assert listed(viewer) == ["158000001.jsonl"]


@pytest.mark.parametrize(
    "content", ["", "{", "[]", '{"delay_s": "x", "closed": 3}', '{"delay_s": NaN}', '{"delay_s": 1' + "0" * 400 + "}"]
)
def test_a_damaged_settings_file_does_not_stop_the_viewer(files, content):
    viewer_for(files, Api()).set_delay(600)
    for path in files.sessions.iterdir():
        path.write_text(content)
    viewer = restarted(files)

    assert viewer.delay_s == 0 and listed(viewer) == []


def test_a_match_whose_file_broke_off_stays_behind_its_delay_too(files):
    viewer = viewer_for(files, Api(), endless)
    own_file = files.sessions / "158000001.jsonl"

    async def play(page):
        await page.send("delay", value=600)
        await page.send("open", match_id=158000001)
        await page.until(own_file.exists)
        viewer.session.stop_saving(OSError(28, "No space left on device"))
        await page.send("home")
        await page.send("open_saved", name=own_file.name)
        await page.read(0.4)
        assert page.last("home")["saved"] == [] and page.shown == []
        assert page.header["state"] == "live"

    with_pages(viewer, play)


def test_a_match_replaced_by_another_stays_closed_until_its_delay_is_over(files):
    viewer = viewer_for(files, Api(), endless)

    async def play(page):
        await page.send("delay", value=600)
        await page.send("open", match_id=158000001)
        await page.until(lambda: (files.sessions / "158000001.jsonl").exists())
        await page.send("open", match_id=158000002)
        await page.send("open_saved", name="158000001.jsonl")
        await page.read(0.4)
        assert page.header["match_id"] == 158000002 and page.shown == []
        viewer.closed[files.sessions / "158000001.jsonl"] -= 601
        await page.send("open_saved", name="158000001.jsonl")
        await page.until(lambda: page.header["state"] == "saved" and page.shown)

    with_pages(viewer, play)


def test_stop_ends_the_match_and_another_match_replaces_it(files):
    feeds = []

    def feed(url):
        feeds.append(url)
        try:
            yield from endless(url)
        finally:
            feeds.remove(url)

    async def play(page):
        await page.send("open", match_id=158000001)
        await page.until(lambda: page.shown)
        await page.send("open", match_id=158000001)  # already followed: nothing happens
        await page.read(0.3)
        assert api.spectated == 1
        await page.send("open", match_id=158000002)
        await page.until(lambda: page.header["match_id"] == 158000002 and page.shown)
        assert len(feeds) == 1  # the first feed was let go
        await page.send("stop")
        await page.until(lambda: page.shown[-1] == {"type": "end", "error": "Stopped here."})
        await page.read(0.3)
        assert feeds == [] and page.shown[-1]["type"] == "end"

    api = Api()
    with_pages(viewer_for(files, api, feed), play)


@pytest.mark.parametrize("cancel", [("stop", {}), ("open", {"match_id": 158000002})])
def test_a_match_cancelled_while_it_opens_takes_no_spectate(files, cancel):
    spectated, starting, go_on = [], threading.Event(), threading.Event()

    def slow_start():
        starting.set()
        go_on.wait(5)

    api = Api()
    viewer = Viewer(
        files,
        api,
        lambda match_id: spectated.append(match_id) or "http://spectated",
        lambda url: match_feed(),
        slow_start,
    )

    async def play(page):
        await page.send("open", match_id=158000001)
        await page.until(starting.is_set)
        await page.send(cancel[0], **cancel[1])
        await page.until(lambda: any(m["type"] == "stopping" for m in page.told))
        go_on.set()
        await page.until(lambda: page.shown and page.shown[-1]["type"] == "end")
        await page.read(0.3)

    with_pages(viewer, play)
    assert spectated == ([158000002] if cancel[0] == "open" else [])


def test_closing_the_viewer_while_a_match_opens_takes_no_spectate(files):
    starting, go_on = threading.Event(), threading.Event()
    api = Api()

    def slow_start():
        starting.set()
        go_on.wait(5)

    async def play(page):
        await page.send("open", match_id=158000001)
        await page.until(starting.is_set)

    threading.Timer(1, go_on.set).start()
    with_pages(viewer_for(files, api, start_server=slow_start), play)
    assert go_on.is_set() and api.spectated == 0


def test_a_public_list_that_cannot_be_read_keeps_the_ratings_off(files):
    class NoList(Api):
        def __call__(self, url):
            if url.endswith("/matches/active"):
                raise OSError("offline")
            return super().__call__(url)

    header, seen = follow(viewer_for(files, NoList()), {"cmd": "open", "match_id": 158000001, "pregame": True})
    assert header["ratings"] is False and "could not be checked" in header["ratings_note"]
    assert {m["p_team0"] for m in seen if m["type"] == "tick"} == {0.5}


@pytest.mark.parametrize("cut", ["/matches/active", "/live/urls"])
def test_a_list_cut_midway_does_not_stop_a_match_from_opening(files, cut):
    class CutList(Api):
        def __call__(self, url):
            if url.endswith(cut):
                raise IncompleteRead(b"[{")
            return super().__call__(url)

    api = CutList()
    header, seen = follow(viewer_for(files, api), {"cmd": "open", "match_id": 158000001, "pregame": True})
    assert seen[-1]["type"] == "end" and header["error"] is None
    assert header["ratings"] is (cut != "/matches/active")  # without the public list the ratings stay off
    assert api.spectated == 1


def test_a_listed_match_without_a_mode_keeps_the_ratings_off(files):
    api = Api(active=[{"match_id": 158000001, "match_mode_parsed": None}])
    header, _ = follow(viewer_for(files, api), {"cmd": "open", "match_id": 158000001, "pregame": True})
    assert header["ratings"] is False


def test_another_game_mode_is_refused_before_a_spectate(files):
    api = Api(active=[{"match_id": 158000001, "game_mode": 4, "match_mode_parsed": "Unranked"}])
    header, _ = follow(viewer_for(files, api), {"cmd": "open", "match_id": 158000001}, until="error")
    assert "Street Brawl" in header["error"] and api.spectated == 0


@pytest.mark.parametrize("content", ["{}", '{"format_version": 1}', "not json"])
def test_a_model_that_does_not_fit_the_code_says_so(files, content):
    files.model.write_text(content)
    header, _ = follow(viewer_for(files, Api()), {"cmd": "open", "match_id": 158000001}, until="error")
    assert "does not fit this version" in header["error"] and "train_model" in header["error"]


def test_the_options_of_the_command_reach_the_match(files, tmp_path, monkeypatch):
    recording = tmp_path / "157000001-late.jsonl.gz"
    list(recorded(match_feed(), recording, threading.Event()))
    opened, served = [], []

    class Fake(Viewer):
        def __init__(self):
            super().__init__(files, Api())

        def open(self, *args, **options):
            opened.append((args, options))

        async def serve(self, port, ready):
            served.append(port)

    monkeypatch.setattr(viewer_module, "Viewer", Fake)
    options = ["viewer", "--no-browser", "--port", "8799", "--recording", str(recording), "--speed", "7", "--pregame"]
    assert cli.cmd_viewer(cli.parse_args(options)) == 0
    assert (opened, served) == ([((157000001, True), {"recording": recording, "speed": 7.0})], [8799])


def test_a_recording_plays_without_docker_a_spectate_or_a_saved_file(files, tmp_path):
    def refuse(*args):
        raise AssertionError("a recording needs nothing live")

    recording = tmp_path / "157000001.jsonl.gz"
    list(recorded(match_feed(), recording, threading.Event()))
    aired_ratings_file(recording).write_text(files.ratings.read_text())  # watched with the Night Shift odds
    viewer = Viewer(files, refuse, refuse, refuse, refuse)

    async def play(page):
        viewer.open(157000001, True, recording=recording, speed=1000)
        await page.until(lambda: page.shown and page.shown[-1]["type"] == "end")
        assert len([m for m in page.shown if m["type"] == "tick"]) >= 55
        assert {"type": "ratings", "applied": True} in page.shown

    with_pages(viewer, play)
    assert not files.sessions.exists()


def test_a_recording_with_a_damaged_ratings_file_says_so_on_the_page(files, tmp_path):
    recording = tmp_path / "157000001.jsonl.gz"
    list(recorded(match_feed(), recording, threading.Event()))
    aired_ratings_file(recording).write_text("{")
    viewer = viewer_for(files, Api())

    async def play(page):
        viewer.open(157000001, True, recording=recording, speed=1000)
        await page.until(lambda: page.shown and page.shown[-1]["type"] == "end")
        assert (
            viewer.session.header["ratings_note"]
            == f"Night Shift odds stay off: {aired_ratings_file(recording)} cannot be read."
        )

    with_pages(viewer, play)


def test_a_recording_not_known_to_be_night_shift_plays_without_the_ratings(files, tmp_path):
    recording = tmp_path / "157000001.jsonl.gz"
    list(recorded(match_feed(), recording, threading.Event()))
    viewer = viewer_for(files, Api())

    async def play(page):
        viewer.open(157000001, True, recording=recording, speed=1000)
        await page.until(lambda: page.shown and page.shown[-1]["type"] == "end")
        assert {m["p_team0"] for m in page.shown if m["type"] == "tick"} == {0.5}
        assert "not in the Night Shift history" in viewer.session.header["ratings_note"]

    with_pages(viewer, play)


def test_another_site_cannot_connect(files):
    async def go():
        port, ready = free_port(), asyncio.Event()
        server = asyncio.create_task(viewer_for(files, Api()).serve(port, ready.set))
        await asyncio.wait_for(ready.wait(), 5)
        with pytest.raises(InvalidStatus):
            async with connect(f"ws://127.0.0.1:{port}/ws", origin="https://example.com"):
                pass
        status = await asyncio.to_thread(lambda: urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).status)
        server.cancel()
        return status

    assert asyncio.run(go()) == 200
