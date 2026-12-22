"""The team list: each team's name and logo file, registered once on the caster panel and then picked
for a side. Kept as {name: logo file} in data/teams.json, with the logos in frontend/assets/. Until the
list is changed on the panel it is the one in config/teams.json."""

import base64
import binascii
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEAMS_FILE = ROOT / "data" / "teams.json"
STARTING_TEAMS = ROOT / "config" / "teams.json"
IMAGE_TYPES = {".png": "image/png", ".svg": "image/svg+xml", ".webp": "image/webp", ".jpg": "image/jpeg"}
MAX_LOGO_BYTES = 2_000_000
MAX_NAME = 24


def clean_name(name: object) -> str:
    text = str(name or "").encode("utf-8", "ignore").decode()  # half a character cannot be shown or saved
    return text.strip()[:MAX_NAME].strip()


def load_teams(path: Path, starting: Path | None = None) -> dict[str, str]:
    """The registered teams, or the starting ones if no list was saved yet. A damaged file is set
    aside: it must not stop the stream from starting."""
    first = json.loads(starting.read_text()) if starting else {}
    if not path.is_file():
        return first
    try:
        return {str(name): str(logo) for name, logo in json.loads(path.read_text()).items()}
    except (ValueError, AttributeError):
        aside = path.with_suffix(".damaged.json")
        path.replace(aside)
        print(f"warning: the team list could not be read; it is now {aside} and the list starts over")
        return first


def save_teams(teams: dict[str, str], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_suffix(".new.json")  # then renamed, so a failed write leaves the old list whole
    new.write_text(json.dumps(teams, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    new.replace(path)


def save_logo(file_name: str, data: str, folder: Path) -> str:
    """Write a logo sent as base64 and return its file name, made from its content: a team name or
    the sender's file name never becomes a path."""
    suffix = Path(file_name).suffix.lower().replace(".jpeg", ".jpg")
    if suffix not in IMAGE_TYPES:
        raise ValueError(f"a logo must be one of {', '.join(IMAGE_TYPES)}")
    try:
        content = base64.b64decode(data, validate=True)
    except binascii.Error as error:
        raise ValueError("the logo could not be read") from error
    if not 0 < len(content) <= MAX_LOGO_BYTES:
        raise ValueError(f"a logo must be a file of up to {MAX_LOGO_BYTES // 1_000_000} MB")
    name = f"team-{hashlib.sha256(content).hexdigest()[:12]}{suffix}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(content)
    return name
