"""Plays messages to one of our pages in a real browser, on a clock the test moves (see browser.mjs)."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

TESTS = Path(__file__).parent
FRONTEND = TESTS.parent / "frontend"
NODE = shutil.which("node")
LOOK = (TESTS / "page_look.js").read_text()


def find_chrome() -> str | None:
    playwright = Path.home() / "Library/Caches/ms-playwright"
    places = [os.environ.get("CHROME"), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
    places += [r"C:\Program Files\Google\Chrome\Application\chrome.exe"]
    places += [shutil.which(name) for name in ("google-chrome", "chromium", "chromium-browser")]
    places += [str(p) for p in sorted(playwright.glob("chromium_headless_shell-*/*/chrome-headless-shell"))]
    return next((p for p in places if p and Path(p).exists()), None)


CHROME = find_chrome()
needs_browser = pytest.mark.skipif(
    NODE is None or CHROME is None, reason="needs node and Chrome (set CHROME to its path)"
)


def play(scenes: list[dict]) -> list[list[dict]]:
    """For each scene, what is on screen at each of its moments."""
    command = [NODE, TESTS / "browser.mjs", CHROME, FRONTEND]
    run = subprocess.run(command, input=json.dumps(scenes), capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)
