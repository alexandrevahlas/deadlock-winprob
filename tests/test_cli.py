"""winprob find and watch print one clear line when a player cannot be looked up."""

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
