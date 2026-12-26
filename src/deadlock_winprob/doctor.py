"""Readiness check before a live session: one line per check, OK or what to do."""

import hashlib
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from deadlock_winprob.container import IMAGE, Run, container_state, run_command
from deadlock_winprob.files import ROOT
from deadlock_winprob.find_match import HEROES_CACHE
from deadlock_winprob.live_runner import DEFAULT_MODEL
from deadlock_winprob.spectates import SPECTATE_LOG, spectates_left

PATCH = ROOT / "server" / "live-events.patch"
PATCH_LABEL = "winprob.patch"
MIN_FREE_GB = 5


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    message: str
    note: bool = False  # something to know that stops nothing

    def line(self) -> str:
        return f"{'NOTE' if self.note else 'OK  ' if self.ok else 'FIX '} {self.name}: {self.message}"


def check_container(run: Run) -> Check:
    state = container_state(run)
    messages = {
        "running": (True, "live-events container running"),
        "stopped": (True, "live-events container stopped; `winprob watch` starts it"),
        "missing": (
            False,
            "no live-events container: build the image, `winprob start` or `winprob watch` then runs it",
        ),
        "no docker": (False, "Docker is not running: start Docker Desktop"),
    }
    ok, message = messages[state]
    return Check("docker", ok, message)


def build_command(patch: Path = PATCH) -> list[str]:
    """Builds the live feed from server/Dockerfile. The label says from which patch."""
    label = f"{PATCH_LABEL}={hashlib.sha256(patch.read_bytes()).hexdigest()}"
    return ["docker", "build", "--progress=plain", "-t", IMAGE, "--label", label, str(patch.parent)]


def image_state(run: Run, patch: Path = PATCH) -> str:
    """One of "current", "missing", "unlabelled", "another patch", or "no docker"."""
    try:
        result = run(["docker", "image", "inspect", "-f", f'{{{{index .Config.Labels "{PATCH_LABEL}"}}}}', IMAGE])
    except (OSError, subprocess.TimeoutExpired):
        return "no docker"
    if result.returncode != 0:
        return "missing" if "No such" in result.stderr else "no docker"  # it answers with other errors while it starts
    label = result.stdout.strip()
    if not label or label == "<no value>":
        return "unlabelled"
    return "current" if label == hashlib.sha256(patch.read_bytes()).hexdigest() else "another patch"


def check_image(run: Run, patch: Path = PATCH) -> Check:
    build = f"press Install on the start page, or run `{' '.join(build_command(patch))}`"
    messages = {
        "current": f"{IMAGE} built from the current patch",
        "missing": f"no image {IMAGE}: {build}",
        "unlabelled": f"{IMAGE} has no {PATCH_LABEL} label to check it: rebuild with --label, {build}",
        "another patch": f"{IMAGE} was built from another patch: rebuild it, {build}",
        "no docker": "Docker is not available",
    }
    state = image_state(run, patch)
    return Check("image", state == "current", messages[state])


def check_file(name: str, path: Path, fix: str) -> Check:
    return Check(name, True, f"{path} present") if path.exists() else Check(name, False, f"{path} missing: {fix}")


def check_heroes(path: Path) -> Check:
    if path.exists():
        return Check("heroes", True, f"{path} present")
    message = (
        f"{path} missing: the viewer and `winprob find` fetch it; "
        "run `winprob find --top` to have it before you are offline"
    )
    return Check("heroes", True, message, note=True)


def check_quota(now: float, log: Path = SPECTATE_LOG) -> Check:
    left = spectates_left(now, log)
    return Check(
        "spectate", left > 0, f"{left} of 6 spectates left this hour" + ("" if left else ": wait, or watch a recording")
    )


def check_disk(free_bytes: Callable[[], int]) -> Check:
    free_gb = free_bytes() / 1e9
    ok = free_gb >= MIN_FREE_GB
    return Check(
        "disk", ok, f"{free_gb:.1f} GB free" + ("" if ok else f": free some space, keep at least {MIN_FREE_GB} GB")
    )


def checks(
    run: Run = run_command,
    now: float | None = None,
    free_bytes: Callable[[], int] = lambda: shutil.disk_usage(".").free,
    model: Path = DEFAULT_MODEL,
    heroes: Path = HEROES_CACHE,
    patch: Path = PATCH,
    spectate_log: Path = SPECTATE_LOG,
) -> list[Check]:
    return [
        check_container(run),
        check_image(run, patch),
        check_file("model", model, "run `uv run python -m deadlock_winprob.train_model`"),
        check_heroes(heroes),
        check_quota(time.time() if now is None else now, spectate_log),
        check_disk(free_bytes),
    ]
