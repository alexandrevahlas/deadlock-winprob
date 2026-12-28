"""The stream delay set from the clock on stream: the caster types a game time and presses Match when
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


@pytest.mark.parametrize("name", ARRIVALS)
@pytest.mark.parametrize("behind_s", [8, 25])
def test_no_second_leaves_before_the_stream_shows_it(broadcast, name, behind_s):
    """With the uneven arrivals of real matches, wherever in a burst the typed second came, until the end."""
    rows = [row for row in ARRIVALS[name] if isinstance(row[0], int)]
    even = min(moment - tick_s for _, tick_s, moment in rows)
    over = {s: tick_s + even + behind_s for s, tick_s, _ in rows}  # when each second is over on the stream
    late, delays = [], []
    typed_seconds = [s for s, _, _ in rows[60:-60:35]]
    for typed in typed_seconds:
        pressed = over[typed] - 1  # the clock turns to it a second before it is over
        at = broadcast(delay_s=60).play([row for row in ARRIVALS[name] if row[2] <= pressed]).wait(pressed)
        if at.server.match_clock(clock(typed))["error"]:
            continue  # a late feed or a pause, tested below
        delays.append(at.server.settings.delay_s)
        at.play([row for row in ARRIVALS[name] if row[2] > pressed]).wait(rows[-1][2] + 40)
        late += [moment - over[s] for s, moment in at.seconds_on_stream() if moment > pressed + 1]
    assert len(delays) >= len(typed_seconds) / 2
    assert max(delays) <= behind_s + 1  # nor much later
    assert min(late) > -0.15  # the server looks every tenth of a second


def test_the_delay_counts_from_when_the_second_came_and_not_from_the_last_one(broadcast):
    """In whole seconds, rounded up: too late is better than too early. The feed sends a second once it is over,
    so the clock of the stream turns to it a second before the delay of its message is up."""
    at = broadcast(delay_s=60).play(steady(0, 100)).wait(100.4)

    assert at.server.match_clock(clock(80)) == done()
    assert at.server.settings.delay_s == 22  # 21.4


def test_a_second_that_came_in_a_short_stall_gives_the_same_delay_as_the_others(broadcast):
    rows = [*steady(0, 100), *((s, s, 108) for s in range(101, 109)), *steady(109, 130)]
    at = broadcast(delay_s=60).play(rows)

    assert at.server.match_clock(clock(101)) == done()
    assert at.server.settings.delay_s == 30


def matched_at_100(broadcast, late_by: float = 0):
    """The stream is over second 71 when Match is pressed: 30 s of delay with a steady feed."""
    at = broadcast(delay_s=60).play([*steady(0, 90), *steady(91, 100, late_by)]).wait(100 + late_by)
    assert at.server.match_clock(clock(71 + round(late_by))) == done()
    assert at.server.settings.delay_s == 30
    return at


def test_a_feed_that_gets_slower_for_good_keeps_its_distance_since_the_stream_may_too(broadcast):
    at = matched_at_100(broadcast).play(steady(101, 220, late_by=3))

    assert dict(at.wait(260).seconds_on_stream())[220] == pytest.approx(253, abs=0.2)


def test_match_pressed_again_on_a_slower_feed_makes_nothing_that_waits_leave_sooner(broadcast):
    """The stream stays 30 s behind, and the feed comes 4 s later from second 101 on."""
    at = matched_at_100(broadcast).play(steady(101, 165, late_by=4)).wait(169)
    assert at.server.match_clock(clock(140)) == done()
    at.play(steady(166, 220, late_by=4)).wait(260)

    assert at.server.settings.delay_s == 30
    assert min(moment - (s + 30) for s, moment in at.seconds_on_stream() if s > 80) > -0.05


@pytest.mark.parametrize(
    ("before", "after"),
    [([*steady(0, 30), *steady(31, 100, late_by=4)], []), (steady(0, 100, late_by=4), steady(105, 109))],
)
def test_the_delay_of_a_slow_feed_is_long_enough_for_the_next_match(broadcast, before, after):
    """Whether the feed was quicker before Match or only after it."""
    at = broadcast(delay_s=60).play(before).wait(104)
    assert at.server.match_clock(clock(75)) == done()
    at.play(after)
    at.server.reset(None)
    first = len(at.to_overlay)
    at.play(steady(110, 200)).wait(240)
    next_match = [(m["t_s"] - GAME_S, moment) for moment, m in at.to_overlay[first:] if m["type"] == "tick"]

    assert next_match and all(moment >= s + 30 - 0.05 for s, moment in next_match)


def test_the_same_match_opened_again_keeps_its_delay(broadcast):
    at = broadcast(delay_s=60).play(steady(0, 100, late_by=4)).wait(104)
    assert at.server.match_clock(clock(75)) == done()
    delay_s = at.server.settings.delay_s
    at.play(steady(105, 109)).server.reset(None, same_match=True)

    assert at.server.settings.delay_s == delay_s


def test_a_feed_that_was_slow_at_match_is_live_again_after_a_stall(broadcast):
    at = broadcast(delay_s=60).play(steady(0, 100, late_by=7)).wait(107)
    assert at.server.match_clock(clock(78)) == done()
    at.play([*steady(108, 150), *((s, s, 163) for s in range(151, 164)), *steady(164, 300)])

    assert at.feed()["state"] == "live"
    assert min(moment - (s + 30) for s, moment in at.seconds_on_stream() if s > 80) > -0.05
    assert at.server.match_clock(clock(271)) == done()


def test_seconds_that_came_late_before_match_stay_before_the_next_ones(broadcast):
    at = matched_at_100(broadcast, late_by=3).play(steady(101, 150, late_by=3)).wait(200)
    seconds = [s for s, _ in at.seconds_on_stream()]

    assert seconds == sorted(seconds)


def test_a_feed_lost_after_match_ends_the_match_after_its_last_second(broadcast):
    slow = broadcast(delay_s=60).play(steady(0, 100, late_by=3)).wait(103)
    assert slow.server.match_clock(clock(74)) == done()
    slow.play(steady(104, 120)).publish({"type": "end", "error": "live feed lost"})
    slow.wait(200)

    assert [m["type"] for _, m in slow.to_overlay if m["type"] in ("tick", "end")][-2:] == ["tick", "end"]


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

    assert [moment for moment, m in at.to_overlay if m["type"] == "swing"] == [pytest.approx(119, abs=0.2)]


# The stream is ahead of the feed


def test_a_stream_ahead_of_the_feed_gets_no_delay_and_is_told_so(broadcast):
    at = broadcast(delay_s=30).play(steady(0, 100))

    assert at.server.match_clock(clock(112)) == done(ahead_s=11)
    assert at.server.settings.delay_s == 0


def test_a_second_that_is_about_to_come_is_no_stream_ahead(broadcast):
    """The feed sends its seconds in bursts: 2 s without one are not 2 s behind the stream."""
    at = broadcast(delay_s=30).play(steady(0, 100)).wait(103)

    assert at.server.match_clock(clock(102)) == done()
    assert at.server.settings.delay_s == 2


# Refused, and the delay stays as it was


def is_refused(at, value: object, error: str) -> None:
    before = at.server.settings.delay_s
    assert at.server.match_clock(value) == refused(error)
    assert at.server.settings.delay_s == before == at.server.delay.delay_s


@pytest.mark.parametrize(
    "value",
    ["", "12", "1234", "12:3", "12:60", "-1:30", "nan", "1e3", "12:34.5", "a:bc", None, 754, ["12:34"], "١٢:34"],
)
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
    assert at.server.settings.delay_s == 21


def test_a_second_the_feed_missed_is_refused(broadcast):
    at = broadcast(delay_s=30).play([*steady(10, 50), *steady(60, 100)])

    for second in (5, 55):  # before the match was opened, and in a gap
        is_refused(at, clock(second), MISSING)


@pytest.mark.parametrize("typed", [50, 1400])
def test_a_delay_over_600_s_is_refused(broadcast, typed):
    is_refused(broadcast(delay_s=30).play(steady(0, 700)), clock(typed), TOO_FAR)


# A pause: right for a second before or after it, refused for one the pause made longer


PAUSE = [
    *steady(0, 100),
    ("pause", 100.5, 100.5),
    *(("data", s, s) for s in range(101, 140)),
    ("go", 140, 140),
    *((s, s + 40, s + 40) for s in range(101, 161)),
]


def test_a_second_before_the_pause_is_right_while_the_game_is_paused(broadcast):
    at = broadcast(delay_s=30).play([row for row in PAUSE if row[2] <= 110])

    assert at.server.match_clock(clock(90)) == done()
    assert at.server.settings.delay_s == 21


def test_a_second_to_come_is_refused_while_the_game_is_paused(broadcast):
    is_refused(broadcast(delay_s=30).play([row for row in PAUSE if row[2] <= 110]), clock(101), PAUSED)


def test_after_the_pause_only_the_second_it_made_longer_is_refused(broadcast):
    """The stream shows it for the whole pause, so the moment of the press says nothing."""
    at = broadcast(delay_s=30).play([row for row in PAUSE if row[2] <= 160])

    is_refused(at, clock(101), MISSING)
    for second, delay_s in ((110, 11), (100, 61)):
        assert at.server.match_clock(clock(second)) == done()
        assert at.server.settings.delay_s == delay_s


def test_the_second_after_one_that_came_during_the_pause_is_the_long_one(broadcast):
    rows = [
        *steady(0, 100),
        ("pause", 100.5, 100.5),
        (101, 101, 101),
        ("go", 140, 140),
        *((s, s + 39, s + 39) for s in range(102, 120)),
    ]
    at = broadcast(delay_s=30).play(rows)

    is_refused(at, clock(102), MISSING)
    assert at.server.match_clock(clock(103)) == done()


def test_a_second_from_before_the_tick_rate_is_known_is_refused_and_disturbs_no_other(broadcast):
    at = broadcast(delay_s=30)
    at.publish({"type": "tick", "t_s": GAME_S, "p_team0": 0.6, "odds": ""})
    is_refused(at, clock(0), MISSING)
    at.play([(s, s + 5000, s) for s in range(1, 21)])

    is_refused(at, clock(0), MISSING)
    assert at.server.match_clock(clock(10)) == done()
    assert at.server.settings.delay_s == 11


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
        await start.send("match_clock", value="3:19")
        reply = await start.until(of("clock_matched"))
        assert reply == done() and not other.of("clock_matched")
        shown = [
            (await page.until(of("settings", delay_s=page.of("settings")[-1]["delay_s"])))["delay_s"]
            for page in (start, other, panel)
        ]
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
