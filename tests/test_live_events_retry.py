"""How the live client follows a match whose feed is lost, on a clock the test moves.

live_events(url, stop, restart, forever):
- stop is an Event: it ends the wait between two tries at once;
- restart starts the live server again when it refuses the connection;
- forever is for `watch`, which has no button to try again: it goes on every 5 minutes after the first 15.
Among the events of the match it puts its own TROUBLE events, whose data says why the feed is lost, in words, or
"" once the match goes on. They are not recorded.
"""

import io
import json
import subprocess
import time
import urllib.error
import urllib.request
from contextlib import nullcontext
from http.client import IncompleteRead, RemoteDisconnected

import pytest

from deadlock_winprob import live_events as live_module
from deadlock_winprob.live_events import TROUBLE, GaveUp, live_events
from deadlock_winprob.preflight import WatchError

URL = "http://localhost:3000/v1/live/demo/events?broadcast_url=x"
MINUTE = 60
KEEP_ALIVE = b":\n\n"  # the live server sends one every 15 s, also while it waits for Valve
CONNECTED = b'event: message\ndata: {"status":"connected"}\n\n'
END = b"event: end\ndata: end\n\n"
VALVE_GONE = "Demo not available: HTTP status client error (404 Not Found) for url (http://dist1-ord1.steamcontent.com/tv/1/sync)"
VALVE_SILENT = (
    "Demo not available: error sending request for url (http://dist1-ord1.steamcontent.com/tv/157404001_1/sync)"
)

NO_VALVE = "No connection to Valve"
NO_SERVER = "The live server is not answering"
NO_DOCKER = "Docker is not running"
NO_MATCH = "Valve no longer has this match, it may be over"
NOT_SENT = "Valve is not sending this match yet, or it is over"
NEVER_SENT = "Valve will probably not send this match"
NOT_BACK = "The feed did not come back"


def tick(number: int) -> bytes:
    return b'event: tick_end\ndata: {"tick":%d,"game_time":%d}\n\n' % (number, number // 64)


def error(text: str) -> bytes:
    return f"event: error\ndata: {text}\n\n".encode()


def refused() -> urllib.error.URLError:
    return urllib.error.URLError(ConnectionRefusedError(61, "Connection refused"))


def answer_500(message: str) -> urllib.error.HTTPError:
    body = json.dumps({"status": 500, "error": f"Internal server error: {message}"}).encode()
    return urllib.error.HTTPError(URL, 500, "Internal Server Error", {}, io.BytesIO(body))


class Evening:
    """The clock, the live server and the stop button of one test. Each connection is an error, or a list of
    what the server sends, where a number lets that many seconds pass. The last one is played again."""

    def __init__(self, *connections):
        self.connections = connections
        self.now, self.waits, self.urls, self.events, self.restarts = 1000.0, [], [], [], []
        self.stopped_at_wait = None
        self.sent_from = 1e9 if connections == ([],) else 0  # when Valve begins to send the match

    def monotonic(self) -> float:
        return self.now

    def is_set(self) -> bool:
        return self.stopped_at_wait is not None and len(self.waits) >= self.stopped_at_wait

    def wait(self, seconds: float) -> bool:
        self.waits.append(seconds)
        self.now += seconds
        return self.is_set()

    def urlopen(self, url: str, timeout: float):
        connection = self.connections[min(len(self.urls), len(self.connections) - 1)]
        self.urls.append(url)
        assert len(self.urls) < 1000, "it never gives up"
        connection = connection() if callable(connection) else connection
        if isinstance(connection, Exception):
            raise connection
        return nullcontext(self.lines(connection))

    def lines(self, connection):
        for part in connection:
            if isinstance(part, bytes):
                yield from part.splitlines(keepends=True)
            else:
                self.now += part

    def restart(self) -> None:
        self.restarts.append(self.now)

    def follow(self, restart=None, forever=False) -> list[str]:
        """Play the match to its end, and give the names of its events."""
        for event in live_events(URL, self, restart or self.restart, forever):
            self.events.append(event)
        return [event.name for event in self.events if event.name != TROUBLE]

    def told(self) -> list[str]:
        return [event.data for event in self.events if event.name == TROUBLE]


@pytest.fixture
def evening(monkeypatch):
    def start(*connections) -> Evening:
        out = Evening(*connections)
        monkeypatch.setattr(time, "monotonic", out.monotonic)
        monkeypatch.setattr(urllib.request, "urlopen", out.urlopen)
        monkeypatch.setattr(live_module, "not_sent", lambda url: out.now < out.sent_from)
        return out

    return start


def test_the_end_said_by_valve_is_the_end(evening):
    match = evening([CONNECTED, tick(1), END])

    assert match.follow() == ["message", "tick_end", "end"]
    assert (len(match.urls), match.waits, match.told()) == (1, [], [])


@pytest.mark.parametrize("cut", [
    [CONNECTED, tick(1), error("http status code error (404 Not Found)")],
    [CONNECTED, tick(1)],
    [CONNECTED, tick(1), b"event: tick_e"],
], ids=["error", "closed", "closed inside an event"])  # fmt: skip
def test_anything_else_is_a_lost_feed_and_the_same_address_is_used_again(evening, cut):
    match = evening(cut, refused, [CONNECTED, tick(2), END])

    events = match.follow()

    assert [name for name in events if name != "error"] == ["message", "tick_end", "message", "tick_end", "end"]
    assert match.urls == [URL] * 3


def test_it_tries_every_5_s_for_5_minutes_then_every_30_s_until_15_minutes_after_the_last_event(evening):
    match = evening([CONNECTED, tick(1)], refused)

    with pytest.raises(GaveUp, match="^The feed did not come back"):
        match.follow()

    assert match.waits == [5] * 60 + [30] * 20
    assert match.now == 1000 + 15 * MINUTE


def test_the_match_goes_on_after_14_minutes_and_a_later_cut_has_its_own_15(evening):
    pieces = [(14 * MINUTE, [CONNECTED, tick(2)]), (28 * MINUTE, [CONNECTED, tick(3), END])]
    match = evening([CONNECTED, tick(1)], lambda: pieces.pop(0)[1] if match.now >= 1000 + pieces[0][0] else refused())

    assert match.follow().count("tick_end") == 3
    assert match.now >= 1000 + 28 * MINUTE


def test_many_short_cuts_over_a_long_match_do_not_add_up(evening):
    pieces = [[CONNECTED, tick(1 + 64 * i), MINUTE / 2] for i in range(200)] + [[END]]
    match = evening(lambda: pieces.pop(0))

    assert match.follow().count("tick_end") == 200


def test_an_old_piece_sent_again_does_not_start_the_15_minutes_again(evening):
    # A match that stopped without its end: Valve still has the last piece, so each new connection
    # gives a snapshot of it, and then nothing.
    match = evening(
        [CONNECTED, tick(640)],
        [CONNECTED, tick(576), tick(640), MINUTE, error("http status code error (404 Not Found)")],
    )

    with pytest.raises(GaveUp):
        match.follow()

    assert 15 * MINUTE <= match.now - 1000 <= 17 * MINUTE  # the last try may begin just before


def test_a_live_server_that_waits_for_valve_is_left_to_it(evening):
    # It asks again for the same piece, so nothing is lost. A new connection would skip some.
    match = evening([CONNECTED, tick(1), *[15, KEEP_ALIVE] * 40, tick(2), END])

    assert match.follow() == ["message", "tick_end", "tick_end", "end"]
    assert len(match.urls) == 1


@pytest.mark.parametrize(("first_tick_after", "comes_back"), [(3, True), (6, False)])
def test_a_connection_made_just_before_the_15_minutes_are_over_gets_5_s(evening, first_tick_after, comes_back):
    # The second connection waits for Valve until 14:28, so the third one is made at 14:58.
    slow = [CONNECTED, 14 * MINUTE + 23, KEEP_ALIVE]
    match = evening([CONNECTED, tick(1)], slow, [CONNECTED, first_tick_after, KEEP_ALIVE, tick(2), END])

    if comes_back:
        assert match.follow()[-2:] == ["tick_end", "end"]
    else:
        with pytest.raises(GaveUp):
            match.follow()
    assert match.now == 1000 + 14 * MINUTE + 58 + first_tick_after


def test_a_live_server_that_waits_for_ever_is_given_up_on_too(evening):
    match = evening([CONNECTED, tick(1), *[15, KEEP_ALIVE] * 400])

    with pytest.raises(GaveUp, match=NO_VALVE):
        match.follow()

    assert 15 * MINUTE <= match.now - 1000 <= 16 * MINUTE


# A match that has not sent anything yet: opened before Valve sends it, or that it never sends


def test_a_match_that_valve_never_sends_is_asked_of_valve_alone_for_15_minutes(evening):
    match = evening([])

    with pytest.raises(GaveUp) as gave_up:
        match.follow()

    assert match.urls == [] and match.waits == [5] * 60 + [30] * 20  # the live server asks Valve 61 times for each try
    assert match.told() == [NOT_SENT, NEVER_SENT]
    assert str(gave_up.value) == f"{NEVER_SENT}."  # nothing was there to come back


def test_after_3_minutes_it_says_that_the_match_will_probably_not_be_sent(evening):
    match = evening([])
    match.stopped_at_wait = 3 * MINUTE // 5
    match.follow()
    assert match.told() == [NOT_SENT]

    later = evening([])
    later.stopped_at_wait = 3 * MINUTE // 5 + 1
    later.follow()
    assert later.told() == [NOT_SENT, NEVER_SENT]


def test_watch_gives_up_on_it_too(evening):
    match = evening([])

    with pytest.raises(GaveUp, match=NEVER_SENT):
        match.follow(forever=True)

    assert match.now == 1000 + 15 * MINUTE


@pytest.mark.parametrize(
    ("sent_after", "begins_after", "told"),
    [(0, 0, []), (63, 65, [NOT_SENT, ""]), (14 * MINUTE, 14 * MINUTE, [NOT_SENT, NEVER_SENT, ""])],
)
def test_a_match_that_valve_sends_late_begins_by_itself(evening, sent_after, begins_after, told):
    match = evening([CONNECTED, tick(1), END])
    match.sent_from = 1000 + sent_after

    assert match.follow() == ["message", "tick_end", "end"]
    assert match.told() == told
    assert (match.now, match.urls) == (1000 + begins_after, [URL])


def test_a_match_that_was_sent_late_and_is_lost_again_has_its_own_15_minutes(evening):
    match = evening([CONNECTED, tick(1)], lambda: answer_500(VALVE_GONE))
    match.sent_from = 1000 + 14 * MINUTE

    with pytest.raises(GaveUp, match=f"^{NOT_BACK}. {NO_MATCH}.$"):
        match.follow()

    assert match.now == 1000 + 29 * MINUTE
    assert match.told() == [NOT_SENT, NEVER_SENT, "", NO_SERVER, NO_MATCH]


@pytest.mark.parametrize("forever", [False, True], ids=["start", "watch"])
@pytest.mark.parametrize(("connection", "why"), [
    (lambda: answer_500(VALVE_SILENT), NO_VALVE), ([CONNECTED], NO_SERVER), ([CONNECTED, tick(0)], NO_SERVER),
], ids=["no connection", "nothing but hello", "tick 0"])  # fmt: skip
def test_a_match_that_cannot_start_for_another_reason_says_it_and_has_the_same_15_minutes(
    evening, connection, why, forever
):
    match = evening(connection)

    with pytest.raises(GaveUp) as gave_up:
        match.follow(forever=forever)

    assert (match.now, match.told(), str(gave_up.value)) == (1000 + 15 * MINUTE, [why], f"{why}.")


def test_a_live_server_that_waits_for_the_first_second_for_ever_is_given_up_on(evening):
    match = evening([CONNECTED, *[15, KEEP_ALIVE] * 400])

    with pytest.raises(GaveUp, match=NO_VALVE):
        match.follow(forever=True)

    assert 15 * MINUTE <= match.now - 1000 <= 16 * MINUTE


def raise_(problem):
    raise problem


def docker_closed():
    raise WatchError("Docker is not running: start Docker Desktop, then try again.")


def container_broken():
    raise WatchError("could not start the live-events container (docker start live-events-patched): no space left")


@pytest.mark.parametrize(("problem", "restart", "why"), [
    (refused, None, NO_SERVER),
    (refused, docker_closed, NO_DOCKER),
    (refused, container_broken, NO_SERVER),
    (lambda: RemoteDisconnected("closed without an answer"), None, NO_SERVER),
    (lambda: TimeoutError("timed out"), None, NO_VALVE),  # it answers only once Valve did, or after minutes
    (lambda: answer_500(VALVE_SILENT), None, NO_VALVE),  # with 404 in the match id
    (lambda: answer_500(VALVE_GONE), None, NO_MATCH),
    ([CONNECTED, error("http client error")], None, NO_VALVE),
], ids=[
    "server stopped", "docker closed", "container broken", "no answer", "too long", "no connection", "match gone", "error",
])  # fmt: skip
def test_the_reason_is_said_in_words(evening, problem, restart, why):
    match = evening([CONNECTED, tick(1), error("http client error")], problem)

    with pytest.raises(GaveUp, match=why):
        match.follow(restart)

    assert match.told()[-1] == why


@pytest.mark.parametrize("problem", [IncompleteRead(b"{"), ConnectionResetError(54, "reset")], ids=repr)
def test_an_error_that_is_cut_while_it_is_read_is_tried_again(evening, problem):
    def cut():
        answer = answer_500(VALVE_SILENT)
        answer.read = lambda: raise_(problem)
        return answer

    match = evening([CONNECTED, tick(1)], cut, [CONNECTED, tick(2), END])

    assert match.follow()[-2:] == ["tick_end", "end"]


def test_the_reason_goes_with_the_first_new_second_of_the_match_and_not_before(evening):
    match = evening(
        [CONNECTED, tick(640)], refused, [CONNECTED, tick(640)], refused, [CONNECTED, tick(640), tick(704), END]
    )

    match.follow()

    said = [event.data if event.name == TROUBLE else event.name for event in match.events]
    assert said[-5:] == ["message", "tick_end", "", "tick_end", "end"]
    assert match.told()[0] == match.told()[-2] == NO_SERVER and match.told().count("") == 1


def test_a_stopped_live_server_is_started_again_once(evening):
    match = evening([CONNECTED, tick(1)], refused, [CONNECTED, tick(2), END])

    match.follow()

    assert len(match.restarts) == 1


def test_a_live_server_that_does_not_start_is_asked_every_30_s_at_most(evening):
    match = evening([CONNECTED, tick(1)], refused)

    with pytest.raises(GaveUp):
        match.follow()

    between = [later - earlier for earlier, later in zip(match.restarts, match.restarts[1:])]
    assert len(match.restarts) >= 25 and min(between) >= 30


def test_with_docker_closed_the_reason_does_not_change_from_one_try_to_the_next(evening):
    match = evening([CONNECTED, tick(1)], refused)

    with pytest.raises(GaveUp, match=NO_DOCKER):
        match.follow(docker_closed)

    assert match.told() == [NO_SERVER, NO_DOCKER]  # first for the connection that closed


def test_once_docker_is_back_the_reason_is_no_longer_docker(evening):
    match = evening(
        [CONNECTED, tick(1)], refused, refused, lambda: answer_500(VALVE_SILENT), refused, [CONNECTED, tick(2), END]
    )

    match.follow(docker_closed)

    assert match.told() == [NO_SERVER, NO_DOCKER, NO_VALVE, NO_SERVER, ""]


@pytest.mark.parametrize("silence", [20 * MINUTE, 120 * MINUTE])
def test_watch_goes_on_every_5_minutes_after_15_and_the_match_comes_back(evening, silence):
    match = evening(
        [CONNECTED, tick(1)], lambda: [CONNECTED, tick(2), END] if match.now >= 1000 + silence else refused()
    )

    assert match.follow(forever=True)[-2:] == ["tick_end", "end"]
    assert match.waits == [5] * 60 + [30] * 20 + [5 * MINUTE] * ((silence - 15 * MINUTE) // (5 * MINUTE))
    assert match.told() == [NO_SERVER, NOT_BACK, ""]


def test_watch_asks_again_a_live_server_that_waits_for_ever(evening):
    match = evening(
        [CONNECTED, tick(1), *[15, KEEP_ALIVE] * 400], [CONNECTED, *[15, KEEP_ALIVE] * 400], [CONNECTED, tick(2), END]
    )

    assert match.follow(forever=True)[-2:] == ["tick_end", "end"]
    assert match.now <= 1000 + 30 * MINUTE


def test_a_live_server_that_answers_is_never_restarted(evening):
    match = evening(
        [CONNECTED, tick(1)],
        lambda: answer_500(VALVE_SILENT),
        lambda: TimeoutError("timed out"),
        [CONNECTED, tick(2), END],
    )

    match.follow()

    assert match.restarts == []


FAILURES = [WatchError("no"), FileNotFoundError("docker"), subprocess.TimeoutExpired("docker", 60), RuntimeError("?")]


@pytest.mark.parametrize("failure", FAILURES, ids=repr)
def test_a_restart_that_fails_in_any_way_does_not_end_the_match(evening, failure):
    def restart():
        raise failure

    match = evening([CONNECTED, tick(1)], refused, refused, [CONNECTED, tick(2), END])

    assert match.follow(restart)[-2:] == ["tick_end", "end"]


def test_a_stop_ends_the_tries_without_a_word(evening):
    match = evening([CONNECTED, tick(1)], refused)
    match.stopped_at_wait = 3

    assert match.follow() == ["message", "tick_end"]
    assert (len(match.waits), len(match.urls)) == (3, 3)
