"""Valve's icons for the swing cards, as copied by the deadlock-api project and the Deadlock wiki.

They belong to Valve and ship with the repo in frontend/assets/, under the file names
config/stream.toml uses. `winprob fetch-icons` downloads the ones that are missing."""

from collections.abc import Callable
from pathlib import Path

GAME_ICONS = "https://assets-bucket.deadlock-api.com/assets-api-res/icons"
ICONS = {
    "walker.svg": f"{GAME_ICONS}/minimap/objective_icon_t2.svg",
    "guardian.svg": f"{GAME_ICONS}/minimap/objective_icon_t1.svg",
    "mid_boss.png": f"{GAME_ICONS}/minimap/boss_marker_neutral_psd.png",
    "rejuvenator.svg": f"{GAME_ICONS}/hud/icons/rejuvenator.svg",
    "rift.svg": f"{GAME_ICONS}/minimap/minimap_icon_koth.svg",
    "team_fight.svg": f"{GAME_ICONS}/icons/properties/melee.svg",
    "souls.svg": f"{GAME_ICONS}/hud/icons/icon_souls.svg",
    "hidden_king.png": "https://cdn.deadlock.wiki/Hidden_King.png",
    "archmother.png": "https://cdn.deadlock.wiki/Archmother.png",
}


def fetch_icons(get: Callable[[str], bytes], folder: Path) -> list[str]:
    """Save the icons that are not in the folder yet; returns the new file names. A file already
    there is kept, so an icon replaced by hand stays."""
    missing = [name for name in ICONS if not (folder / name).exists()]
    files = {name: get(ICONS[name]) for name in missing}  # all or none
    folder.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (folder / name).write_bytes(content)
    return missing
