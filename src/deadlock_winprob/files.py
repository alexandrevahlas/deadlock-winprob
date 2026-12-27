"""Where the repository is on this computer, and how its files are written so that a full disk or a crash
never leaves half of one."""

import errno
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def reason(error: Exception) -> str:
    """Why a file could not be written, in words: "No space left on device". Windows gives its own words in the
    language of the computer: the page is in English."""
    if getattr(error, "winerror", None):
        english = os.strerror(error.errno)
        if not english.startswith("Unknown error"):
            return english
    return (error.strerror if isinstance(error, OSError) else None) or str(error)


def write_whole(path: Path, content: bytes) -> None:
    """Write a file in one step: whoever reads it, also meanwhile or after a crash, finds the old one or the
    new one. Two threads can write the same file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.{threading.get_ident()}.part")
    part.write_bytes(content)
    for _ in range(50 if sys.platform == "win32" else 0):  # Windows refuses while someone reads the old one
        try:
            os.replace(part, path)
            return
        except PermissionError:
            time.sleep(0.01)
    os.replace(part, path)


def append_line(path: Path, line: str) -> None:
    """Add a line to a file, whole or not at all: half of one, left by a full disk, would damage the next."""
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_bytes() if path.exists() else b""
    cut = bool(old) and not old.endswith(b"\n")  # a crash left half a line
    data = (("\n" if cut else "") + line + "\n").encode()
    with path.open("ab", buffering=0) as f:
        size = f.tell()
        if f.write(data) < len(data):
            f.truncate(size)
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
