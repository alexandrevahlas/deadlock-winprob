"""What the public lists say about a match, and its broadcast: one that is already open if possible,
else a spectate within the hourly limit."""

import json
import re
import time
from collections.abc import Callable
from pathlib import Path

from deadlock_winprob.find_match import ACTIVE_URL, Fetch, fetch
from deadlock_winprob.live_events import spectate
from deadlock_winprob.watch import WatchError, spectate_logged, spectates_left

BROADCASTS_URL = "https://api.deadlock-api.com/v1/matches/live/urls"
BROADCAST_MAX_AGE_S = 3600
LOW_SPECTATES = 2  # from here on a spectate is asked for, to keep some for a Night Shift broadcast


class ConfirmSpectate(WatchError):
    """Opening the match takes one of the last spectates of the hour."""


def public_modes(get: Fetch = fetch) -> dict[int, str | None]:
    """Match id -> mode ("Ranked", "Unranked") of the top 200 public live matches."""
    return {m["match_id"]: m.get("match_mode_parsed") for m in json.loads(get(ACTIVE_URL))}


def open_broadcasts(get: Fetch = fetch, now: float | None = None) -> dict[int, str]:
    """Match id -> broadcast URL of matches somebody already spectates. Reading them is free. Anyone
    can submit to this list, so only Valve's own addresses, for the right match, are kept."""
    now = time.time() if now is None else now
    out = {}
    for entry in json.loads(get(BROADCASTS_URL)):
        match_id, url = int(entry["match_id"]), str(entry["broadcast_url"])
        valve = re.fullmatch(rf"https?://[a-z0-9-]+\.steamcontent\.com/tv/{match_id}_\d+", url)
        if valve and now - entry["updated_at"] < BROADCAST_MAX_AGE_S:
            out[match_id] = url
    return out


def broadcast_for(
    match_id: int,
    broadcasts: dict[int, str],
    log: Path,
    now: float,
    confirmed: bool = False,
    get_url: Callable[[int], str] = spectate,
) -> str:
    """The broadcast URL of a match: an open one if there is one, else a spectate, which counts
    towards the hourly limit and is written to the log shared with `winprob watch`."""
    if match_id in broadcasts:
        return broadcasts[match_id]
    left = spectates_left(now, log)
    if left == 0:
        raise WatchError("No spectates left this hour, and nobody else has this match open.")
    if left <= LOW_SPECTATES and not confirmed:
        raise ConfirmSpectate(f"This takes 1 of the {left} spectates left this hour, shared with `winprob watch`.")
    return spectate_logged(match_id, now, log, get_url)
