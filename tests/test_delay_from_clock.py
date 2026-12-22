"""The stream delay set from the clock on stream (brief 23): the caster types a game time and presses Match when
the stream shows it.

The start page sends {"cmd": "match_clock", "value": "12:34"} and the page that pressed gets
{"type": "clock_matched", "error", "ahead_s"}: why nothing changed, or how far the stream is ahead of the feed,
0 when it is behind. The new delay reaches every page with the settings, like one typed by hand.
"""

import json

import pytest

from test_late_feed import ARRIVALS, GAME_S, STALL, broadcast, steady
from test_start import FIRST, Broadcasts, evening, files, long_match, tick_at
from test_start_page import Nothing, of, sample

assert broadcast and files and sample  # the fixtures, used by name
LATE = "The feed is late. Try again once it is back."
PAUSED = "The game is paused. Try again once it goes on."
MISSING = "The feed does not have that second. Type a later time."
NOT_LIVE = "No match is live."
NO_CLOCK = "Type the game clock, like 12:34."
TOO_FAR = "That is over 600 s away. Check the time."


def clock(second: int) -> str:
    return "{}:{:02}".format(*divmod(GAME_S + second, 60))


def done(ahead_s: int = 0) -> dict:
    return {"type": "clock_matched", "error": "", "ahead_s": ahead_s}


def refused(error: str) -> dict:
    return {"type": "clock_matched", "error": error, "ahead_s": 0}


def left_at(broadcast, delay_s: float, rows: list, second: int) -> float:
    """When a second leaves with this delay from the start: a delay set too short would let it out at the press too."""
    at = broadcast(delay_s=delay_s).play(rows)
    return dict(at.wait(at.now + delay_s + 1).seconds_on_stream())[second]


@pytest.mark.parametrize("name", ARRIVALS)
@pytest.mark.parametrize("behind_s", [6, 25])
def test_the_typed_second_leaves_for_the_overlay_at_the_press(broadcast, name, behind_s):
    """With the uneven arrivals of real matches, wherever in a burst the second came."""
    rows = [row for row in ARRIVALS[name] if isinstance(row[0], int)]
    typed = [s for s, _, _ in rows[60:-60:7]]
    checked = 0
    for second in typed:
        at = broadcast(delay_s=60)
        arrived = next(moment for s, _, moment in rows if s == second)
        press = round(arrived + behind_s, 1)
        so_far = [row for row in ARRIVALS[name] if row[2] <= press]
        at.play(so_far).wait(press)
        if at.server.match_clock(clock(second))["error"]:
            continue  # a late feed or a pause, tested below
        assert second in dict(at.wait(press + 1).seconds_on_stream())
        assert left_at(broadcast, at.server.settings.delay_s, so_far, second) == pytest.approx(press, abs=1), second
        checked += 1
    assert checked >= len(typed) / 2


def test_the_delay_counts_from_when_the_second_came_and_not_from_the_last_one(broadcast):
    at = broadcast(delay_s=60).play(steady(0, 100)).wait(100.4)

    assert at.server.match_clock(clock(80)) == done()
    assert at.server.settings.delay_s == 20


def test_a_second_that_came_in_a_short_stall_counts_from_where_its_own_delay_does(broadcast):
    rows = [*steady(0, 100), *((s, s, 108) for s in range(101, 109)), *steady(109, 130)]
    at = broadcast(delay_s=60).play(rows)

    assert at.server.match_clock(clock(101)) == done()
    assert left_at(broadcast, at.server.settings.delay_s, rows, 101) == pytest.approx(130, abs=0.2)


def test_pressed_twice_gives_the_same_delay(broadcast):
    at = broadcast().play(steady(0, 100))
    at.server.match_clock(clock(80))
    first = at.server.settings.delay_s
    at.wait(100.6)
    at.server.match_clock(clock(80))

    assert at.server.settings.delay_s == pytest.approx(first, abs=1)


@pytest.mark.parametrize("before", [60, 5])
def test_a_card_that_waits_follows_the_new_delay_and_airs_once(broadcast, before):
    at = broadcast(delay_s=before).play(steady(0, 98))
    at.swing("a card")  # at 98 s
    at.play(steady(99, 100))
    at.server.match_clock(clock(80))
    at.play(steady(101, 180))

    assert [moment for moment, m in at.to_overlay if m["type"] == "swing"] == [pytest.approx(118, abs=0.2)]


# The stream is ahead of the feed


def test_a_stream_ahead_of_the_feed_gets_no_delay_and_is_told_so(broadcast):
    at = broadcast(delay_s=30).play(steady(0, 100))

    assert at.server.match_clock(clock(112)) == done(ahead_s=12)
    assert at.server.settings.delay_s == 0


def test_a_second_that_is_about_to_come_is_no_stream_ahead(broadcast):
    """The feed sends its seconds in bursts: 2 s without one are not 2 s behind the stream."""
    at = broadcast(delay_s=30).play(steady(0, 100)).wait(103)

    assert at.server.match_clock(clock(102)) == done()
    assert at.server.settings.delay_s == 1


# Refused, and the delay stays as it was


def is_refused(at, value: object, error: str) -> None:
    before = at.server.settings.delay_s
    assert at.server.match_clock(value) == refused(error)
    assert at.server.settings.delay_s == before == at.server.delay.delay_s


@pytest.mark.parametrize("value", ["", "12", "1234", "12:3", "12:60", "-1:30", "nan", "1e3", "12:34.5", "a:bc", None, 754, ["12:34"], "١٢:34"])
def test_what_is_not_a_clock_is_refused(broadcast, value):
    is_refused(broadcast(delay_s=30).play(steady(0, 100)), value, NO_CLOCK)


def test_no_match_or_one_that_is_over_is_refused(broadcast):
    is_refused(broadcast(delay_s=30), "12:34", NOT_LIVE)
    at = broadcast(delay_s=30).play(steady(0, 100))
    at.publish({"type": "end", "winner": 0})
    is_refused(at, clock(90), NOT_LIVE)


def test_a_late_feed_is_refused_until_it_has_caught_up(broadcast):
    at = broadcast(delay_s=30)
    at.play([row for row in STALL if row[2] <= 60]).wait(75)
    is_refused(at, clock(50), LATE)
    at.play([row for row in STALL if 75 < row[2] <= 104])
    is_refused(at, clock(70), LATE)  # data again, and still behind
    at.play([row for row in STALL if row[2] > 104])

    assert at.server.match_clock(clock(180)) == done()
    assert at.server.settings.delay_s == 20


def test_a_second_the_feed_missed_is_refused(broadcast):
    at = broadcast(delay_s=30).play([*steady(10, 50), *steady(60, 100)])

    for second in (5, 55):  # before the match was opened, and in a gap
        is_refused(at, clock(second), MISSING)


@pytest.mark.parametrize("typed", [50, 1400])
def test_a_delay_over_600_s_is_refused(broadcast, typed):
    is_refused(broadcast(delay_s=30).play(steady(0, 700)), clock(typed), TOO_FAR)


# A pause: right for a second before or after it, refused for one the pause made longer


PAUSE = [*steady(0, 100), ("pause", 100.5, 100.5), *(("data", s, s) for s in range(101, 140)), ("go", 140, 140), *((s, s + 40, s + 40) for s in range(101, 161))]


def test_a_second_before_the_pause_is_right_while_the_game_is_paused(broadcast):
    at = broadcast(delay_s=30).play([row for row in PAUSE if row[2] <= 110])

    assert at.server.match_clock(clock(90)) == done()
    assert at.server.settings.delay_s == 20


def test_a_second_to_come_is_refused_while_the_game_is_paused(broadcast):
    is_refused(broadcast(delay_s=30).play([row for row in PAUSE if row[2] <= 110]), clock(101), PAUSED)


def test_after_the_pause_only_the_second_it_made_longer_is_refused(broadcast):
    """The stream shows it for the whole pause, so the moment of the press says nothing."""
    at = broadcast(delay_s=30).play([row for row in PAUSE if row[2] <= 160])

    is_refused(at, clock(101), MISSING)
    for second, delay_s in ((110, 10), (100, 60)):
        assert at.server.match_clock(clock(second)) == done()
        assert at.server.settings.delay_s == delay_s


def test_the_second_after_one_that_came_during_the_pause_is_the_long_one(broadcast):
    rows = [*steady(0, 100), ("pause", 100.5, 100.5), (101, 101, 101), ("go", 140, 140), *((s, s + 39, s + 39) for s in range(102, 120))]
    at = broadcast(delay_s=30).play(rows)

    is_refused(at, clock(102), MISSING)
    assert at.server.match_clock(clock(103)) == done()


def test_a_match_opened_again_forgets_the_seconds_of_before(broadcast):
    at = broadcast(delay_s=30).play(steady(0, 100))
    at.server.reset(None, same_match=True)
    is_refused(at, clock(90), NOT_LIVE)
    at.play(steady(120, 125))
    is_refused(at, clock(90), MISSING)


# From the start page


def test_the_delay_is_saved_and_every_page_shows_it(files):
    async def play(desk):
        start, other, panel = await desk.page("start"), await desk.page("start"), await desk.page("panel")
        await start.send("delay", value=300)
        await desk.open(start, FIRST)
        await panel.until(tick_at(199))
        await start.send("match_clock", value="0:02")
        reply = await start.until(of("clock_matched"))
        assert reply == done() and not other.of("clock_matched")
        shown = [(await page.until(of("settings", delay_s=page.of("settings")[-1]["delay_s"])))["delay_s"] for page in (start, other, panel)]
        assert len(set(shown)) == 1 and shown[0] < 10
        assert json.loads(files.settings.read_text())["delay_s"] == shown[0]

    evening(files, Broadcasts({FIRST: long_match()}), play)


@pytest.mark.parametrize("sampled", [False, True])
def test_without_a_live_match_the_page_says_so(files, sample, sampled):
    async def play(desk):
        start, panel = await desk.page("start"), await desk.page("panel")
        if sampled:
            await start.send("sample")
            await panel.until(tick_at(100))
        await start.send("match_clock", value="12:34")
        assert await start.until(of("clock_matched")) == refused(NOT_LIVE)

    evening(files, Nothing(), play)

