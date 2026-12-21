"""Valve's objective icons for the swing cards, copied by the deadlock-api project.

They belong to Valve, so the repo ships none: `winprob fetch-icons` saves them in frontend/assets/,
which git ignores, under the file names config/stream.toml uses."""

from collections.abc import Callable
from pathlib import Path

ICONS_URL = "https://assets-bucket.deadlock-api.com/assets-api-res/icons/"
ICONS = {
    "walker.svg": "minimap/objective_icon_t2.svg",
    "guardian.svg": "minimap/objective_icon_t1.svg",
    "mid_boss.png": "minimap/boss_marker_neutral_psd.png",
    "rejuvenator.svg": "hud/icons/rejuvenator.svg",
    "rift.svg": "minimap/minimap_icon_koth.svg",
}


def fetch_icons(get: Callable[[str], bytes], folder: Path) -> list[str]:
    """Save the icons that are not in the folder yet; returns the new file names. A file already
    there is kept, so an icon replaced by hand stays."""
    missing = [name for name in ICONS if not (folder / name).exists()]
    files = {name: get(ICONS_URL + ICONS[name]) for name in missing}  # all or none
    folder.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (folder / name).write_bytes(content)
    return missing
