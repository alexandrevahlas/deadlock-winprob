"""Find a live match: by player (Steam id, profile URL, vanity name or a name in streamers.toml) or
the top matches of the in-game watch tab (/v1/matches/active, the top 200 live matches)."""

import json
import re
import time
import tomllib
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ACTIVE_URL = "https://api.deadlock-api.com/v1/matches/active"
HEROES_URL = "https://api.deadlock-api.com/v1/assets/heroes"
VANITY_URL = "https://steamcommunity.com/id/{name}?xml=1"
STEAM_ID64_BASE = 76561197960265728
HEROES_CACHE = Path(__file__).resolve().parents[2] / "data" / "heroes.json"
STREAMERS = Path("streamers.toml")
NORMAL_GAME_MODE = 1  # Street Brawl and other modes are left out
OTHER_GAME = "Street Brawl or another game mode"

Fetch = Callable[[str], bytes]


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "deadlock-winprob"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def public_modes(get: Fetch = fetch) -> dict[int, str]:
    """Match id -> mode ("Ranked", "Unranked") of the top 200 public live matches, OTHER_GAME for the
    game modes the model does not know. A match in the list always has a mode: only a match that is
    not listed can be a Night Shift game."""
    modes = {}
    for m in json.loads(get(ACTIVE_URL)):
        if isinstance(m, dict) and "match_id" in m:
            normal = m.get("game_mode") in (None, NORMAL_GAME_MODE)
            modes[m["match_id"]] = (m.get("match_mode_parsed") or "Unknown mode") if normal else OTHER_GAME
    return modes


@dataclass(frozen=True)
class Streamer:
    name: str
    twitch: str
    steam: str  # anything account_id() reads


def load_streamers(path: Path = STREAMERS) -> dict[str, Streamer]:
    """Streamers by lowercase name. The file is personal and never committed."""
    if not path.exists():
        return {}
    with path.open("rb") as f:
        entries = tomllib.load(f).get("streamer", [])
    return {e["name"].lower(): Streamer(e["name"], e.get("twitch", ""), str(e["steam"])) for e in entries}


def account_id(player: str, get: Fetch = fetch) -> int:
    """The Deadlock account id (32-bit Steam id) of a player given as an account id, a SteamID64, a
    profile URL (/profiles/<id64> or /id/<vanity>) or a vanity name."""
    text = player.strip().rstrip("/")
    match = re.search(r"steamcommunity\.com/(profiles|id)/([^/?#]+)", text)
    if match:
        kind, value = match.groups()
        if kind == "profiles":
            return account_id(value, get)
        return resolve_vanity(value, get)
    if text.isdigit():
        number = int(text)
        return number - STEAM_ID64_BASE if number >= STEAM_ID64_BASE else number
    return resolve_vanity(text, get)


def resolve_vanity(name: str, get: Fetch = fetch) -> int:
    """A vanity name through the public profile XML, which needs no Steam API key."""
    body = get(VANITY_URL.format(name=urllib.parse.quote(name)))
    try:
        steam_id = ET.fromstring(body).findtext("steamID64")
    except ET.ParseError:
        steam_id = None
    if not steam_id or not steam_id.strip().isdigit():
        raise LookupError(f"no Steam profile with the vanity name {name!r}")
    return int(steam_id) - STEAM_ID64_BASE


def hero_names(get: Fetch = fetch, cache: Path = HEROES_CACHE) -> dict[int, str]:
    """Hero id -> name, from the deadlock-api assets, cached in data/heroes.json."""
    if not cache.exists():
        heroes = json.loads(get(HEROES_URL))
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({str(h["id"]): h["name"] for h in heroes}, indent=1, sort_keys=True))
    return {int(k): v for k, v in json.loads(cache.read_text()).items()}


def active_matches(get: Fetch = fetch, account_ids: list[int] | None = None) -> list[dict[str, Any]]:
    url = ACTIVE_URL
    if account_ids:
        url += "?" + urllib.parse.urlencode({"account_ids": ",".join(map(str, account_ids))})
    return [m for m in json.loads(get(url)) if m.get("game_mode") == NORMAL_GAME_MODE]


def with_player(matches: list[dict[str, Any]], player: int) -> list[dict[str, Any]]:
    return [m for m in matches if any(p.get("account_id") == player for p in m.get("players", []))]


def top(matches: list[dict[str, Any]], count: int = 10) -> list[dict[str, Any]]:
    return sorted(matches, key=lambda m: (-(m.get("match_score") or 0), m["match_id"]))[:count]


def describe(match: dict[str, Any], heroes: dict[int, str], now: float | None = None, player: int | None = None) -> str:
    """Match id, game time (from the start time: pre-game and pauses count), match score, mode, and
    both teams' heroes; the followed player's hero is marked with *."""
    now = time.time() if now is None else now
    minutes, seconds = divmod(max(0, int(now - match["start_time"])), 60)
    lines = [
        f"match {match['match_id']}  about {minutes}:{seconds:02d} in  score {match.get('match_score')}  "
        f"{match.get('match_mode_parsed', '')} {match.get('region_mode_parsed', '')}".rstrip()
    ]
    for team, label in ((0, "Team0 (Amber)   "), (1, "Team1 (Sapphire)")):
        names = [
            heroes.get(p["hero_id"], f"hero {p['hero_id']}") + ("*" if p.get("account_id") == player else "")
            for p in match.get("players", [])
            if p.get("team") == team
        ]
        lines.append(f"  {label} {', '.join(names)}")
    return "\n".join(lines)


def find_player(
    player: str, get: Fetch = fetch, streamers: dict[str, Streamer] | None = None
) -> tuple[int, list[dict[str, Any]]]:
    """The player's account id and the live matches they are in."""
    streamers = load_streamers() if streamers is None else streamers
    known = streamers.get(player.strip().lower())
    player_id = account_id(known.steam if known else player, get)
    return player_id, with_player(active_matches(get, [player_id]), player_id)
