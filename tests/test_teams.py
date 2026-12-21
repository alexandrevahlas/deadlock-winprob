"""The team list on the caster panel, what the server refuses, and the card icons."""

import asyncio
import base64
import json
import shutil
import socket
import subprocess
from http.client import IncompleteRead
from pathlib import Path

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.exceptions import InvalidStatus

from deadlock_winprob import cli, stream_server
from deadlock_winprob.cards import HEADERS, icon_name
from deadlock_winprob.delivery import StreamSettings, load_stream_settings
from deadlock_winprob.icons import ICONS, fetch_icons
from deadlock_winprob.stream_server import StreamServer, allowed_origins, asset
from deadlock_winprob.teams import IMAGE_TYPES, MAX_LOGO_BYTES, STARTING_TEAMS, load_teams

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


def test_registering_a_team_on_stream_without_a_file_keeps_the_logo_it_shows(tmp_path):
    s = server(tmp_path, team_names=["Home", "Away"], team_logos=["home.png", "away.png"])
    add(s, "Home", logo=None)

    assert s.teams == {"Home": "home.png"} and s.settings.team_logos == ["home.png", "away.png"]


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
        {"name": None},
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


def test_a_team_list_that_cannot_be_saved_changes_nothing_and_says_why(tmp_path, monkeypatch):
    s, sent = server(tmp_path), []
    add(s, "Évol")
    monkeypatch.setattr(stream_server, "broadcast", lambda to, text: sent.append(json.loads(text)))
    monkeypatch.setattr(stream_server, "save_teams", lambda teams, path: (_ for _ in ()).throw(OSError("disk full")))
    add(s, "Another")
    s.command({"cmd": "remove_team", "value": "Évol"})

    assert list(s.teams) == ["Évol"]
    assert [(m["error"], list(m["teams"])) for m in sent] == [("disk full", ["Évol"])] * 2


def test_a_write_cut_midway_leaves_the_old_team_list_whole(tmp_path, monkeypatch):
    s, write = server(tmp_path), Path.write_text
    add(s, "Évol")

    def cut(path: Path, text: str) -> None:
        write(path, text[:5])
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", cut)
    add(s, "Another", logo=None)

    assert list(load_teams(tmp_path / "teams.json")) == ["Évol"]


@pytest.mark.parametrize("damaged", ["", '{"a": ', "[]"])
def test_a_damaged_team_list_is_set_aside_and_the_server_still_starts(tmp_path, damaged):
    (tmp_path / "teams.json").write_text(damaged)
    s = server(tmp_path)
    add(s, "Évol")

    assert list(server(tmp_path).teams) == ["Évol"]
    assert (tmp_path / "teams.damaged.json").read_text() == damaged


def test_the_starting_teams_are_there_until_the_list_is_changed(tmp_path):
    def start() -> StreamServer:
        return StreamServer(StreamSettings(), teams_file=tmp_path / "teams.json", starting_teams=STARTING_TEAMS)

    s = start()
    assert set(s.teams) == {"Buff Enjoyers", "Cloud9", "Leviathan"}

    s.command({"cmd": "remove_team", "value": "Cloud9"})
    assert set(start().teams) == {"Buff Enjoyers", "Leviathan"}

    (tmp_path / "teams.json").write_text("damaged")
    assert set(start().teams) == {"Buff Enjoyers", "Cloud9", "Leviathan"}


def test_a_senders_file_name_never_becomes_a_path(tmp_path):
    s = server(tmp_path)
    add(s, "../../evil", file="../../evil.svg")

    assert [p.parent for p in tmp_path.rglob("*.svg")] == [tmp_path / "assets"]


def test_only_our_own_pages_and_programs_can_open_a_socket(tmp_path):
    port = 8765
    ours = [f"http://localhost:{port}", f"http://127.0.0.1:{port}", None]
    obs = f"http://localhost:{port}"  # a browser source sends the address of the page it shows
    foreign = ["https://example.com", "http://localhost:9999", "http://localhost.example.com:8765", "null", "file://"]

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

    assert asyncio.run(statuses()) == ([101] * 3, 101, [403] * 10)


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


def test_the_running_server_keeps_the_list_tells_every_panel_and_refuses_other_websites(tmp_path, monkeypatch):
    monkeypatch.setattr(stream_server, "TEAMS_FILE", tmp_path / "teams.json")
    (tmp_path / "starting.json").write_text('{"Cloud9": "cloud9.webp"}')
    monkeypatch.setattr(stream_server, "STARTING_TEAMS", tmp_path / "starting.json")
    monkeypatch.setattr(stream_server, "ASSETS", tmp_path / "assets")
    with socket.socket() as free:
        free.bind(("localhost", 0))
        port = free.getsockname()[1]
    url, logo = f"ws://localhost:{port}/panel", base64.b64encode(b"x" * MAX_LOGO_BYTES).decode()

    async def next_teams(panel) -> dict:
        while (message := json.loads(await asyncio.wait_for(panel.recv(), 5)))["type"] != "teams":
            pass
        return message

    async def session() -> tuple[list[dict], int]:
        running = asyncio.create_task(stream_server.serve_match([], None, None, StreamSettings(), port))
        await asyncio.sleep(0.3)
        async with connect(url) as one, connect(url) as two:
            assert (await next_teams(one))["teams"] == (await next_teams(two))["teams"] == {"Cloud9": "cloud9.webp"}
            await one.send(json.dumps({"cmd": "add_team", "value": {"name": "Évol", "file": "a.png", "data": logo}}))
            seen = [await next_teams(one), await next_teams(two)]
            async with connect(url) as late:
                seen.append(await next_teams(late))
        try:
            async with connect(url, origin="https://example.com"):
                refused = 101
        except InvalidStatus as error:
            refused = error.response.status_code
        running.cancel()
        return seen, refused

    monkeypatch.setattr(stream_server, "feed", lambda *args: None)
    seen, refused = asyncio.run(session())

    assert [list(m["teams"]) for m in seen] == [["Cloud9", "Évol"]] * 3
    assert list(load_teams(tmp_path / "teams.json")) == ["Cloud9", "Évol"]
    assert refused == 403


def teams_message(*names: str, error: str = "") -> dict:
    return {"type": "teams", "teams": {name: "" for name in names}, "error": error}


def panel(steps: list[dict]) -> dict:
    """What the panel page shows and sends with Évol and Zed registered, then after each step."""
    if (node := shutil.which("node")) is None:
        pytest.skip("node is not installed")
    messages = [StreamSettings(team_names=["Évol", "Typed"]).public(), teams_message("Évol", "Zed")]
    run = subprocess.run(
        [node, ROOT / "tests" / "panel_page.js", ROOT / "frontend" / "panel.html"],
        input=json.dumps({"messages": messages, "pick": [1, "Zed"], "add": "New Team", "steps": steps}),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(run.stdout)


def test_the_panel_page_lists_the_teams_and_sends_a_pick():
    shown = panel(steps=[])

    assert shown["options"] == [["", "Évol", "Zed"]] * 2 and shown["selected"] == ["Évol", ""]
    assert shown["listed"] == ["Évol", "Zed"]
    assert shown["sent"] == [
        {"cmd": "pick_team", "value": {"side": 1, "name": "Zed"}},
        {"cmd": "add_team", "value": {"name": "New Team"}},
    ]


def test_the_panel_says_why_a_team_was_not_added_or_removed_and_clears_once_it_was():
    failed = [{"message": teams_message("Évol", "Zed", error=error)} for error in ("disk full", "read only")]
    steps = [failed[0], {"remove": "Zed"}, failed[1], {"remove": "Zed"}, {"message": teams_message("Évol")}]

    # "New Team" was sent before the steps: its error shows, and the typed name stays for a retry.
    assert panel(steps)["forms"] == [[text, "New Team"] for text in ("disk full", "disk full", "read only", "read only", "")]
    assert panel([{"message": teams_message("Évol", "Zed", "New Team")}])["forms"] == [["", ""]]


def test_another_panels_change_leaves_this_panels_form_and_error():
    done, too_big = {"message": teams_message("Évol", "Zed", "New Team")}, "a logo must be a file of up to 2 MB"
    steps = [done, {"add": "Zed", "logo_bytes": MAX_LOGO_BYTES + 1}, {"message": teams_message("Évol", "Zed")}, {"message": teams_message(error="disk full")}]

    assert panel(steps)["forms"] == [["", ""]] + [[too_big, "Zed"]] * 3


# Icons


def test_fetching_icons_saves_the_missing_ones_and_keeps_those_already_there(tmp_path):
    (tmp_path / "walker.svg").write_bytes(b"mine")
    asked = []

    def get(url: str) -> bytes:
        asked.append(url)
        return b"valve"

    assert set(fetch_icons(get, tmp_path)) == set(ICONS) - {"walker.svg"}
    assert (tmp_path / "walker.svg").read_bytes() == b"mine" and (tmp_path / "rift.svg").read_bytes() == b"valve"
    assert len(asked) == len(ICONS) - 1 and all(url.startswith("https://") for url in asked)
    assert fetch_icons(get, tmp_path) == []


@pytest.mark.parametrize("failure", [TimeoutError("timed out"), ConnectionResetError("reset"), IncompleteRead(b"half")])
def test_a_failed_icon_fetch_is_one_error_line(monkeypatch, capsys, tmp_path, failure):
    def fail(url: str) -> bytes:
        raise failure

    monkeypatch.setattr(cli, "fetch", fail)
    monkeypatch.setattr(cli, "ASSETS", tmp_path)

    assert cli.cmd_fetch_icons(cli.parse_args(["fetch-icons"])) == 1
    assert capsys.readouterr().err == f"error: could not fetch the icons: {failure}\n"
    assert list(tmp_path.iterdir()) == []


def test_every_fetched_icon_is_named_in_the_stream_settings():
    assert set(ICONS) <= set(load_stream_settings().icons.values())


def test_the_shipped_icons_are_set_for_headers_that_cards_use():
    icons = load_stream_settings().icons
    objectives = ("Walker", "Base Guardians", "Shrine", "Patron", "Mid Boss", "Rejuv push", "Rift")

    assert set(icons) <= {icon_name(cause, team) for cause in HEADERS if cause != "Mid Boss stolen" for team in (0, 1)} | {HEADERS["Mid Boss stolen"]}
    assert {icon_name(cause, team) for cause in objectives for team in (0, 1)} <= set(icons)


def test_every_card_header_is_in_the_icon_settings():
    causes = [cause for cause in HEADERS if cause != "Mid Boss stolen"]
    headers = {icon_name(cause, team) for cause in causes for team in (0, 1)} | {HEADERS["Mid Boss stolen"]}

    assert headers == set(load_stream_settings().icons)


def test_the_icons_and_starting_logos_ship_with_the_repo_and_logos_added_on_the_panel_do_not():
    named = {*load_stream_settings().icons.values(), *load_teams(STARTING_TEAMS).values()} - {"shrine.png"}  # no icon yet
    listed = subprocess.run(["git", "ls-files", "frontend/assets"], cwd=ROOT, capture_output=True, text=True, check=True)

    assert {Path(file).name for file in listed.stdout.splitlines()} == named | {"README.md"}
    assert subprocess.run(["git", "check-ignore", "-q", "frontend/assets/team-0123456789ab.png"], cwd=ROOT).returncode == 0
