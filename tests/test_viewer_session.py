"""A match followed in the viewer: its spoiler delay, its file, and how it always ends."""

import json
import threading
from contextlib import suppress

import pytest
from live_fixtures import building, buildings, stream
from test_delivery import KILL, LOOSE, MODEL
from viewer_feed import match_feed

from deadlock_winprob.model import Model
from deadlock_winprob.swings import load_config
from deadlock_winprob.viewer_session import Roster, Session, load_session, read_lines, run_feed, saved_sessions

HEADER = {"type": "match", "match_id": 5, "opened_at": 1.0, "state": "live", "teams": ["", ""]}


def tick(t):
    return {"type": "tick", "t_s": t, "p_team0": 0.5}


def test_messages_wait_for_the_spoiler_delay_the_end_included(tmp_path):
    session = Session(HEADER, tmp_path, delay_s=30)
    session.publish(tick(1), now=100)
    session.publish({"type": "end", "winner": 0}, now=110)
    assert session.release(now=129) == []
    assert session.release(now=131) == [tick(1)]
    assert session.shown == [tick(1)]
    assert session.release(now=141) == [{"type": "end", "winner": 0}]


def test_why_a_match_has_not_started_is_not_delayed_nor_saved_and_goes_once_it_starts(tmp_path):
    session = Session(HEADER, tmp_path, delay_s=30)
    session.publish({"type": "trouble", "text": "Not there"}, now=100)
    assert session.release(now=100) == [{"type": "feed", "state": "waiting", "why": "Not there"}]
    assert session.release(now=101) == []
    session.publish({"type": "trouble", "text": ""}, now=110)
    session.publish(tick(1), now=110)
    assert session.release(now=111) == [{"type": "feed", "state": "waiting"}]
    assert session.release(now=112) == []
    assert session.release(now=141)[0] == tick(1)
    assert "trouble" not in (tmp_path / "5.jsonl").read_text()


def test_a_saved_match_opens_again_with_every_message(tmp_path):
    session = Session(HEADER, tmp_path, delay_s=600)
    session.publish(tick(1), now=0)
    session.publish(tick(2), now=1)
    session.close()
    assert saved_sessions(tmp_path) == [{"match_id": 5, "opened_at": 1.0, "name": "5.jsonl"}]
    again = load_session(tmp_path / "5.jsonl")
    assert again.header["state"] == "saved"
    assert again.shown == [tick(1), tick(2)]


def test_a_line_cut_off_by_a_crash_is_left_out(tmp_path):
    path = tmp_path / "5.jsonl"
    path.write_text(json.dumps(HEADER) + "\n" + json.dumps(tick(1)) + '\n{"type": "ti')
    assert load_session(path).shown == [tick(1)]


def test_a_match_that_never_streamed_leaves_no_file(tmp_path):
    session = Session(HEADER, tmp_path)
    session.publish({"type": "end", "error": "lost"}, now=0)
    assert list(tmp_path.iterdir()) == []


def test_following_a_match_twice_keeps_both_files(tmp_path):
    for _ in range(2):
        session = Session(HEADER, tmp_path)
        session.publish(tick(1), now=0)
        session.close()
    assert len(list(tmp_path.iterdir())) == 2


def test_teams_picked_during_or_after_a_match_are_kept_with_it(tmp_path):
    session = Session(dict(HEADER), tmp_path)
    session.publish(tick(1), now=0)
    session.set_teams(["Cloud9", "Leviathan"])
    session.publish(tick(2), now=1)
    session.close()
    again = load_session(tmp_path / "5.jsonl")
    assert again.header["teams"] == ["Cloud9", "Leviathan"]
    assert again.shown == [tick(1), tick(2)]
    again.set_teams(["Leviathan", ""])
    assert load_session(tmp_path / "5.jsonl").header["teams"] == ["Leviathan", ""]


@pytest.mark.parametrize(
    ("failure", "text"),
    [(OSError("refused"), "The live feed was lost: refused"), (KeyError("x"), "stopped before the end")],
)
def test_a_feed_that_breaks_ends_the_match_instead_of_freezing_it(failure, text):
    def broken():
        yield from list(match_feed(20))[:-1]
        raise failure

    seen = []
    with suppress(KeyError):  # a bug still reaches the terminal, after the page was told
        run_feed(broken(), Model("constant"), load_config(), None, Roster({}), threading.Event(), seen.append)
    assert seen[-2]["type"] == "tick"
    assert seen[-1]["type"] == "end" and text in seen[-1]["error"]


def test_a_name_with_a_unicode_line_separator_does_not_cut_the_saved_match(tmp_path):
    session = Session(dict(HEADER), tmp_path)
    roster = {"type": "roster", "players": [{"team": 0, "name": "a\u2028b\u2029c\u0085d", "hero": "Haze"}]}
    session.publish(roster, now=0)
    session.publish(tick(1), now=0)
    session.close()
    assert load_session(tmp_path / "5.jsonl").shown == [roster, tick(1)]


def test_a_file_cut_inside_a_letter_opens_and_keeps_the_teams_picked_later(tmp_path):
    path = tmp_path / "5.jsonl"
    whole = json.dumps(HEADER) + "\n" + json.dumps(tick(1)) + "\n"
    path.write_bytes(whole.encode() + '{"type": "roster", "players": [{"name": "É'.encode()[:-1])
    session = load_session(path)
    assert session.shown == [tick(1)]
    session.set_teams(["Cloud9", ""])
    assert load_session(path).header["teams"] == ["Cloud9", ""]


def test_a_full_disk_stops_the_saving_and_not_the_match(tmp_path, capsys):
    class Full:
        closed = False

        def write(self, text):
            raise OSError(28, "No space left on device")

        def close(self):
            raise OSError(28, "No space left on device")

    session = Session(dict(HEADER), tmp_path)
    session.publish(tick(1), now=0)
    session.file = Full()
    session.publish(tick(2), now=0)
    session.publish(tick(3), now=0)
    session.publish({"type": "end", "winner": 0}, now=0)
    assert session.release(now=0) == [tick(1), {"type": "unsaved"}, tick(2), tick(3), {"type": "end", "winner": 0}]
    assert session.stop.is_set()
    assert "no longer saved" in capsys.readouterr().err


def test_a_match_shows_the_fight_it_ends_in_and_no_swing_for_a_fight_cut_by_a_gap():
    patron = next(b for b in buildings(3) if b[0] == "boss_tier3")
    core = {
        134.0: [building("boss_tier3", 134.0, patron[1], 3, None, 1)],
        138.25: [building("boss_tier3", 138.25, patron[1], 3, None, 0)],
    }
    won = stream({130.0: KILL, **core}, until=150.0)
    cut = [
        e
        for e in stream({130.0: KILL}, until=200.0)
        if e.name == "end" or not 135 < json.loads(e.data).get("game_time", 0) < 145
    ]

    def seen(events):
        messages = []
        run_feed(events, MODEL, LOOSE, None, Roster({}), threading.Event(), messages.append)
        return [m["type"] for m in messages if m["type"] in ("swing", "gap", "end")]

    assert seen(won) == ["swing", "end"]
    assert seen(cut) == ["gap", "end"]


# A feed that stops for a while and then sends what it missed (see test_late_feed.py)


def followed(session: Session, until: float, moments: list[tuple[int, float]]) -> list[tuple[float, dict]]:
    """What the page gets, and when: these seconds of the game arrive at these moments."""
    got, waiting, now = [], list(moments), 0.0
    while now < until:
        now = round(now + 0.25, 2)
        while waiting and waiting[0][1] <= now:
            second, moment = waiting.pop(0)
            session.heard(moment, tick=second * 64)
            session.publish(tick(second), moment)
        got += [(now, message) for message in session.release(now)]
    return got


STALL = [
    *((s, s) for s in range(61)),
    *((s, 100 + (s - 61) / 5) for s in range(61, 110)),
    *((s, s) for s in range(110, 200)),
]


def test_the_viewer_says_that_its_feed_is_late_until_it_has_caught_up(tmp_path):
    session = Session(dict(HEADER), tmp_path)
    states = [
        (now, {k: v for k, v in m.items() if k != "type"})
        for now, m in followed(session, 199, STALL)
        if m["type"] == "feed"
    ]

    assert states[0] == (70, {"state": "late", "silent_s": 10, "behind_s": 10})
    assert (99, {"state": "late", "silent_s": 39, "behind_s": 39}) in states
    assert (105, {"state": "late", "silent_s": 0, "behind_s": 19}) in states
    assert states[-1][1] == {"state": "live"} and 108 <= states[-1][0] <= 109
    assert session.feed == {"state": "live"}
    assert not any(m["type"] == "feed" for m in session.shown)


def test_the_state_of_the_feed_is_not_saved_with_the_match(tmp_path):
    session = Session(dict(HEADER), tmp_path)
    followed(session, 199, STALL)
    session.close()

    assert not any(m["type"] == "feed" for m in read_lines(session.path))


def test_a_spoiler_delay_that_hides_the_stall_shows_each_second_at_its_time(tmp_path):
    session = Session(dict(HEADER), tmp_path, delay_s=60)
    got = followed(session, 260, STALL)

    assert not any(m["type"] == "feed" for _, m in got)
    shown = [(m["t_s"], now) for now, m in got if m["type"] == "tick"]
    assert [second for second, _ in shown] == list(range(200))
    assert all(60 <= now - second <= 64.5 for second, now in shown)


def test_nothing_says_that_the_feed_stopped_before_the_spoiler_delay_is_over(tmp_path):
    session = Session(dict(HEADER), tmp_path, delay_s=20)
    states = [now for now, m in followed(session, 199, STALL) if m["type"] == "feed"]

    assert states[0] == 90


def test_a_pause_is_shown_as_one_behind_the_spoiler_delay(tmp_path):
    session = Session(dict(HEADER), tmp_path, delay_s=20)
    for second in range(61):
        session.heard(second, tick=second * 64)
        session.publish(tick(second), second)
        session.release(second)
    session.heard(60, paused=True, tick=60 * 64)
    states = {}
    for now in range(61, 200):
        session.heard(now, tick=now * 64)
        session.release(now)
        states[now] = session.feed

    assert {state["state"] for now, state in states.items() if now < 80} == {"live"}
    assert {state["state"] for now, state in states.items() if now > 80} == {"paused"}


def test_a_pause_after_a_stall_reaches_the_page_after_the_spoiler_delay_and_not_before(tmp_path):
    session = Session(dict(HEADER), tmp_path, delay_s=20)
    followed(
        session,
        100,
        [*((s, s) for s in range(61)), *((s, 90) for s in range(61, 91)), *((s, s) for s in range(91, 101))],
    )
    session.heard(100, paused=True, tick=100 * 64)
    states = {}
    for now in range(101, 160):
        session.heard(now, tick=now * 64)
        session.release(now)
        states[now] = session.feed["state"]

    assert {state for now, state in states.items() if now < 120} == {"live"}
    assert {state for now, state in states.items() if now >= 120} == {"paused"}


def test_the_result_of_a_match_comes_with_its_last_second_after_a_stall(tmp_path):
    session = Session(dict(HEADER), tmp_path, delay_s=60)
    got = followed(session, 104, STALL[:81])
    session.publish({"type": "end", "winner": 0}, 104)
    got += [(now, m) for now in range(105, 200) for m in session.release(now)]

    assert next(now for now, m in got if m["type"] == "end") == next(now for now, m in got if m == tick(80))
