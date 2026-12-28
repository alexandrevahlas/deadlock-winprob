"""The commands print one clear line when something is missing or cannot be looked up."""

import gzip
import io
import subprocess
import sys
import urllib.error

import pytest
from live_fixtures import stream
from test_delivery import MODEL, fight_stream

from deadlock_winprob import cli
from deadlock_winprob.live_events import recording_line
from deadlock_winprob.model import save


@pytest.mark.parametrize(
    "failure",
    [
        LookupError("no Steam profile with the vanity name 'zz-no-such-vanity'"),
        urllib.error.HTTPError("https://steamcommunity.com", 429, "Too Many Requests", {}, None),
    ],
)
@pytest.mark.parametrize("command", ["find", "watch"])
def test_a_failed_player_lookup_is_one_error_line_not_a_traceback(monkeypatch, capsys, failure, command):
    def fail(player):
        raise failure

    monkeypatch.setattr(cli, "find_player", fail)
    monkeypatch.setattr(cli, "hero_names", dict)
    args = cli.parse_args([command, "--player", "zz-no-such-vanity"])

    code = cli.cmd_find(args) if command == "find" else cli.cmd_watch(args)

    err = capsys.readouterr().err
    assert code == 1
    assert err.startswith("error: ") and len(err.strip().splitlines()) == 1


def test_a_session_report_without_a_recording_is_one_error_line(monkeypatch, capsys, tmp_path):
    def refuse(*args):
        raise AssertionError("nothing to fetch without a recording")

    monkeypatch.setattr(cli, "official", refuse)
    recording = tmp_path / "5.jsonl.gz"

    assert cli.cmd_session_report(cli.parse_args(["session-report", "5", "--recording", str(recording)])) == 1
    assert capsys.readouterr().err == f"error: no recording at {recording}\n"


def test_ratings_before_the_history_is_fetched_say_what_to_run(tmp_path):
    command = [sys.executable, "-m", "deadlock_winprob.pregame", "ratings", "--history", str(tmp_path / "none.json")]
    result = subprocess.run([*command, "--ratings", str(tmp_path / "ratings.json")], capture_output=True, text=True)

    assert result.returncode == 1
    assert "deadlock_winprob.pregame fetch" in result.stderr and "Traceback" not in result.stderr


def record(path, events):
    with gzip.open(path, "wt") as f:
        f.writelines(recording_line(event) for event in events)


def test_a_session_report_covers_every_recording_of_a_match_opened_again(monkeypatch, capsys, tmp_path):
    record(tmp_path / "5.jsonl.gz", stream(until=20.0))
    record(tmp_path / "5-1797931583.jsonl.gz", stream(until=60.0))
    record(tmp_path / "51-1797931583.jsonl.gz", stream(until=40.0))  # another match
    save(MODEL, tmp_path / "model.json")
    monkeypatch.setattr(cli, "RECORDINGS", tmp_path)
    monkeypatch.setattr(cli, "official", lambda *args: None)

    def recorded(*more):
        args = [
            "session-report",
            "5",
            "--model",
            str(tmp_path / "model.json"),
            "--out",
            str(tmp_path / "report.md"),
            *more,
        ]
        assert cli.cmd_session_report(cli.parse_args(args)) == 0
        capsys.readouterr()
        return [line for line in (tmp_path / "report.md").read_text().splitlines() if line.startswith("Recorded")]

    first, second = recorded()
    assert "to 0:20," in first and "to 1:00," in second
    assert recorded("--recording", str(tmp_path / "5.jsonl.gz")) == [first]


def test_a_session_report_is_written_beside_its_recording(monkeypatch, capsys, tmp_path):
    record(tmp_path / "5.jsonl.gz", stream(until=20.0))
    save(MODEL, tmp_path / "model.json")
    monkeypatch.setattr(cli, "RECORDINGS", tmp_path)
    monkeypatch.setattr(cli, "official", lambda *args: None)

    assert cli.cmd_session_report(cli.parse_args(["session-report", "5", "--model", str(tmp_path / "model.json")])) == 0
    assert (
        f"written to {tmp_path / 'session-5.md'}" in capsys.readouterr().out and (tmp_path / "session-5.md").is_file()
    )


def test_a_session_report_with_cards_goes_to_a_file_on_windows(monkeypatch, tmp_path):
    """Windows writes to a file or another program in cp1252, which has no arrow."""
    record(tmp_path / "5.jsonl.gz", fight_stream())
    save(MODEL, tmp_path / "model.json")
    monkeypatch.setattr(cli, "RECORDINGS", tmp_path)
    monkeypatch.setattr(cli, "official", lambda *args: None)
    printed = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(printed, encoding="cp1252", newline="\n"))
    monkeypatch.setattr(sys, "argv", ["winprob", "session-report", "5", "--model", str(tmp_path / "model.json")])

    with pytest.raises(SystemExit) as ended:
        cli.main()
    sys.stdout.flush()

    assert ended.value.code == 0
    saved = (tmp_path / "session-5.md").read_text(encoding="utf-8")
    assert "% \u2192 " in saved
    expected = saved.replace("\u2192", "?") + f"\nwritten to {tmp_path / 'session-5.md'}\n"
    assert printed.getvalue().decode("cp1252") == expected
