"""A file that cannot be written costs that file, never the match or the panel."""

import asyncio
import contextlib
import gzip
import json
import os
import ssl
import subprocess
import threading
from pathlib import Path

import pytest
from live_fixtures import stream
from test_delivery import KILL, LOOSE, MODEL, NowLoop
from test_overlay_page import NODE
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from deadlock_winprob import files
from deadlock_winprob import watch as watch_module
from deadlock_winprob.delivery import StreamSettings, pipeline
from deadlock_winprob.live_events import read_recording
from deadlock_winprob.model import save
from deadlock_winprob.pregame import Ratings, aired_ratings, aired_ratings_file
from deadlock_winprob.recorder import keep_ratings, recorded
from deadlock_winprob.session_report import report
from deadlock_winprob.spectates import spectate_logged, spectates_left
from deadlock_winprob.stream_server import StreamServer, feed, static_page

resource = pytest.importorskip("resource")  # not on Windows

EVENTS = stream({130.0: KILL}, until=200.0)
ON_AIR = [m for m in pipeline(EVENTS, MODEL, LOOSE) if m.get("on_air", True)]
PANEL_PAGE = Path(__file__).parent / "panel_page.js"


@contextlib.contextmanager
def files_up_to(size: int):
    """A disk that fills up: writing past this size in any file fails, after the bytes that still fit."""
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (size, hard))
    try:
        yield
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))


@pytest.fixture
def no_folder(tmp_path):
    """A folder that cannot be made: a file is in its place."""
    (tmp_path / "file").write_text("")
    return tmp_path / "file" / "recordings"


def play(events, path) -> StreamServer:
    """Follow a match while recording it, as `watch` does. A delay keeps what goes to the overlay."""
    server, closed = StreamServer(StreamSettings(delay_s=600)), threading.Event()
    feed(server, NowLoop(), recorded(events, path, threading.Event(), closed), MODEL, LOOSE)
    assert closed.is_set()
    return server


def to_overlay(server) -> list[dict]:
    return [message for _, message in server.delay.waiting]


def warnings(server) -> list[str]:
    return [m["text"] for m in server.history if m["type"] == "warning"]


# The recording


def test_a_recording_is_a_complete_file_once_it_is_said_to_be_closed(tmp_path):
    path, lines = tmp_path / "1.jsonl.gz", []

    class Closed(threading.Event):
        """`watch` may exit right after this, so the file is read here and not later."""

        def set(self):
            super().set()
            with gzip.open(path) as f:
                lines.extend(f.read().splitlines())  # fails on a file that was not closed

    assert list(recorded(EVENTS, path, threading.Event(), Closed())) == EVENTS
    assert len(lines) == len(EVENTS)


def test_a_recording_that_never_starts_costs_no_second_of_the_match(no_folder, capsys):
    server = play(EVENTS, no_folder / "1.jsonl.gz")

    assert to_overlay(server) == ON_AIR
    [text] = warnings(server)
    assert "recording stopped" in text and "Not a directory" in text
    assert capsys.readouterr().out.count("recording stopped") == 1


def test_a_recording_cut_in_the_middle_costs_no_second_and_can_be_read_to_the_cut(tmp_path, capsys):
    path = tmp_path / "1.jsonl.gz"

    with files_up_to(8000):
        server = play(EVENTS, path)

    assert to_overlay(server) == ON_AIR
    assert len(warnings(server)) == capsys.readouterr().out.count("recording stopped") == 1
    kept = list(read_recording(path))
    assert 100 < len(kept) < len(EVENTS) and kept == EVENTS[: len(kept)]


def test_a_recording_that_stopped_is_not_tried_again_when_there_is_room(tmp_path):
    path, full = tmp_path / "1.jsonl.gz", files_up_to(8000)

    def filling_up():
        with full:
            yield from EVENTS[:800]
        yield from EVENTS[800:]

    server = play(filling_up(), path)

    assert len(warnings(server)) == 1
    kept = list(read_recording(path))
    assert 100 < len(kept) < 800 and kept == EVENTS[: len(kept)]  # no hole and nothing after it


def test_a_disk_that_fills_up_on_the_last_bytes_of_the_recording_leaves_the_end_of_the_match(tmp_path, capsys):
    whole, path = tmp_path / "1.jsonl.gz", tmp_path / "2.jsonl.gz"
    play(EVENTS, whole)

    with files_up_to(whole.stat().st_size - 4):
        server = play(EVENTS, path)

    assert to_overlay(server) == ON_AIR
    assert "recording stopped" in capsys.readouterr().out
    assert list(read_recording(path)) == EVENTS


# The panel, over its WebSocket


def on_a_panel(server, talk):
    """talk(panel, until) with a panel connected; until reads its messages up to one of that type."""

    async def go():
        async with serve(server.handler, "127.0.0.1", 0, process_request=static_page) as listening:
            async with connect(f"ws://127.0.0.1:{listening.sockets[0].getsockname()[1]}/panel") as panel:

                async def until(kind):
                    while (message := json.loads(await asyncio.wait_for(panel.recv(), 5)))["type"] != kind:
                        pass
                    return message

                await until("status")  # the last message of a new connection
                return await talk(panel, until)

    return asyncio.run(go())


def test_a_panel_opened_later_gets_the_warning_and_the_overlay_never_does(no_folder):
    server = play(EVENTS, no_folder / "1.jsonl.gz")
    seen = []

    async def go():
        async with serve(server.handler, "127.0.0.1", 0, process_request=static_page) as listening:
            async with connect(f"ws://127.0.0.1:{listening.sockets[0].getsockname()[1]}/panel") as late:
                while not seen or seen[-1]["type"] != "status":
                    seen.append(json.loads(await asyncio.wait_for(late.recv(), 5)))

    asyncio.run(go())

    assert [m["text"] for m in seen if m["type"] == "warning"] == warnings(server) != []
    assert "warning" not in [m["type"] for m in to_overlay(server)]


def test_a_note_that_cannot_be_saved_says_why_and_the_panel_stays_connected(no_folder):
    server = StreamServer(StreamSettings(), notes=no_folder / "1.notes.jsonl")
    server.heard(tick=700 * 64)
    server.publish({"type": "tick", "t_s": 700, "p_team0": 0.6, "odds": ""})

    async def talk(panel, until):
        await panel.send(json.dumps({"cmd": "note", "value": {"kind": "text", "text": "a steal"}}))
        note = await until("note")
        await panel.send(json.dumps({"cmd": "sync", "value": "12:00"}))
        sync, sync_note = await until("sync"), await until("note")
        await panel.send(json.dumps({"cmd": "delay", "value": 30}))
        return note, sync, sync_note, await until("settings")

    note, sync, sync_note, settings = on_a_panel(server, talk)

    assert note["error"] == sync_note["error"] == "Not a directory"
    assert sync["offset_s"] == 20
    assert settings["delay_s"] == 30


def test_a_note_cut_by_a_full_disk_does_not_damage_the_others(tmp_path):
    notes = tmp_path / "1.notes.jsonl"
    server = StreamServer(StreamSettings(), notes=notes)

    def note(text):
        server.command({"cmd": "note", "value": {"kind": "text", "text": text}})

    note("one")
    with files_up_to(notes.stat().st_size + 10):
        note("two")
    note("three")

    assert [json.loads(line)["text"] for line in notes.read_text().splitlines()] == ["one", "three"]


def test_the_report_reads_the_notes_when_the_first_one_did_not_fit(tmp_path):
    notes, recording = tmp_path / "1.notes.jsonl", tmp_path / "1.jsonl.gz"
    play(EVENTS, recording)
    server = StreamServer(StreamSettings(), notes=notes)

    with files_up_to(10):
        server.command({"cmd": "note", "value": {"kind": "text", "text": "one"}})
    server.command({"cmd": "note", "value": {"kind": "text", "text": "two"}})

    assert [json.loads(line)["text"] for line in notes.read_text().splitlines()] == ["two"]
    assert "two" in report(1, recording, notes, MODEL, LOOSE, None)


# Before the match


def test_a_new_match_starts_when_its_log_cannot_be_written(no_folder, capsys):
    assert (
        spectate_logged(5, 1000.0, no_folder / "spectates.jsonl", lambda match_id: "https://broadcast")
        == "https://broadcast"
    )

    out = capsys.readouterr().out
    assert out.startswith("warning: ") and "Not a directory" in out and "6" in out


def test_a_log_cut_by_a_full_disk_still_counts_the_others(tmp_path, capsys):
    log = tmp_path / "spectates.jsonl"
    spectate_logged(1, 1000.0, log, lambda match_id: "url")
    with files_up_to(log.stat().st_size + 10):
        spectate_logged(2, 1001.0, log, lambda match_id: "url")
    spectate_logged(3, 1002.0, log, lambda match_id: "url")

    assert [json.loads(line)["match_id"] for line in log.read_text().splitlines()] == [1, 3]
    assert spectates_left(1003.0, log) == 4
    assert "not counted" in capsys.readouterr().out


@pytest.mark.parametrize("room", [None, 20], ids=["no folder", "full disk"])
def test_watch_plays_the_match_when_nothing_can_be_written(tmp_path, monkeypatch, no_folder, capsys, room):
    recordings = no_folder if room is None else tmp_path / "recordings"
    save(MODEL, tmp_path / "model.json")
    played = []

    async def serve_match(events, *args):
        played.extend(event for event in events if event.name != "warning")

    ratings = Ratings()
    ratings.players = {str(i): [1.0, 0] for i in range(12)}
    monkeypatch.setattr(watch_module, "serve_match", serve_match)
    monkeypatch.setattr(watch_module, "live_events", lambda url, *more: iter(EVENTS))
    monkeypatch.setattr(watch_module, "ensure_container", lambda: None)
    monkeypatch.setattr(watch_module, "live_night_shift_ratings", lambda *args: (ratings, ""))
    monkeypatch.setattr(watch_module, "RECORDINGS", recordings)
    monkeypatch.setattr(
        watch_module,
        "spectate_logged",
        lambda m, now: spectate_logged(m, now, recordings / "spectates.jsonl", lambda _: "https://broadcast"),
    )

    with contextlib.nullcontext() if room is None else files_up_to(room):
        recording = watch_module.watch(5, tmp_path / "model.json", port=0, open_pages=False, pregame=True)

    assert played == EVENTS
    out = capsys.readouterr().out
    assert out.count("warning: ") == 3  # the log, the ratings, the recording
    assert "recording kept" not in out
    assert not aired_ratings_file(recording).is_file()


def test_ratings_cut_by_a_full_disk_leave_no_half_file(tmp_path, capsys):
    ratings, recording = Ratings(), tmp_path / "5.jsonl.gz"
    ratings.players = {str(i): [1.0, 0] for i in range(12)}

    with files_up_to(20):
        keep_ratings(ratings, recording)

    assert aired_ratings(recording) == (None, "")  # half a file would stop the session report and the replays
    assert "not saved" in capsys.readouterr().out


# The panel page


def panel_page(*notes: dict) -> list[dict]:
    """The note box, the text beside it and the warnings, after each step."""
    if NODE is None:
        pytest.skip("node is not installed")
    messages = [StreamSettings().public(), {"type": "teams", "teams": {}, "error": ""}]
    frontend = PANEL_PAGE.parents[1] / "frontend"
    script = json.dumps({"messages": messages, "pick": [0, ""], "notes": notes})
    run = subprocess.run([NODE, PANEL_PAGE, frontend], input=script, capture_output=True, text=True, check=True)
    return json.loads(run.stdout)["notes"]


NOTE = {"type": "note", "kind": "text", "text": "a steal", "game_s": 725}


def test_a_typed_note_leaves_its_box_only_once_it_is_saved():
    sent, failed, again, saved = panel_page(
        {"type": "a steal", "save": True},
        {"message": {**NOTE, "error": "No space left on device"}},
        {"save": True},
        {"message": NOTE},
    )

    assert sent["box"] == failed["box"] == again["box"] == "a steal"
    assert failed["status"] == "not saved: No space left on device"
    assert (saved["box"], saved["status"]) == ("", "saved: text at 12:05")


def test_what_is_typed_while_a_note_is_saved_stays():
    *_, saved = panel_page({"type": "a steal", "save": True}, {"type": "a steal, or not"}, {"message": NOTE})

    assert saved["box"] == "a steal, or not"


def test_the_warning_stays_on_the_panel_and_does_not_double_when_it_connects_again():
    warning = {"message": {"type": "warning", "text": "The recording stopped."}}
    shown = panel_page({"connect": True}, warning, {"message": {"type": "end"}}, {"connect": True}, warning)

    assert [step["warnings"] for step in shown] == [
        [],
        ["The recording stopped."],
        ["The recording stopped."],
        [],
        ["The recording stopped."],
    ]


# Windows


def test_an_error_of_windows_is_told_in_english_and_the_others_keep_their_words():
    french = PermissionError(13, "Accès refusé")
    french.winerror = 5
    unknown = OSError(10054, "Connexion fermée")
    unknown.winerror = 10054

    assert files.reason(french) == os.strerror(13)
    assert files.reason(ssl.SSLError(1, "certificate verify failed")) == "certificate verify failed"
    assert files.reason(OSError("offline")) == "offline"
    assert files.reason(unknown) == "Connexion fermée"


@pytest.mark.parametrize(("refused", "saved"), [(3, True), (1000, False)])
def test_a_file_that_windows_keeps_while_it_is_read_is_replaced_a_moment_later(tmp_path, monkeypatch, refused, saved):
    path, replace, tries = tmp_path / "teams.json", os.replace, []
    path.write_bytes(b"old")

    def busy(part, whole):
        tries.append(part)
        if len(tries) <= refused:
            raise PermissionError(13, "Permission denied")
        replace(part, whole)

    monkeypatch.setattr(files.sys, "platform", "win32")
    monkeypatch.setattr(files.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(files.os, "replace", busy)

    with contextlib.nullcontext() if saved else pytest.raises(PermissionError):
        files.write_whole(path, b"new")
    assert path.read_bytes() == (b"new" if saved else b"old")
