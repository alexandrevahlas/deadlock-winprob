"""The matches spectated this hour. Asking for a new match counts against a limit of the deadlock-api, which
does not say how many are left, so this program counts them itself."""

import json
import urllib.error
from collections.abc import Callable
from http.client import HTTPException
from pathlib import Path

from deadlock_winprob.files import append_line, reason
from deadlock_winprob.live_events import spectate
from deadlock_winprob.preflight import WatchError
from deadlock_winprob.recorder import RECORDINGS

SPECTATE_LOG = RECORDINGS / "spectates.jsonl"
SPECTATES_PER_HOUR = 6


def spectates_last_hour(now: float, log: Path = SPECTATE_LOG) -> list[float]:
    if not log.exists():
        return []
    times = []
    for line in log.read_text(encoding="utf-8").splitlines():
        try:
            times.append(json.loads(line)["time"])
        except ValueError:
            continue  # cut off by a crash
    return [t for t in times if now - t < 3600]


def spectates_left(now: float, log: Path = SPECTATE_LOG) -> int:
    """Spectates left this hour by our own log; the API sends no quota headers."""
    return max(0, SPECTATES_PER_HOUR - len(spectates_last_hour(now, log)))


def spectate_logged(
    match_id: int,
    now: float,
    log: Path = SPECTATE_LOG,
    get_url: Callable[[int], str] = spectate,
    warn: Callable[[str], None] = lambda text: None,
) -> str:
    """Spectate a match, logging it, with clear errors for the limit, a match that is over, and a
    private match."""
    try:
        url = get_url(match_id)
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", "replace")[:200] if error.fp else ""
        if error.code == 429:
            recent = spectates_last_hour(now, log)
            wait = f", next one in about {int((min(recent) + 3600 - now) // 60) + 1} min" if recent else ""
            raise WatchError(f"spectate limit reached (6 an hour per IP){wait}.") from error
        raise WatchError(
            f"match {match_id} cannot be spectated (HTTP {error.code}): it may be over or private. {body}".strip()
        ) from error
    except urllib.error.URLError as error:
        raise WatchError(f"cannot reach the deadlock-api spectate endpoint: {error.reason}") from error
    except (OSError, HTTPException, ValueError, KeyError, TypeError) as error:
        log_spectate(match_id, now, log)  # the request got through, so it may have counted
        raise WatchError(f"no usable answer from the deadlock-api spectate endpoint: {error!r}") from error
    log_spectate(match_id, now, log, warn)
    return url


def log_spectate(match_id: int, now: float, log: Path, warn: Callable[[str], None] = lambda text: None) -> None:
    """Count a spectate. It is already used, so a log that cannot be written must not stop the match:
    the terminal says it, and so does warn, for a page."""
    try:
        append_line(log, json.dumps({"match_id": match_id, "time": now}))
    except OSError as error:
        problem = f"This match is not counted among the {SPECTATES_PER_HOUR} of the hour: {reason(error)}."
        print(f"warning: {problem} File: {log}")
        warn(problem)
