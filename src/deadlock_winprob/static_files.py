"""The files of frontend/, served over plain HTTP by the program's own web servers, and who may talk to them."""

import hashlib
import json
from http import HTTPStatus
from pathlib import Path

from websockets.asyncio.server import ServerConnection
from websockets.datastructures import Headers
from websockets.http11 import Request, Response

from deadlock_winprob.files import ROOT
from deadlock_winprob.teams import IMAGE_TYPES

FRONTEND = ROOT / "frontend"
PAGE_FILES = (
    "overlay.html", "overlay.js", "panel.html", "panel.js", "style.css", "start.css", "start.js", "dial.css", "dial.js",
)  # fmt: skip
PAGES = {f"/{name}": name for name in PAGE_FILES}
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
}
ASSETS = FRONTEND / "assets"
FONTS = FRONTEND / "fonts"
FONT_TYPES = {".ttf": "font/ttf"}
# A team logo is a file someone sent: if it is an SVG opened as a page, none of its scripts run.
ASSET_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
    "X-Content-Type-Options": "nosniff",
}


def pages_version(folder: Path) -> str:
    files = [path for path in sorted(folder.rglob("*")) if path.suffix in CONTENT_TYPES]
    return hashlib.sha256(b"".join(path.read_bytes() for path in files)).hexdigest()[:12]


# The first message of every connection. A page left open while the program was updated and started again
# finds another version than its own, and loads its new files.
PAGES_MESSAGE = json.dumps({"type": "pages", "version": pages_version(FRONTEND)})


def allowed_origins(port: int) -> list[str | None]:
    """Who may open a WebSocket: our own pages (an OBS browser source is one, with the same address)
    and programs, which send no Origin. Any other website open in the browser could otherwise send
    panel commands and save files."""
    return [f"http://localhost:{port}", f"http://127.0.0.1:{port}", None]


def static_page(connection: ServerConnection, request: Request) -> Response | None:
    """Serve the frontend pages over plain HTTP; WebSocket paths go on to the handler."""
    if request.path in ("/panel", "/overlay"):
        return None
    url_path = request.path.split("?")[0]
    if url_path.startswith("/assets/"):
        return asset(connection, ASSETS, url_path.removeprefix("/assets/"), IMAGE_TYPES)
    if url_path.startswith("/fonts/"):
        return asset(connection, FONTS, url_path.removeprefix("/fonts/"), FONT_TYPES)
    name = PAGES.get(url_path)
    if name is None:
        return connection.respond(HTTPStatus.NOT_FOUND, "not found\n")
    path = FRONTEND / name
    headers = Headers({"Content-Type": CONTENT_TYPES[path.suffix], "Cache-Control": "no-store"})
    return Response(HTTPStatus.OK, "OK", headers, path.read_bytes())


def asset(connection: ServerConnection, folder: Path, name: str, types: dict[str, str]) -> Response:
    """A file from one frontend folder, by plain file name only."""
    path = folder / name
    if "/" in name or "\\" in name or name.startswith(".") or path.suffix not in types or not path.is_file():
        return connection.respond(HTTPStatus.NOT_FOUND, "not found\n")
    return Response(
        HTTPStatus.OK, "OK", Headers({"Content-Type": types[path.suffix], **ASSET_HEADERS}), path.read_bytes()
    )
