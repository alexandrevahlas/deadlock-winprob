"""The Docker container of the live-events server, which reads Valve's broadcast for this program."""

import subprocess
from collections.abc import Callable

from deadlock_winprob.live_events import NO_DOCKER
from deadlock_winprob.preflight import WatchError

CONTAINER = "live-events-patched"
IMAGE = "live-events-patched:local"

Run = Callable[[list[str]], subprocess.CompletedProcess]


def run_command(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=60)


def container_state(run: Run = run_command) -> str:
    """One of "running", "stopped", "missing", or "no docker"."""
    try:
        result = run(["docker", "inspect", "-f", "{{.State.Running}}", CONTAINER])
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return "no docker"
    if result.returncode != 0:
        if "Cannot connect" in result.stderr or "daemon" in result.stderr:
            return "no docker"
        return "missing"
    return "running" if result.stdout.strip() == "true" else "stopped"


def ensure_container(run: Run = run_command) -> None:
    state = container_state(run)
    if state == "running":
        return
    if state == "no docker":
        raise WatchError(f"{NO_DOCKER}: start Docker Desktop, then try again.")
    args = (
        ["docker", "start", CONTAINER]
        if state == "stopped"
        else ["docker", "run", "-d", "--pull=never", "--name", CONTAINER, "-p", "127.0.0.1:3000:3000", IMAGE]
    )
    result = run(args)
    if "No such image" in result.stderr:
        raise WatchError("the live feed is not installed: press Install on the page of `winprob start`.")
    if result.returncode != 0:
        raise WatchError(f"could not start the live-events container ({' '.join(args)}): {result.stderr.strip()}")
