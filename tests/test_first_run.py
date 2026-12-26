"""What is missing before a live match, and the button that puts it right.

The start page gets {"type": "setup", "lines": [{"id", "text", "button", "link"}]}, with a line for each problem and
none for what works. A button sends {"cmd": "setup", "value": id}. Without a button there is nothing to press; with
a link the button only opens it. The ids are docker, feed, results and update.
Docker is a small script in these tests, and git is the real one on two temporary folders.
"""

import asyncio
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from test_start import FIRST, Broadcasts, evening, files, long_match, tick_at
from test_start_page import Nothing, of
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidHandshake

from deadlock_winprob import first_run
from deadlock_winprob.container import ensure_container, run_command
from deadlock_winprob.doctor import PATCH, checks
from deadlock_winprob.first_run import UPDATED, Setup
from deadlock_winprob.preflight import WatchError
from deadlock_winprob.stream_server import FRONTEND, pages_version

assert files  # the fixture, used by name
ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the stand-ins are shell scripts")
DAY_S = 86400
PAGE = {"matches": [], "total_pages": 1}

DOCKER = """#!/bin/sh
cd "{here}" || exit 9
echo "$@" >> calls
[ -e off ] && {{ echo "Cannot connect to the Docker daemon" >&2; exit 1; }}
[ -e waking ] && {{ echo "request returned 500 Internal Server Error for API route" >&2; exit 1; }}
case "$1" in
    inspect) [ -e container ] || exit 1; echo true;;
    image) [ -e image ] || {{ echo "Error: No such image" >&2; exit 1; }}; cat image;;
    build)
        echo $$ > building
        while [ -e hold ]; do sleep 0.02; done
        [ -e broken ] && {{ echo "ERROR: could not reach the registry"; echo "View build details: docker-desktop://dashboard"; exit 1; }}
        for word; do case "$word" in winprob.patch=*) echo "${{word#*=}}" > image;; esac; done;;
    rm) rm -f container;;
esac
exit 0
"""


class Computer:
    """A computer with Docker running, the live feed installed and fresh past results. A test takes things away."""

    def __init__(self, files, folder, monkeypatch):
        self.files, self.docker, self.app = files, folder / "docker", folder / "Docker.app"
        self.docker.mkdir()
        self.app.touch()
        script = self.docker / "docker"
        script.write_text(DOCKER.format(here=self.docker))
        script.chmod(0o755)
        monkeypatch.setenv("PATH", f"{self.docker}:/usr/bin:/bin")
        monkeypatch.setattr(first_run, "CHECK_EVERY_S", 0.05)
        self.image(self.patch())
        self.set("container")
        files.history = folder / "history.json"
        files.history.write_text(json.dumps([PAGE]))
        self.free, self.opened, self.downloads = 50e9, [], []
        self.folder = folder / "a copy from a zip"
        self.folder.mkdir()

    @staticmethod
    def patch():
        return hashlib.sha256(PATCH.read_bytes()).hexdigest()

    def set(self, name, there=True):
        (self.docker / name).touch() if there else (self.docker / name).unlink(missing_ok=True)

    def image(self, label):
        (self.docker / "image").write_text(label + "\n")

    def calls(self, first):
        path = self.docker / "calls"
        return [line for line in (path.read_text().splitlines() if path.exists() else []) if line.split()[0] == first]

    def open_app(self, app):
        self.opened.append(app)

    def download(self, path):
        self.downloads.append(path)
        path.write_text(json.dumps([PAGE]))
        return 0

    def setup(self, **changes):
        options = {
            "docker_app": self.app,
            "open_app": self.open_app,
            "free_bytes": lambda: self.free,
            "download": self.download,
            "folder": self.folder,
        }
        return Setup(self.files, **{**options, **changes})


@pytest.fixture
def computer(files, tmp_path, monkeypatch):
    return Computer(files, tmp_path, monkeypatch)


def lines(message):
    return {line["id"]: line for line in message["lines"]}


def shows(name, text="", button=None):
    """A setup message with this line."""

    def found(m):
        line = lines(m).get(name) if m["type"] == "setup" else None
        return line is not None and text in line["text"] and (button is None or line["button"] == button)

    return found


def without(name):
    return lambda m: m["type"] == "setup" and name not in lines(m)


def run(computer, play, api=None, **changes):
    """An evening on this computer. play gets the desk and a start page."""

    async def go(desk):
        desk.program.setup = computer.setup(**changes)
        start = await desk.page("start")
        await start.until(of("setup"))
        await play(desk, start)

    evening(computer.files, api or Nothing(), go)


async def quiet(page, seconds=0.4):
    """What the page is sent in that time."""
    place = len(page.seen)
    await asyncio.sleep(seconds)
    return page.seen[place:]


# Silent when all is well


def test_nothing_is_said_when_everything_is_there(computer):
    async def play(desk, start):
        await quiet(start)
        assert [m["lines"] for m in start.of("setup")] == [[]]  # once, and not again as long as nothing changes

    run(computer, play)
    assert not computer.calls("build") and not computer.downloads and not computer.opened


# Docker


def test_docker_is_started_from_the_page_and_the_line_goes_once_it_answers(computer):
    computer.set("off")

    async def play(desk, start):
        only = await start.until(shows("docker", "Docker is not running", "Start Docker"))
        assert await (await desk.page("start")).until(of("setup")) == only  # a page opened later is told at once
        assert set(lines(only)) == {"docker"}  # nothing can be said about the live feed yet
        await start.send("setup", value="docker")
        await start.until(shows("docker", "Docker is starting", ""))
        assert computer.opened == [computer.app]
        computer.set("off", False)
        await start.until(without("docker"), after=len(start.seen))
        place = len(start.seen)
        computer.set("off")
        await start.until(
            shows("docker", "Docker is not running", "Start Docker"), after=place
        )  # closed later: not "starting"

    run(computer, play)


def test_a_docker_that_was_never_opened_is_started_too(computer, monkeypatch):
    """Its command is only there after the first start."""
    monkeypatch.setenv("PATH", str(computer.folder))  # nothing is there: a real docker can be in /usr/bin

    async def play(desk, start):
        await start.until(shows("docker", "Docker is not running", "Start Docker"))

    run(computer, play)


def test_a_docker_that_does_not_start_can_be_started_again(computer, monkeypatch):
    computer.set("off")

    async def play(desk, start):
        await start.send("setup", value="docker")
        await start.until(shows("docker", "Docker is starting"))
        monkeypatch.setattr(first_run, "DOCKER_WAIT_S", 0)
        await start.until(shows("docker", "Docker did not start", "Start Docker"))

    run(computer, play)


def test_without_docker_the_page_has_the_link_to_get_it(computer, monkeypatch):
    computer.app.unlink()
    monkeypatch.setenv("PATH", str(computer.folder))  # nothing is there: a real docker can be in /usr/bin

    async def play(desk, start):
        line = lines(await start.until(shows("docker", "Docker is not installed")))["docker"]
        assert line["link"].startswith("https://www.docker.com/") and line["button"]
        await start.send("setup", value="docker")
        await quiet(start)
        assert computer.opened == []

    run(computer, play)


def test_docker_installed_while_the_program_was_open_needs_a_new_start(computer, monkeypatch):
    """The program looks for it where it was told to when it started."""
    monkeypatch.setattr(first_run, "DOCKER_WAIT_S", 0.2)
    monkeypatch.setenv("PATH", str(computer.folder))  # nothing is there: a real docker can be in /usr/bin

    async def play(desk, start):
        await start.until(shows("docker"))
        await start.send("setup", value="docker")
        await start.until(shows("docker", "close the program and start it again", ""))

    run(computer, play)


def test_nothing_is_said_about_the_live_feed_while_docker_wakes_up(computer):
    computer.set("waking")

    async def play(desk, start):
        await quiet(start)
        assert all("feed" not in lines(m) for m in start.of("setup"))

    run(computer, play)


def test_docker_without_its_app_gets_only_the_line(computer):
    """Linux, where it is a service."""
    computer.set("off")

    async def play(desk, start):
        line = lines(await start.until(shows("docker", "Docker is not running")))["docker"]
        assert not line["button"] and not line["link"]

    run(computer, play, docker_app=None)


# The live feed


@pytest.mark.parametrize(
    "label, says",
    [
        (None, "The live feed is not installed"),
        ("another patch", "The live feed needs an update"),
        ("<no value>", "The live feed needs an update"),
    ],
)
def test_the_live_feed_is_installed_with_one_button(computer, label, says):
    if label is None:
        computer.set("image", False)
        computer.set("container", False)
    else:
        computer.image(label)
    computer.set("hold")

    async def play(desk, start):
        await start.until(shows("feed", says, "Install"))
        for _ in range(2):  # pressed twice
            await start.send("setup", value="feed")
        await start.until(shows("feed", "min", ""))
        computer.set("hold", False)
        await start.until(without("feed"), after=len(start.seen))

    run(computer, play)
    (build,) = computer.calls("build")
    assert "live-events-patched:local" in build and build.endswith(str(ROOT / "server"))
    assert not (computer.docker / "container").exists()  # it ran the old image: the next match makes a new one
    assert all("live-events-patched" in call for call in computer.calls("rm"))


def test_an_install_that_fails_says_why_and_can_be_pressed_again(computer):
    computer.image("another patch")
    computer.set("broken")

    async def play(desk, start):
        await start.send("setup", value="feed")
        await start.until(shows("feed", "could not reach the registry", "Install"))
        assert (computer.docker / "container").exists()  # the old one still works
        computer.set("broken", False)
        await start.send("setup", value="feed")
        await start.until(without("feed"), after=len(start.seen))
        computer.set("image", False)
        await start.until(shows("feed", "The live feed is not installed"))  # the old reason is gone

    run(computer, play)


def test_an_install_needs_4_gb_and_says_how_much_is_missing(computer):
    computer.set("image", False)
    computer.free = 2.5e9

    async def play(desk, start):
        await start.send("setup", value="feed")
        await start.until(shows("feed", "1.5 GB", "Install"))

    run(computer, play)
    assert not computer.calls("build")


def test_no_match_opens_while_the_live_feed_is_being_installed(computer):
    """Its container is removed at the end."""
    computer.image("another patch")
    computer.set("hold")
    api = Broadcasts({FIRST: long_match()})

    async def play(desk, start):
        await start.send("setup", value="feed")
        await start.until(shows("feed", "min"))
        await start.send("open", match_id=FIRST)
        assert "live feed" in (await start.until(of("refused")))["text"]
        computer.set("hold", False)
        await start.until(without("feed"), after=len(start.seen))
        await desk.open(start, FIRST)

    run(computer, play, api)


def test_closing_the_program_ends_an_install(computer):
    computer.image("another patch")
    computer.set("hold")

    async def play(desk, start):
        await start.send("setup", value="feed")
        while not (computer.docker / "building").exists():
            await asyncio.sleep(0.02)

    run(computer, play)
    pid = int((computer.docker / "building").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_a_match_without_the_live_feed_says_so_and_nothing_is_looked_for_on_the_internet():
    calls = []

    def docker(args):
        calls.append(args)
        missing = (
            "Error: No such object"
            if args[1] == "inspect"
            else "Error response from daemon: No such image: live-events-patched:local"
        )
        return subprocess.CompletedProcess(args, 1, "", missing)

    with pytest.raises(WatchError, match="live feed is not installed"):
        ensure_container(docker)
    assert "--pull=never" in calls[-1]


def test_the_doctor_gives_the_command_that_the_button_runs(files):
    broken = checks(lambda args: subprocess.CompletedProcess(args, 1, "", "No such object"), 0, lambda: 50e9)

    assert any("docker build" in check.message and "server" in check.message for check in broken)


# The past results


def test_no_match_opens_while_the_results_are_being_downloaded(computer):
    """It would be played without them."""
    computer.files.history.unlink()
    api, go = Broadcasts({FIRST: long_match()}), threading.Event()

    def slow(path):
        go.wait(10)
        return computer.download(path)

    async def play(desk, start):
        await start.send("setup", value="results")
        await start.until(shows("results", "Downloading", ""))
        await start.send("open", match_id=FIRST)
        assert "past results" in (await start.until(of("refused")))["text"]
        go.set()
        await start.until(without("results"), after=len(start.seen))
        await desk.open(start, FIRST)

    run(computer, play, api, download=slow)


def test_missing_results_are_downloaded_with_one_button(computer):
    computer.files.history.unlink()
    computer.files.ratings.unlink()

    async def play(desk, start):
        await start.until(shows("results", "past results", "Download"))
        await start.send("setup", value="results")
        await start.until(without("results"), after=len(start.seen))

    run(computer, play)
    assert json.loads(computer.files.history.read_text()) == [PAGE] and "players" in json.loads(
        computer.files.ratings.read_text()
    )


@pytest.mark.parametrize("days, says", [(2.9, None), (5, "5 days old")])
def test_results_older_than_3_days_are_mentioned(computer, days, says):
    old = time.time() - days * DAY_S
    os.utime(computer.files.history, (old, old))

    async def play(desk, start):
        if says:
            await start.until(shows("results", says, "Download"))
        else:
            assert "results" not in lines(start.of("setup")[-1])

    run(computer, play)


@pytest.mark.parametrize("kind", ["no connection", "not what was expected"])
def test_a_download_that_fails_keeps_the_old_results(computer, kind):
    before = [path.read_bytes() for path in (computer.files.history, computer.files.ratings)]
    old = time.time() - 5 * DAY_S
    os.utime(computer.files.history, (old, old))

    def fails(path):
        if kind == "no connection":
            raise OSError("no route to host")
        path.write_text('[{"matches": [{}]}]')
        return 1

    async def play(desk, start):
        await start.send("setup", value="results")
        await start.until(shows("results", "not downloaded", "Download"))

    run(computer, play, download=fails)
    assert [path.read_bytes() for path in (computer.files.history, computer.files.ratings)] == before
    assert not list(computer.files.history.parent.glob("*.part"))


# During a match


def test_during_a_match_only_docker_is_mentioned_and_nothing_else_runs(computer):
    computer.image("another patch")
    computer.files.history.unlink()
    api = Broadcasts({FIRST: long_match()})

    async def play(desk, start):
        await start.until(shows("feed"))
        place = len(start.seen)
        await desk.open(start, FIRST)
        await start.until(lambda m: m["type"] == "setup" and m["lines"] == [], after=place)
        for name in ("feed", "results", "update"):
            place = len(start.seen)
            await start.send("setup", value=name)
            assert "match is open" in (await start.until(of("refused"), after=place))["text"]
        computer.set("off")
        await start.until(shows("docker", "Docker is not running", "Start Docker"))
        await start.send("setup", value="docker")
        await start.until(shows("docker", "Docker is starting"))

    run(computer, play, api)
    assert not computer.calls("build") and not computer.calls("rm") and not computer.downloads


@pytest.mark.parametrize(
    "error",
    [
        PermissionError(13, "Permission denied"),
        OSError(24, "Too many open files"),
        UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"),
    ],
)
def test_a_check_that_fails_does_not_end_the_broadcast(computer, error):
    api, broken = Broadcasts({FIRST: long_match()}), threading.Event()

    def docker(args):
        if broken.is_set():
            raise error
        return run_command(args)

    async def play(desk, start):
        overlay = await desk.page("overlay")
        await desk.open(start, FIRST)
        await overlay.until(tick_at(199))
        broken.set()
        await quiet(overlay)
        await start.send("swap_sides")
        await overlay.until(of("settings"), after=len(overlay.seen))
        assert start.of("match")[-1]["state"] == "live"

    run(computer, play, api, run=docker)


def test_a_live_match_in_the_viewer_is_not_disturbed_either(computer):
    computer.image("another patch")
    api = Broadcasts({FIRST: long_match()})

    async def play(desk, start):
        await start.until(shows("feed"))
        viewer, place = await desk.page("ws"), len(start.seen)
        await viewer.send("open", match_id=FIRST)
        await viewer.until(lambda m: m["type"] == "session" and m["header"] and m["header"]["state"] == "live")
        await start.until(without("feed"), after=place)
        for name in ("feed", "results", "update"):
            place = len(start.seen)
            await start.send("setup", value=name)
            assert "in the viewer" in (await start.until(of("refused"), after=place))["text"]

    run(computer, play, api)
    assert not computer.calls("build") and not computer.calls("rm")


def test_the_viewer_opens_nothing_during_an_install(computer):
    computer.image("another patch")
    computer.set("hold")
    api = Broadcasts({FIRST: long_match()})

    async def play(desk, start):
        await start.send("setup", value="feed")
        await start.until(shows("feed", "min"))
        viewer = await desk.page("ws")
        await viewer.send("open", match_id=FIRST)
        refused = await viewer.until(
            lambda m: m["type"] == "session" and m["header"] and m["header"]["state"] == "error"
        )
        assert "live feed" in refused["header"]["error"]
        computer.set("hold", False)
        await start.until(without("feed"), after=len(start.seen))

    run(computer, play, api)
    assert not api.spectated


# Update


def git(folder, *args):
    who = {
        f"GIT_{role}_{what}": value
        for role in ("AUTHOR", "COMMITTER")
        for what, value in (("NAME", "Test"), ("EMAIL", "test@example.com"))
    }
    done = subprocess.run(
        ["git", *args], cwd=folder, env={**os.environ, **who}, capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


def commit(folder, name, text):
    (folder / name).write_text(text)
    git(folder, "add", name)
    git(folder, "commit", "-m", f"Change {name}")


@pytest.fixture
def clone(computer, tmp_path, monkeypatch):
    """A clone that is one version behind."""
    for name in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM"):
        monkeypatch.setenv(name, os.devnull)
    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "-b", "main")
    commit(origin, "page.html", "old")
    git(tmp_path, "clone", str(origin), "clone")
    commit(origin, "page.html", "new")
    computer.folder = tmp_path / "clone"
    return computer


def test_a_new_version_is_put_in_place_and_the_program_ends_to_be_started_again(clone):
    async def play(desk, start):
        panel, overlay = await desk.page("panel"), await desk.page("overlay")
        await start.until(shows("update", "new version", "Update"))
        await start.send("setup", value="update")
        for page in (start, panel, overlay):
            await asyncio.wait_for(page.reading, 5)
        assert desk.program.exit_code == UPDATED

    run(clone, play)
    assert (clone.folder / "page.html").read_text() == "new"


def test_every_page_is_told_the_version_of_its_files_before_anything_else(computer):
    async def play(desk, start):
        pages = [start, await desk.page("panel"), await desk.page("overlay"), await desk.page("ws")]
        for page in pages:
            await page.until(of("pages"))
        assert [page.seen[0] for page in pages] == [{"type": "pages", "version": pages_version(FRONTEND)}] * 4

    run(computer, play)


def test_the_version_changes_with_the_code_of_a_page_and_not_with_a_picture(tmp_path):
    (tmp_path / "viewer").mkdir()
    page, picture = tmp_path / "viewer" / "app.js", tmp_path / "walker.png"
    page.write_text("old")
    first = pages_version(tmp_path)

    picture.write_bytes(b"new")
    assert pages_version(tmp_path) == first
    page.write_text("new")
    assert pages_version(tmp_path) != first


def test_no_match_opens_once_an_update_has_begun(clone, monkeypatch):
    """Also between its end and the next look of the program, which ends it."""
    api = Broadcasts({FIRST: long_match()})

    async def play(desk, start):
        await start.until(shows("update"))
        monkeypatch.setattr(first_run, "CHECK_EVERY_S", 1.5)
        await asyncio.sleep(0.1)
        place = len(start.seen)
        await start.send("setup", value="update")
        await start.send("open", match_id=FIRST)
        await start.until(of("refused"), after=place)
        while not desk.program.setup.updated:
            await asyncio.sleep(0.01)
        await start.send("open", match_id=FIRST)
        await asyncio.wait_for(start.reading, 5)

    run(clone, play, api)
    assert not api.spectated


@pytest.mark.parametrize("other", ["feed", "results"])
def test_no_update_while_something_else_runs(clone, other):
    """It would end the program under it."""
    clone.image("another patch")
    clone.set("hold")
    clone.files.history.unlink()
    go = threading.Event()

    def slow(path):
        go.wait(10)
        return clone.download(path)

    async def play(desk, start):
        await start.until(shows("update"))
        place = len(start.seen)
        for name in (other, "update"):
            await start.send("setup", value=name)
        await start.until(without("update"), after=place)
        go.set()
        clone.set("hold", False)
        await start.until(shows("update"), after=len(start.seen))
        assert desk.program.exit_code == 0

    run(clone, play, download=slow)
    assert (clone.folder / "page.html").read_text() == "old"


def test_an_update_that_fails_says_why(clone):
    """Not the last line, which is advice."""
    commit(clone.folder.parent / "origin", "notes.txt", "theirs")
    (clone.folder / "notes.txt").write_text("mine")

    async def play(desk, start):
        await start.until(shows("update"))
        await start.send("setup", value="update")
        await start.until(shows("update", "would be overwritten", "Update"))

    run(clone, play)
    assert (clone.folder / "notes.txt").read_text() == "mine"


def test_versions_are_looked_for_once_an_hour(clone, monkeypatch):
    looks = []
    monkeypatch.setattr(Setup, "look_for_update", lambda setup: looks.append(1))

    async def play(desk, start):
        await quiet(start)
        desk.program.setup.looked_at -= 3700
        await quiet(start)

    run(clone, play)
    assert len(looks) == 2


def test_nothing_is_said_about_versions_without_a_newer_one(clone):
    git(clone.folder, "pull", "--ff-only")

    async def play(desk, start):
        assert all(
            "update" not in lines(m)
            for m in start.of("setup") + [m for m in await quiet(start) if m["type"] == "setup"]
        )

    run(clone, play)


@pytest.mark.parametrize("kind", ["a zip", "a zip inside a clone", "another branch", "no connection"])
def test_a_copy_that_cannot_be_updated_has_no_button(clone, tmp_path, kind):
    if kind == "a zip":
        (clone.folder / ".git").rename(tmp_path / "gone")
    elif kind == "a zip inside a clone":
        clone.folder = clone.folder / "winprob"
        clone.folder.mkdir()
    elif kind == "another branch":
        git(clone.folder, "checkout", "-b", "mine")
    else:
        (tmp_path / "origin").rename(tmp_path / "moved")

    async def play(desk, start):
        await quiet(start)
        assert all("update" not in lines(m) for m in start.of("setup"))

    run(clone, play)


@pytest.mark.parametrize("kind", ["a changed file", "a commit of its own"])
def test_files_changed_by_hand_are_never_touched(clone, kind):
    if kind == "a changed file":
        (clone.folder / "page.html").write_text("mine")
    else:
        commit(clone.folder, "page.html", "mine")
    before = git(clone.folder, "rev-parse", "HEAD")

    async def play(desk, start):
        await start.until(shows("update"))
        await start.send("setup", value="update")
        await start.until(shows("update", "changed by hand"))
        assert desk.program.exit_code == 0

    run(clone, play)
    assert (clone.folder / "page.html").read_text() == "mine" and git(clone.folder, "rev-parse", "HEAD") == before
    assert git(clone.folder, "stash", "list") == ""


def test_git_never_asks_for_a_password(clone, monkeypatch):
    seen = []
    real = subprocess.run

    def spy(args, **options):
        if args[0] == "git":
            env = options.get("env") or os.environ
            seen.append((env.get("GIT_TERMINAL_PROMPT"), env.get("GCM_INTERACTIVE"), env.get("GIT_SSH_COMMAND")))
        return real(args, **options)

    monkeypatch.setattr(first_run.subprocess, "run", spy)

    async def play(desk, start):
        await start.until(shows("update"))

    run(clone, play)
    assert seen and set(seen) == {("0", "never", "ssh -oBatchMode=yes")}


# Another website


def test_another_website_can_press_nothing(computer):
    computer.set("off")

    async def play(desk, start):
        with pytest.raises(InvalidHandshake):
            await connect(f"ws://127.0.0.1:{desk.port}/start", origin="https://example.com")
        for value in ("docker; rm", None, 3, ["docker"]):
            await start.send("setup", value=value)
        await quiet(start)
        assert computer.opened == []

    run(computer, play)
