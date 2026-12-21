"""The team list on the caster panel, what the server refuses, and the card icons."""

import asyncio
import base64
import subprocess
from pathlib import Path

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.exceptions import InvalidStatus

from deadlock_winprob.cards import HEADERS, icon_name
from deadlock_winprob.delivery import StreamSettings, load_stream_settings
from deadlock_winprob.icons import ICONS, fetch_icons
from deadlock_winprob.stream_server import StreamServer, allowed_origins, asset
from deadlock_winprob.teams import IMAGE_TYPES, MAX_LOGO_BYTES

ROOT = Path(__file__).parent.parent


def server(folder: Path, **settings) -> StreamServer:
    return StreamServer(StreamSettings(**settings), teams_file=folder / "teams.json", assets=folder / "assets")


def add(to: StreamServer, name: str, logo: bytes | None = b"logo", file: str = "My Logo.PNG") -> None:
    value = {"name": name} if logo is None else {"name": name, "file": file, "data": base64.b64encode(logo).decode()}
    to.command({"cmd": "add_team", "value": value})


def pick(to: StreamServer, side: int, name: str) -> None:
    to.command({"cmd": "pick_team", "value": {"side": side, "name": name}})


def test_a_registered_team_and_its_logo_are_there_after_a_restart(tmp_path):
    add(server(tmp_path), " Évol ")
    again = server(tmp_path)

    assert list(again.teams) == ["Évol"]
    assert (tmp_path / "assets" / again.teams["Évol"]).read_bytes() == b"logo"
    assert again.teams["Évol"].endswith(".png")


def test_picking_a_team_sets_its_name_and_logo_on_that_side_only(tmp_path):
    s = server(tmp_path)
    add(s, "Évol")
    pick(s, 1, "Évol")
    pick(s, 0, "never registered")

    assert s.settings.team_names == ["Amber", "Évol"]
    assert s.settings.team_logos == ["", s.teams["Évol"]]


def test_a_typed_name_gets_its_registered_logo_and_an_unknown_one_drops_the_old_logo(tmp_path):
    s = server(tmp_path, team_names=["Home", "Away"], team_logos=["home.png", "away.png"])
    add(s, "Évol")
    s.command({"cmd": "names", "value": ["Home", "Évol"]})
    assert s.settings.team_logos == ["home.png", s.teams["Évol"]]

    s.command({"cmd": "names", "value": ["Home", "Someone Else"]})
    assert s.settings.team_logos == ["home.png", ""]


def test_a_new_logo_for_a_team_on_stream_shows_at_once_and_no_file_keeps_the_old_one(tmp_path):
    s = server(tmp_path)
    add(s, "Évol", b"old")
    pick(s, 0, "Évol")
    add(s, "Évol", b"new")
    new = s.teams["Évol"]
    add(s, "Évol", logo=None)

    assert (tmp_path / "assets" / new).read_bytes() == b"new"
    assert s.teams == {"Évol": new} and s.settings.team_logos == [new, ""]


def test_a_removed_team_leaves_the_list_but_stays_on_stream(tmp_path):
    s = server(tmp_path)
    add(s, "Évol")
    pick(s, 0, "Évol")
    logo = s.settings.team_logos[0]
    s.command({"cmd": "remove_team", "value": "Évol"})

    assert server(tmp_path).teams == {}
    assert (s.settings.team_names[0], s.settings.team_logos[0]) == ("Évol", logo)


@pytest.mark.parametrize(
    "value",
    [
        {"name": "  "},
        {"name": "A", "file": "logo.html", "data": "bG9nbw=="},
        {"name": "A", "file": "logo.png", "data": "not base64!"},
        {"name": "A", "file": "logo.png"},
        {"name": "A", "file": "logo.png", "data": base64.b64encode(b"x" * (MAX_LOGO_BYTES + 1)).decode()},
    ],
)
def test_a_team_without_a_name_or_with_a_bad_logo_is_refused(tmp_path, value):
    s = server(tmp_path)
    s.command({"cmd": "add_team", "value": value})

    assert s.teams == {} and list(tmp_path.iterdir()) == []


def test_a_senders_file_name_never_becomes_a_path(tmp_path):
    s = server(tmp_path)
    add(s, "../../evil", file="../../evil.svg")

    assert [p.parent for p in tmp_path.rglob("*.svg")] == [tmp_path / "assets"]


def test_only_our_own_pages_and_programs_can_open_a_socket(tmp_path):
    port = 8765
    ours = [f"http://localhost:{port}", f"http://127.0.0.1:{port}", "file://", None]
    obs = f"http://localhost:{port}"  # a browser source sends the address of the page it shows
    foreign = ["https://example.com", "http://localhost:9999", "http://localhost.example.com:8765", "null"]

    async def status(url: str, origin: str | None) -> int:
        try:
            async with connect(url, origin=origin):
                return 101
        except InvalidStatus as error:
            return error.response.status_code

    async def statuses() -> tuple[list[int], int, list[int]]:
        async with serve(server(tmp_path).handler, "localhost", 0, origins=allowed_origins(port)) as running:
            base = f"ws://localhost:{running.sockets[0].getsockname()[1]}"
            return (
                [await status(base + "/panel", origin) for origin in ours],
                await status(base + "/overlay", obs),
                [await status(base + path, origin) for origin in foreign for path in ("/panel", "/overlay")],
            )

    assert asyncio.run(statuses()) == ([101] * 4, 101, [403] * 8)


def test_an_svg_logo_opened_as_a_page_runs_no_script(tmp_path):
    class Connection:
        def respond(self, status, text):
            return status

    s = server(tmp_path)
    add(s, "Évol", b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>", file="logo.svg")
    headers = asset(Connection(), tmp_path / "assets", s.teams["Évol"], IMAGE_TYPES).headers

    assert headers["Content-Type"] == "image/svg+xml"
    assert headers["Content-Security-Policy"] == "default-src 'none'; style-src 'unsafe-inline'"
    assert headers["X-Content-Type-Options"] == "nosniff"


# Icons


def test_fetching_icons_saves_the_missing_ones_and_keeps_those_already_there(tmp_path):
    (tmp_path / "walker.svg").write_bytes(b"mine")
    asked = []

    def get(url: str) -> bytes:
        asked.append(url)
        return b"valve"

    assert set(fetch_icons(get, tmp_path)) == set(ICONS) - {"walker.svg"}
    assert (tmp_path / "walker.svg").read_bytes() == b"mine" and (tmp_path / "rift.svg").read_bytes() == b"valve"
    assert len(asked) == len(ICONS) - 1 and all(url.startswith("https://assets-bucket.deadlock-api.com/") for url in asked)
    assert fetch_icons(get, tmp_path) == []


def test_every_fetched_icon_is_named_in_the_stream_settings():
    assert set(ICONS) <= set(load_stream_settings().icons.values())


def test_the_shipped_icons_are_set_for_headers_that_cards_use_and_their_files_stay_out_of_git():
    icons = load_stream_settings().icons
    objectives = ("Walker", "Base Guardians", "Shrine", "Patron", "Mid Boss", "Rejuv push", "Rift")

    assert set(icons) <= {icon_name(cause) for cause in HEADERS if cause != "Mid Boss stolen"} | {HEADERS["Mid Boss stolen"]}
    assert {icon_name(cause) for cause in objectives} <= set(icons)
    for file in {*icons.values(), "team-0123456789ab.png"}:
        assert subprocess.run(["git", "check-ignore", "-q", f"frontend/assets/{file}"], cwd=ROOT).returncode == 0, file
