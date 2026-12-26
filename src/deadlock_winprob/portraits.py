"""Hero portraits for the viewer. They belong to Valve and are copied by the deadlock-api project:
each is fetched once, when a match shows the hero, and kept in data/portraits/, outside git."""

import json
import threading
import time
from http.client import HTTPException
from pathlib import Path

from deadlock_winprob.files import ROOT, write_whole
from deadlock_winprob.find_match import HEROES_URL
from deadlock_winprob.web import Fetch, fetch

PORTRAITS = ROOT / "data" / "portraits"
PORTRAIT_HOST = "https://assets-bucket.deadlock-api.com/"
RETRY_S = 60


class Portraits:
    def __init__(self, folder: Path = PORTRAITS, get: Fetch = fetch) -> None:
        self.folder = folder
        self.get = get
        self.urls: dict[str, tuple[int, str]] | None = None  # hero name -> (hero id, image URL)
        self.lock = threading.Lock()  # so the hero list is fetched once
        self.failed_at = float("-inf")  # monotonic

    def heroes(self) -> dict[str, tuple[int, str]]:
        index = self.folder / "index.json"
        with self.lock:
            if self.urls is None:
                if not index.exists():
                    if time.monotonic() - self.failed_at < RETRY_S:
                        raise OSError("the hero list could not be fetched just now")  # twelve portraits, one timeout
                    self.failed_at = time.monotonic()
                    heroes = json.loads(self.get(HEROES_URL))
                    self.failed_at = float("-inf")
                    urls = {
                        h["name"]: [int(h["id"]), (h.get("images") or {}).get("icon_image_small_webp") or ""]
                        for h in heroes
                    }
                    self.folder.mkdir(parents=True, exist_ok=True)
                    write_whole(index, json.dumps(urls, indent=1).encode())
                self.urls = {
                    name: (int(hero_id), url)
                    for name, (hero_id, url) in json.loads(index.read_text(encoding="utf-8")).items()
                }
            return self.urls

    def image(self, name: str) -> bytes | None:
        """The WebP portrait of a hero, or None: the page then shows the hero's initial. The file is
        named from the hero id, never from the name asked for."""
        try:
            hero_id, url = self.heroes().get(name, (0, ""))
            if not url.startswith(PORTRAIT_HOST):
                return None
            path = self.folder / f"{hero_id}.webp"
            if path.exists():
                return path.read_bytes()
            body = self.get(url)
        except (OSError, HTTPException, ValueError, KeyError):
            return None
        if body[:4] != b"RIFF" or body[8:12] != b"WEBP":
            return None
        write_whole(path, body)
        return body
