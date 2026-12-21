"""The commands print one clear line when something is missing or cannot be looked up."""

import subprocess
import sys
import urllib.error

import pytest

from deadlock_winprob import cli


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
