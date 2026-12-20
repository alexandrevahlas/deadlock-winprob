"""Finding a live match by player or by rank (brief test 2)."""

import json
from pathlib import Path

import pytest

from deadlock_winprob.find_match import Streamer, account_id, active_matches, describe, find_player, top, with_player

FIXTURE = (Path(__file__).parent / "fixtures" / "active_matches.json").read_bytes()
VANITY_XML = b"<?xml version='1.0'?><profile><steamID64>76561197960287930</steamID64></profile>"
ACCOUNT = 22202  # 76561197960287930 - 76561197960265728


def fake_get(responses: dict[str, bytes]):
    calls = []

    def get(url: str) -> bytes:
        calls.append(url)
        for prefix, body in responses.items():
            if url.startswith(prefix):
                return body
        raise AssertionError(f"unexpected request {url}")

    get.calls = calls
    return get


def no_network(url: str) -> bytes:
    raise AssertionError(f"no request expected, got {url}")


@pytest.mark.parametrize(
    "player",
    ["22202", "76561197960287930", "https://steamcommunity.com/profiles/76561197960287930/", " 76561197960287930 "],
)
def test_account_ids_steam_ids_and_profile_urls_need_no_lookup(player):
    assert account_id(player, no_network) == ACCOUNT


@pytest.mark.parametrize("player", ["gabelogannewell", "https://steamcommunity.com/id/gabelogannewell/"])
def test_a_vanity_name_or_url_is_looked_up_without_a_key(player):
    get = fake_get({"https://steamcommunity.com/id/gabelogannewell?xml=1": VANITY_XML})

    assert account_id(player, get) == ACCOUNT
    assert get.calls == ["https://steamcommunity.com/id/gabelogannewell?xml=1"]


def test_an_unknown_vanity_name_says_so():
    get = fake_get({"https://steamcommunity.com/id/": b"<?xml version='1.0'?><response><error>not found</error></response>"})

    with pytest.raises(LookupError, match="nobody"):
        account_id("nobody", get)


def test_only_normal_games_are_kept_and_the_top_list_is_sorted_by_match_score():
    matches = active_matches(fake_get({"https://api.deadlock-api.com/v1/matches/active": FIXTURE}))

    assert [m["match_id"] for m in matches] == [157722288, 157725862, 157717132]
    assert [m["match_score"] for m in top(matches)] == [2489, 2453, 2373]


def test_a_player_is_found_in_the_match_they_play():
    matches = json.loads(FIXTURE)
    player = matches[1]["players"][4]["account_id"]

    assert [m["match_id"] for m in with_player(matches, player)] == [157725862]
    assert with_player(matches, 1) == []


def test_a_streamer_name_from_the_local_list_finds_their_match():
    matches = json.loads(FIXTURE)
    player = matches[2]["players"][0]["account_id"]
    get = fake_get({"https://api.deadlock-api.com/v1/matches/active?account_ids=": FIXTURE})
    streamers = {"somebody": Streamer("Somebody", "https://www.twitch.tv/somebody", str(player))}

    found_id, found = find_player("Somebody", get, streamers)

    assert found_id == player
    assert [m["match_id"] for m in found] == [157717132]
    assert get.calls == [f"https://api.deadlock-api.com/v1/matches/active?account_ids={player}"]


def test_a_match_is_described_with_its_time_score_and_heroes_by_name():
    match = json.loads(FIXTURE)[0]
    heroes = {p["hero_id"]: f"H{p['hero_id']}" for p in match["players"]}
    followed = match["players"][0]["account_id"]

    text = describe(match, heroes, now=match["start_time"] + 754, player=followed)

    assert text.splitlines()[0].startswith("match 157722288  about 12:34 in  score 2489")
    assert f"H{match['players'][0]['hero_id']}*" in text
    assert len(text.splitlines()) == 3
