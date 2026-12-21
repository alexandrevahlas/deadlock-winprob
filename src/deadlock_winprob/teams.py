"""The team list: each team's name and logo file, registered once on the caster panel and then picked
for a side. Kept as {name: logo file} in data/teams.json, with the logos in frontend/assets/."""

import base64
import binascii
import hashlib
import json
from pathlib import Path

TEAMS_FILE = Path(__file__).resolve().parents[2] / "data" / "teams.json"
IMAGE_TYPES = {".png": "image/png", ".svg": "image/svg+xml", ".webp": "image/webp", ".jpg": "image/jpeg"}
MAX_LOGO_BYTES = 2_000_000
MAX_NAME = 24


def clean_name(name: object) -> str:
    return str(name).strip()[:MAX_NAME]


def load_teams(path: Path) -> dict[str, str]:
    return json.loads(path.read_text()) if path.is_file() else {}


def save_teams(teams: dict[str, str], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(teams, indent=2, sort_keys=True, ensure_ascii=False) + "\n")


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
