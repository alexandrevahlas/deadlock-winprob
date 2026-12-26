"""What is missing before a live match: Docker, the live feed, fresh past results, or a newer version of this
tool. The start page shows a line for each problem, with the button that puts it right, and nothing for what works.
"""

import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from http.client import HTTPException
from pathlib import Path
from typing import Any

from deadlock_winprob.doctor import PATCH, build_command, image_state
from deadlock_winprob.pregame import build_ratings, fetch_history, read_history, save_ratings
from deadlock_winprob.stream_server import reason
from deadlock_winprob.viewer import Files
from deadlock_winprob.watch import CONTAINER, Run, container_state, run_command

ROOT = Path(__file__).resolve().parents[2]
GET_DOCKER = "https://www.docker.com/products/docker-desktop/"
UPDATED = 75  # the exit code after an update: the Start file then starts the program again
CHECK_EVERY_S = 2
DOCKER_WAIT_S = 120
NEEDED_BYTES = 4e9  # to build the live feed: it used up to 2.7 GB
OLD_DAYS = 3
LOOK_EVERY_S = 3600  # for a newer version
CHANGED = "Not updated: files of this folder were changed by hand"


class Problem(Exception):
    """Why a button did not do it, as the page says it."""


def docker_desktop() -> Path | None:
    """Where the app is when it is installed, None on Linux, where Docker is a service."""
    if sys.platform == "darwin":
        return Path("/Applications/Docker.app")
    if sys.platform == "win32":
        return Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Docker" / "Docker" / "Docker Desktop.exe"
    return None


DOCKER_DESKTOP = docker_desktop()


def open_app(app: Path) -> None:
    subprocess.Popen(["open", str(app)] if sys.platform == "darwin" else [str(app)])


def why(output: str) -> str:
    """The line of a failed command that says why: git and Docker go on with advice after it."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    reasons = [line.partition(":")[2].strip() for line in lines if line.lower().startswith(("fatal:", "error:"))]
    return (reasons or lines[-1:] or ["no reason given"])[0][:200]


def has_git() -> bool:
    """On a Mac without Apple's developer tools, git is a stand-in that only opens a window to install them."""
    git = shutil.which("git")
    if git == "/usr/bin/git" and sys.platform == "darwin":
        return subprocess.run(["xcode-select", "-p"], capture_output=True).returncode == 0
    return git is not None


class Setup:
    """check() looks at the computer and press() starts what a button does, in a thread of its own."""

    def __init__(
        self,
        files: Files,
        run: Run = run_command,
        docker_app: Path | None = DOCKER_DESKTOP,
        open_app: Callable[[Path], None] = open_app,
        free_bytes: Callable[[], int] = lambda: shutil.disk_usage(ROOT).free,
        download: Callable[[Path], int] = fetch_history,
        folder: Path = ROOT,
    ) -> None:
        self.files, self.run, self.docker_app, self.open_app = files, run, docker_app, open_app
        self.free_bytes, self.download, self.folder = free_bytes, download, folder
        self.lines: list[dict[str, str]] = []
        self.busy: dict[str, float] = {}  # what a button started, and since when
        self.problems: dict[str, str] = {}  # why it did not work
        self.docker_since: float | None = None  # when Docker was asked to start
        self.newer = self.updated = self.closed = False
        self.looked_at = float("-inf")
        self.build: subprocess.Popen | None = None

    def check(self, in_match: bool) -> list[dict[str, str]]:
        """The lines to show. During a match only Docker, which the live feed needs."""
        docker = self.docker_line()
        found = [docker]
        if not in_match:
            found += [None if docker else self.feed_line(), self.results_line(), self.update_line()]
        self.lines = [line for line in found if line]
        return self.lines

    def docker_line(self) -> dict[str, str] | None:
        if container_state(self.run) != "no docker":
            self.docker_since = None
            return None
        app = self.docker_app is not None and self.docker_app.exists()
        if not app and shutil.which("docker") is None:
            return line("docker", "Docker is not installed", "Get Docker Desktop", GET_DOCKER)
        if self.docker_since is not None and time.monotonic() - self.docker_since < DOCKER_WAIT_S:
            return line("docker", "Docker is starting")
        if self.docker_since is not None and shutil.which("docker") is None:
            return line(
                "docker", "Docker was installed while this program was open: close the program and start it again"
            )
        return line(
            "docker",
            "Docker is not running" if self.docker_since is None else "Docker did not start",
            "Start Docker" if app else "",
        )

    def feed_line(self) -> dict[str, str] | None:
        if (since := self.busy.get("feed")) is not None:
            return line(
                "feed", f"Installing the live feed, about 5 min: {int(time.monotonic() - since) // 60} min so far"
            )
        state = image_state(self.run)
        if state in ("current", "no docker"):
            return None
        text = "The live feed is not installed" if state == "missing" else "The live feed needs an update"
        return line("feed", self.problems.get("feed", text), "Install")

    def results_line(self) -> dict[str, str] | None:
        if "results" in self.busy:
            return line("results", "Downloading the past results")
        history = self.files.history
        text = "The past results are missing"
        if history.exists() and self.files.ratings.exists():
            days = (time.time() - history.stat().st_mtime) / 86400
            if days <= OLD_DAYS:
                return None
            text = f"The past results are {int(days)} days old"
        return line("results", self.problems.get("results", text), "Download")

    def update_line(self) -> dict[str, str] | None:
        if "update" in self.busy:
            return line("update", "Updating")
        if time.monotonic() - self.looked_at > LOOK_EVERY_S:
            self.looked_at = time.monotonic()
            threading.Thread(target=self.look_for_update, daemon=True).start()
        if not self.newer or self.busy:
            return None
        return line("update", self.problems.get("update", "A new version is ready"), "Update")

    def press(self, name: Any) -> None:
        """Only a button that is on the page can be pressed, and only once until it is done."""
        if (
            not any(shown["id"] == name and shown["button"] and not shown["link"] for shown in self.lines)
            or name in self.busy
        ):
            return
        if name == "docker":
            self.docker_since = time.monotonic()
            self.open_app(self.docker_app)
        elif name != "update" or not self.busy:
            self.busy[name] = time.monotonic()
            self.problems.pop(name, None)
            threading.Thread(target=self.work, args=(name,), daemon=True).start()

    def work(self, name: str) -> None:
        try:
            {"feed": self.install, "results": self.download_results, "update": self.update}[name]()
        except Problem as problem:
            self.problems[name] = str(problem)
        except Exception as error:  # whatever went wrong, the page has to say it
            self.problems[name] = f"It did not work: {error or type(error).__name__}"
        finally:
            del self.busy[name]

    def in_the_way(self) -> str:
        """Why no match can open now, "" if one can. An install ends by removing the live feed's container."""
        if "feed" in self.busy:
            return "Not while the live feed is being installed."
        if "results" in self.busy:
            return "Not while the past results are being downloaded."
        return "Not during an update." if self.updated or "update" in self.busy else ""

    def install(self) -> None:
        missing = NEEDED_BYTES - self.free_bytes()
        if missing > 0:
            raise Problem(f"The live feed needs 4 GB of free disk to install: {missing / 1e9:.1f} GB are missing")
        log = self.files.history.with_name("live-feed-build.log")
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("wb") as out:
            self.build = subprocess.Popen(build_command(PATCH), stdout=out, stderr=subprocess.STDOUT)
            if self.closed:
                self.build.terminate()
            code = self.build.wait()
        if code != 0:
            print(f"warning: the live feed was not installed. What Docker said is in {log}")
            raise Problem(f"The live feed was not installed: {why(log.read_text(encoding='utf-8', errors='replace'))}")
        self.run(["docker", "rm", "-f", CONTAINER])  # it runs the old image; the next match makes a new one

    def download_results(self) -> None:
        """The new files take the place of the old ones only once both are whole."""
        history, ratings = self.files.history, self.files.ratings
        new_history, new_ratings = history.with_suffix(".part"), ratings.with_suffix(".part")
        try:
            history.parent.mkdir(parents=True, exist_ok=True)
            self.download(new_history)
            save_ratings(build_ratings(read_history(new_history)), new_ratings)
            os.replace(new_ratings, ratings)
            os.replace(new_history, history)
        except OSError as error:
            raise Problem(
                f"The past results were not downloaded: {getattr(error, 'reason', None) or reason(error)}"
            ) from error
        except (HTTPException, ValueError, KeyError, TypeError, AttributeError) as error:
            raise Problem("The past results were not downloaded: the answer could not be read") from error
        finally:
            new_history.unlink(missing_ok=True)
            new_ratings.unlink(missing_ok=True)

    def git(self, *args: str) -> subprocess.CompletedProcess:
        """Never asks for a password: nobody would see the question."""
        silent = {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "LC_ALL": "C"}  # in English, for why()
        env = {"GIT_SSH_COMMAND": "ssh -oBatchMode=yes", **os.environ, **silent}
        return subprocess.run(["git", *args], cwd=self.folder, env=env, capture_output=True, text=True, timeout=120)

    def count(self, commits: str) -> int:
        return int(self.git("rev-list", "--count", commits).stdout or 0)

    def look_for_update(self) -> None:
        """Only in a git clone on its main branch. A copy from a zip is downloaded again by hand."""
        try:
            on_main = (
                (self.folder / ".git").exists()
                and has_git()
                and self.git("branch", "--show-current").stdout.strip() == "main"
            )
            self.newer = (
                on_main
                and self.git("fetch", "--quiet", "origin", "main").returncode == 0
                and self.count("HEAD..FETCH_HEAD") > 0
            )
        except (OSError, ValueError, subprocess.TimeoutExpired):
            self.newer = False

    def update(self) -> None:
        """Move forward to the newer version, or leave everything as it is."""
        if self.git("status", "--porcelain", "--untracked-files=no").stdout.strip() or self.count("FETCH_HEAD..HEAD"):
            raise Problem(CHANGED)
        pulled = self.git("pull", "--ff-only", "origin", "main")
        if pulled.returncode != 0:
            raise Problem(f"Not updated: {why(pulled.stderr)}")
        self.updated = True

    def close(self) -> None:
        """End a build that is running: nobody would see how it ends."""
        self.closed = True
        if self.build is not None and self.build.poll() is None:
            self.build.terminate()
            self.build.wait()


def line(name: str, text: str, button: str = "", link: str = "") -> dict[str, str]:
    return {"id": name, "text": text, "button": button, "link": link}
