"""Which broadcast a match is followed from, and what it costs."""

import json
from http.client import RemoteDisconnected

import pytest

from deadlock_winprob.broadcasts import ConfirmSpectate, broadcast_for, open_broadcasts
from deadlock_winprob.doctor import check_quota
from deadlock_winprob.find_match import OTHER_GAME, public_modes
from deadlock_winprob.preflight import WatchError
from deadlock_winprob.spectates import spectate_logged, spectates_left

NOW = 1_797_864_000.0
VALVE = "http://dist1-ord1.steamcontent.com/tv/{}_258606302"


def log_with(path, count):
    path.write_text("".join(json.dumps({"match_id": i, "time": NOW - 60}) + "\n" for i in range(count)))
    return path


def never(match_id):
    raise AssertionError("spectated")


def test_open_broadcasts_keeps_only_valve_addresses_for_the_right_match():
    entries = [
        {"match_id": 1, "broadcast_url": VALVE.format(1), "updated_at": NOW - 60},
        {"match_id": 2, "broadcast_url": VALVE.format(9), "updated_at": NOW - 60},  # another match's
        {"match_id": 3, "broadcast_url": "http://localhost:3100/tv/3_1", "updated_at": NOW - 60},
        {"match_id": 4, "broadcast_url": "http://evil.example/.steamcontent.com/tv/4_1", "updated_at": NOW - 60},
        {"match_id": 5, "broadcast_url": VALVE.format(5), "updated_at": NOW - 4000},  # too old
    ]
    assert open_broadcasts(lambda url: json.dumps(entries).encode(), NOW) == {1: VALVE.format(1)}


def test_public_modes_reads_the_match_list():
    listed = [
        {"match_id": 7, "game_mode": 1, "match_mode_parsed": "Ranked"},
        {"match_id": 8, "match_mode_parsed": None},
        {"match_id": 9, "game_mode": 4},
        {"game_mode": 4},
        None,
    ]
    # Never None: a listed match is public, whatever its mode.
    assert public_modes(lambda url: json.dumps(listed).encode()) == {7: "Ranked", 8: "Unknown mode", 9: OTHER_GAME}


@pytest.mark.parametrize(
    "bad", [{"match_id": 2}, {"match_id": 2, "broadcast_url": "x", "updated_at": None}, {"match_id": None}, None]
)
def test_a_malformed_entry_does_not_hide_the_open_broadcasts(bad):
    entries = [bad, {"match_id": 1, "broadcast_url": VALVE.format(1), "updated_at": NOW - 60}]
    assert open_broadcasts(lambda url: json.dumps(entries).encode(), NOW) == {1: VALVE.format(1)}


@pytest.mark.parametrize(
    "failure", [TimeoutError("timed out"), KeyError("broadcast_url"), RemoteDisconnected("closed"), TypeError("null")]
)
def test_a_spectate_whose_answer_is_lost_still_counts(tmp_path, failure):
    def lost(match_id):
        raise failure

    with pytest.raises(WatchError, match="no usable answer"):
        spectate_logged(1, NOW, tmp_path / "log.jsonl", lost)
    assert spectates_left(NOW, tmp_path / "log.jsonl") == 5


def test_an_open_broadcast_is_used_without_spectating(tmp_path):
    log = log_with(tmp_path / "log.jsonl", 6)
    assert broadcast_for(1, {1: "url"}, log, NOW, get_url=never) == "url"
    assert spectates_left(NOW, log) == 0


def test_a_spectate_from_the_viewer_shows_in_winprob_doctor(tmp_path):
    log = tmp_path / "recordings" / "spectates.jsonl"
    assert check_quota(NOW, log).message == "6 of 6 spectates left this hour"
    assert broadcast_for(1, {}, log, NOW, get_url=lambda match_id: f"url {match_id}") == "url 1"
    assert check_quota(NOW, log).message == "5 of 6 spectates left this hour"


@pytest.mark.parametrize("used, left", [(4, 2), (5, 1)])
def test_the_last_two_spectates_need_a_confirmation(tmp_path, used, left):
    log = log_with(tmp_path / "log.jsonl", used)
    with pytest.raises(ConfirmSpectate, match=f"1 of the {left} spectates"):
        broadcast_for(1, {}, log, NOW, get_url=never)
    assert broadcast_for(1, {}, log, NOW, confirmed=True, get_url=lambda match_id: "url") == "url"
    assert spectates_left(NOW, log) == left - 1


def test_no_spectate_is_tried_when_none_is_left(tmp_path):
    log = log_with(tmp_path / "log.jsonl", 6)
    with pytest.raises(WatchError, match="No spectates left"):
        broadcast_for(1, {}, log, NOW, confirmed=True, get_url=never)
