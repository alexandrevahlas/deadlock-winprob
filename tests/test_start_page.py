"""What the start page can do, over its real WebSocket.

Besides open, again and stop, the start page sends {"cmd", "value"}, as the panel does:
- delay, pick_team, add_team, remove_team: the panel's own commands;
- swap_sides and keep_sides, on the panel too;
- test_card: true or false; sample: play the recorded match; public: ask for the public matches.
It gets, besides the settings and the match:
- {"type": "teams", ...}, as the panel does;
- {"type": "status", "overlays", "spectates_left", "test_card", "feed"}, when one of them changes;
- {"type": "clock", "t_s"}: the game time of the match on stream;
- {"type": "public", "matches": [{"match_id", "mode", "minutes", "teams"}], "error"}, for the page that asked;
- {"type": "refused", "text"}: why a click did nothing, for the page that clicked.
The match message has "night_shift", what the Night Shift switch really does, and "viewer_port". Its state is
"sample" while the recorded match plays. The panel gets {"type": "sides", "text", "wrong_teams"} too: the sides
look swapped, or with wrong_teams other teams play than those picked; "" once that is settled. Open and stop
take {"teams"}, those picked for the next match. The match message has "night_shift_on" too, where the switch
was when the match was opened, null without one. The overlay gets {"type": "test_card", "card"}, null to hide it. Every message of
the recorded match has "test": true.
"""

import asyncio
import base64
import json
import threading
import time
from types import SimpleNamespace

import pytest
from dial_fixtures import message
from live_fixtures import end
from test_match_mode import with_mode
from test_start import (
    FIRST,
    SECOND,
    Broadcasts,
    Feed,
    card,
    evening,
    files,
    long_match,
    match_is,
    night_shift_feed,
    short_match,
    tick_at,
)
from viewer_feed import match_feed

from deadlock_winprob import start as start_module
from deadlock_winprob.live_events import GaveUp
from deadlock_winprob.pregame import night_shift_ratings
from deadlock_winprob.spectates import log_spectate
from deadlock_winprob.start import Match, Start

assert files  # the fixture, used by name
SAMPLE = 157337251
LOGO = base64.b64encode(b"logo").decode()
RANKED = {"match_id": FIRST, "match_mode_parsed": "Ranked"}


def of(kind, **wanted):
    return lambda m: m["type"] == kind and all(m.get(key) == value for key, value in wanted.items())


class Nothing(Broadcasts):
    """No match can open, and nothing may be asked of the network."""

    def __init__(self):
        super().__init__({})

    def __call__(self, url):
        raise AssertionError(f"asked for {url}")


def no_docker():
    raise AssertionError("Docker is not needed")


# Teams


def test_the_start_page_has_the_team_list_and_shares_it_with_the_panel(files, tmp_path, monkeypatch):
    monkeypatch.setattr(start_module, "ASSETS", tmp_path / "assets")

    async def play(desk):
        start, panel = await desk.page("start"), await desk.page("panel")
        assert set((await start.until(of("teams")))["teams"]) == {"Leviathan", "Cloud9"}
        await start.send("add_team", value={"name": "New Team", "file": "Their logo.PNG", "data": LOGO})
        for page in (start, panel):
            assert (await page.until(lambda m: m["type"] == "teams" and "New Team" in m["teams"]))["teams"][
                "New Team"
            ].startswith("team-")
        await start.send("pick_team", value={"side": 1, "name": "New Team"})
        for page in (start, panel):
            picked = await page.until(lambda m: m["type"] == "settings" and m["team_names"][1] == "New Team")
            assert picked["team_logos"][1].startswith("team-")
        places = [(page, len(page.seen)) for page in (start, panel)]
        await start.send("remove_team", value="New Team")
        for page, after in places:
            await page.until(lambda m: m["type"] == "teams" and "New Team" not in m["teams"], after)

    evening(files, Nothing(), play)


def test_a_team_that_cannot_be_added_says_why_on_the_start_page(files):
    async def play(desk):
        start = await desk.page("start")
        await start.send("add_team", value={"name": "New Team", "file": "logo.gif", "data": LOGO})
        refused = await start.until(lambda m: m["type"] == "teams" and m["error"])
        assert "must be one of" in refused["error"] and "New Team" not in refused["teams"]

    evening(files, Nothing(), play)


@pytest.mark.parametrize("name", ["start", "panel"])
def test_swap_sides_moves_the_names_with_their_logos_at_once(files, tmp_path, name):
    """Also a logo that only the config file knows."""
    files.stream_config = tmp_path / "stream.toml"
    files.stream_config.write_text(
        'team_names = ["Leviathan", "Guests"]\nteam_logos = ["leviathan.webp", "guests.png"]\n'
    )
    api = Broadcasts({FIRST: long_match()})

    async def play(desk):
        start, overlay, page = await desk.page("start"), await desk.page("overlay"), await desk.page(name)
        await desk.open(start, FIRST)
        await overlay.until(tick_at(199))
        await page.send("swap_sides")
        swapped = await overlay.until(lambda m: m["type"] == "settings" and m["team_names"] == ["Guests", "Leviathan"])
        assert swapped["team_logos"] == ["guests.png", "leviathan.webp"]
        assert start.of("match")[-1]["state"] == "live" and not overlay.of("reset")

    evening(files, api, play)


# The delay, the overlay pages and the new matches left


def test_the_delay_is_set_on_the_start_page_from_0_to_600(files):
    async def play(desk):
        start, panel = await desk.page("start"), await desk.page("panel")
        for value in (601, -1, 600):
            await start.send("delay", value=value)
        for page in (start, panel):
            await page.until(of("settings", delay_s=600))
        assert {m["delay_s"] for m in start.of("settings")} == {0, 600}

    evening(files, Nothing(), play)


def test_the_start_page_counts_the_pages_that_show_the_overlay(files):
    async def play(desk):
        start = await desk.page("start")
        assert (await start.until(of("status")))["overlays"] == 0
        first, _ = await desk.page("overlay"), await desk.page("overlay")
        await start.until(of("status", overlays=2))
        await first.ws.close()
        await start.until(of("status", overlays=1))
        assert (await (await desk.page("start")).until(of("status")))["overlays"] == 1
        after = len(start.seen)
        await asyncio.sleep(1)
        assert start.seen[after:] == []  # only a change is sent

    evening(files, Nothing(), play)


def test_the_start_page_knows_how_many_new_matches_are_left(files):
    """The count is shared with `winprob watch`, and an hour later a match counts no more."""
    log_spectate(1, time.time() - 3596, files.spectate_log)
    api = Broadcasts({FIRST: short_match()})

    async def play(desk):
        start = await desk.page("start")
        assert (await start.until(of("status")))["spectates_left"] == 5
        await start.until(of("status", spectates_left=6))
        after = len(start.seen)
        await desk.open(start, FIRST)
        await start.until(of("status", spectates_left=5), after)
        log_spectate(2, time.time(), files.spectate_log)  # `winprob watch`, in another program
        await start.until(of("status", spectates_left=4))

    evening(files, api, play)


@pytest.mark.parametrize("damage", ["7\n", '{"match_id": 1', "\x00"], ids=["a number", "half a line", "no text"])
def test_a_damaged_count_of_the_new_matches_does_not_stop_the_program(files, damage):
    files.spectate_log.write_text(damage)

    async def play(desk):
        start = await desk.page("start")
        assert "spectates_left" in await start.until(of("status"))
        await desk.page("overlay")
        await start.until(of("status", overlays=1))

    evening(files, Nothing(), play)


def test_the_start_page_has_the_game_clock_and_the_address_of_the_viewer(files):
    api = Broadcasts({FIRST: short_match()})

    async def play(desk):
        start = await desk.page("start")
        await desk.open(start, FIRST)
        await start.until(lambda m: m["type"] == "clock" and m["t_s"] >= 19)
        assert start.of("match")[-1]["viewer_port"] == desk.viewer_port

    evening(files, api, play)


# Night Shift game: what really happens


@pytest.mark.parametrize(
    ("known", "active", "fields", "says"),
    [
        (12, [], {}, "On: 12 of 12 players known"),
        (11, [], {}, "On: 11 of 12 players known"),
        (6, [], {}, "On: 6 of 12 players known"),
        (5, [], {}, "Off: only 5 players known"),
        (3, [], {}, "Off: only 3 players known"),
        (12, [], {"night_shift": False}, "Off"),
        (12, [RANKED], {}, "Off: public match"),
        (12, None, {}, "Off: the public match list could not be checked"),
        (None, [], {}, "Off: no past results yet"),
        ("damaged", [], {}, "Off: the past results cannot be read"),
    ],
)
def test_the_page_says_what_the_night_shift_switch_really_does(files, known, active, fields, says):
    if known is None:
        files.ratings.unlink()
    elif known == "damaged":
        files.ratings.write_text("{")
    else:
        saved = json.loads(files.ratings.read_text())
        files.ratings.write_text(json.dumps({**saved, "players": dict(list(saved["players"].items())[:known])}))
    api = Broadcasts({FIRST: night_shift_feed()})
    api.active = active

    async def play(desk):
        start, panel = await desk.page("start"), await desk.page("panel")
        await desk.open(start, FIRST, **fields)
        await panel.until(tick_at(50))
        await start.until(lambda m: m["type"] == "clock" and m["t_s"] >= 50)
        assert start.of("match")[-1]["night_shift"] == says
        assert any(m.get("pregame") for m in panel.of("tick")) == says.startswith("On")
        assert (await (await desk.page("start")).until(of("match")))["night_shift"] == says

    evening(files, api, play)


@pytest.mark.parametrize(
    ("mode", "at", "says"),
    [(4, 0, "Off: public match"), (4, 30, "Off: public match"), (2, 0, "On: 12 of 12 players known")],
)
def test_the_page_says_that_the_feed_calls_the_match_public(files, mode, at, says):
    """Also when the feed says so after its players were counted."""
    api = Broadcasts({FIRST: Feed(*with_mode(list(match_feed(seconds=60))[:-1], mode, at))})
    api.active = []

    async def play(desk):
        start = await desk.page("start")
        await desk.open(start, FIRST)
        await start.until(lambda m: m["type"] == "clock" and m["t_s"] >= 50)
        assert start.of("match")[-1]["night_shift"] == says
        if mode == 4 and at == 0:
            assert not [m for m in start.of("match") if m["night_shift"].startswith("On")]
        assert (await (await desk.page("start")).until(of("match")))["night_shift"] == says

    evening(files, api, play)


def test_a_page_opened_during_a_match_knows_where_the_switch_was(files, sample):
    """Not from the recorded match: that one has no switch."""
    api = Broadcasts({FIRST: long_match(), SECOND: long_match()})

    async def play(desk):
        start = await desk.page("start")
        assert (await start.until(of("match")))["night_shift_on"] is None
        await start.send("sample")
        assert (await start.until(of("match", state="sample")))["night_shift_on"] is None
        await desk.open(start, FIRST, night_shift=False)
        assert (await (await desk.page("start")).until(of("match")))["night_shift_on"] is False
        await desk.open(start, SECOND, confirmed=["live"])
        assert (await (await desk.page("start")).until(of("match")))["night_shift_on"] is True

    evening(files, api, play)


def test_the_odds_stay_on_when_few_players_are_back_after_a_cut(files):
    start = Start(files)
    start.server = SimpleNamespace(starts=set())
    start.match = Match(
        FIRST, True, None, set(), ratings=night_shift_ratings(FIRST, None, files.history, files.ratings)[0]
    )
    start.match.ratings.applied = True
    start.count_known(start.match, ((100, 101), (106,)))

    assert start.match.night_shift_says == "On: 3 of 3 players known"


def test_nothing_is_said_about_the_players_before_they_are_seen(files):
    api = Broadcasts({FIRST: Feed(), SECOND: Feed()})

    async def play(desk):
        start = await desk.page("start")
        await desk.open(start, FIRST)
        await asyncio.sleep(0.3)
        assert start.of("match")[-1]["night_shift"] == "Waiting for the players"

    evening(files, api, play)


# The sides look swapped


def results(files, *games):
    """The Night Shift results file: (the team of accounts 100 to 105, that of 106 to 111, and the accounts
    that did not play, replaced by strangers) for each game, oldest first."""

    def player(account, team, absent):
        return {"account_id": 900 + account if account in absent else account, "team": team, "hero_id": 1}

    pages = [
        {
            "match_id": 150000000 + day, "start_time": f"2026-12-{day:02d}T20:00:00+00:00", "winning_team": 0,
            "event_team_a": left, "event_team_b": right, "event_team_a_ingame_side": 0,
            "players": [player(100 + i, i // 6, absent) for i in range(12)],
        }
        for day, (left, right, absent) in enumerate(games, start=1)
    ]  # fmt: skip
    files.history.write_text(json.dumps([{"matches": pages}]))


NOBODY = ()
STRANGERS = (100, 101, 102, 103, 104, 106, 107, 108, 109, 110)
SWAPPED = "The sides look swapped. 6 of the players on Sapphire last played for Leviathan."


async def seen_whole(desk, feed_s=50):
    """Open the match on a start page and a panel, and wait until it played."""
    start, panel = await desk.page("start"), await desk.page("panel")
    await desk.open(start, FIRST, teams=["Leviathan", "Cloud9"])
    await panel.until(tick_at(feed_s))
    await start.until(lambda m: m["type"] == "clock" and m["t_s"] >= feed_s)
    return start, panel


def test_swapped_sides_are_told_on_both_pages_and_never_on_stream(files):
    results(files, ("Cloud9", "Leviathan", NOBODY))
    api = Broadcasts({FIRST: night_shift_feed()})

    async def play(desk):
        overlay = await desk.page("overlay")
        start, panel = await seen_whole(desk)
        for page in (start, panel, await desk.page("start"), await desk.page("panel")):
            await page.until(of("sides", text=SWAPPED))
        assert start.of("settings")[-1]["team_names"] == ["Leviathan", "Cloud9"]  # it never swaps by itself
        assert not overlay.of("sides")

    evening(files, api, play)


@pytest.mark.parametrize(
    "games",
    [
        [("Leviathan", "Cloud9", NOBODY)],
        [("Cloud9", "Leviathan", NOBODY), ("Leviathan", "Cloud9", NOBODY)],
        [("Cloud9", "Leviathan", STRANGERS)],
        [(None, None, NOBODY)],
        [],
        None,
        "damaged",
    ],
    ids=[
        "right",
        "right in the last game",
        "two known players",
        "no team names",
        "no games",
        "no results file",
        "damaged file",
    ],
)
def test_right_or_unsure_sides_say_nothing(files, games):
    if games == "damaged":
        files.history.write_text("{")
    elif games is not None:
        results(files, *games)
    api = Broadcasts({FIRST: night_shift_feed()})

    async def play(desk):
        start, panel = await seen_whole(desk)
        await asyncio.sleep(0.3)
        assert not [m for page in (start, panel) for m in page.of("sides") if m["text"]]

    evening(files, api, play)


@pytest.mark.parametrize(
    "games",
    [
        [("CLOUD9", "leviathan ", NOBODY)],
        [("Yfp", "Leviathan", NOBODY)],
        [("Cloud9", "Leviathan", NOBODY), ("Cloud9", None, NOBODY)],
    ],
    ids=["other capitals", "one team not in the results", "a name missing in the last game"],
)
def test_swapped_sides_are_seen_with_what_the_results_do_know(files, games):
    results(files, *games)
    api = Broadcasts({FIRST: night_shift_feed()})

    async def play(desk):
        start, _ = await seen_whole(desk)
        await start.until(of("sides", text=SWAPPED))

    evening(files, api, play)


@pytest.mark.parametrize("fields", [{"night_shift": False}, {}], ids=["switch off", "public list not read"])
def test_the_sides_are_checked_whatever_the_switch_does(files, fields):
    results(files, ("Cloud9", "Leviathan", NOBODY))
    api = Broadcasts({FIRST: night_shift_feed()})
    api.active = [] if fields else None

    async def play(desk):
        start = await desk.page("start")
        await desk.open(start, FIRST, teams=["Leviathan", "Cloud9"], **fields)
        await start.until(of("sides", text=SWAPPED))

    evening(files, api, play)


@pytest.mark.parametrize("name", ["start", "panel"])
def test_swap_settles_it(files, name):
    results(files, ("Cloud9", "Leviathan", NOBODY))
    api = Broadcasts({FIRST: night_shift_feed()})

    async def play(desk):
        pages = dict(zip(("start", "panel"), await seen_whole(desk)))
        for page in pages.values():
            await page.until(of("sides", text=SWAPPED))
        await pages[name].send("swap_sides")
        for page in pages.values():
            await page.until(of("sides", text=""), after=page.seen.index(page.of("sides")[-1]))
            assert page.of("settings")[-1]["team_names"] == ["Cloud9", "Leviathan"]

    evening(files, api, play)


@pytest.mark.parametrize("name", ["start", "panel"])
def test_keep_settles_it_for_every_page_until_the_teams_change(files, name):
    results(files, ("Cloud9", "Leviathan", NOBODY))
    api = Broadcasts({FIRST: night_shift_feed()})

    async def play(desk):
        pages = dict(zip(("start", "panel"), await seen_whole(desk)))
        for page in pages.values():
            await page.until(of("sides", text=SWAPPED))
        await pages[name].send("keep_sides")
        for page in pages.values():
            await page.until(of("sides", text=""), after=page.seen.index(page.of("sides")[-1]))
        late = await desk.page("start")
        await late.until(of("match"))
        await asyncio.sleep(0.3)
        assert not [m for m in late.of("sides") if m["text"]]
        assert late.of("settings")[-1]["team_names"] == ["Leviathan", "Cloud9"]
        await pages["start"].send("add_team", value={"name": "Yfp"})
        await pages["start"].send("pick_team", value={"side": 1, "name": "Yfp"})
        await late.until(of("sides", text=SWAPPED))

    evening(files, api, play)


def test_keep_counts_for_one_match(files):
    results(files, ("Cloud9", "Leviathan", NOBODY))
    api = Broadcasts({FIRST: night_shift_feed(), SECOND: night_shift_feed()})

    async def play(desk):
        start, panel = await seen_whole(desk)
        await panel.until(of("sides", text=SWAPPED))
        await panel.send("keep_sides")
        await panel.until(of("sides", text=""), after=panel.seen.index(panel.of("sides")[-1]))
        await desk.open(start, SECOND, confirmed=["live"])
        await panel.until(of("sides", text=SWAPPED), after=await panel.switched())

    evening(files, api, play)


def test_the_next_match_starts_without_the_notice_of_the_last_one(files):
    results(files, ("Cloud9", "Leviathan", NOBODY))
    api = Broadcasts({FIRST: night_shift_feed(), SECOND: Feed()})

    async def play(desk):
        start, panel = await seen_whole(desk)
        await panel.until(of("sides", text=SWAPPED))
        await desk.open(start, SECOND, confirmed=["live"])
        await panel.switched()
        for page in (start, panel):
            await page.until(of("sides", text=""))
        late = await desk.page("panel")
        await late.until(of("status"))
        assert not [m for m in late.of("sides") if m["text"]]

    evening(files, api, play)


# The teams were left as they were for the last match


FORGOTTEN = "Are these the right teams? %d of the players on %s last played for %s."
THREE_OF_EACH = (100, 101, 102, 106, 107, 108)


@pytest.mark.parametrize(
    ("games", "says"),
    [
        ([("Hydra Nation", "Yfp", (100,))], (6, "Sapphire", "Yfp")),
        ([("Hydra Nation", "Cloud9", (100, 101))], (4, "Amber", "Hydra Nation")),
        ([("Cloud9", " Yfp ", (100, 101, 102, 103))], (6, "Sapphire", "Yfp")),
    ],
    ids=["both teams", "one team, four players", "one team, and the other one moved"],
)
def test_teams_left_from_the_last_match_are_told_on_both_pages_and_never_on_stream(files, games, says):
    results(files, *games)
    api = Broadcasts({FIRST: night_shift_feed()})

    async def play(desk):
        overlay = await desk.page("overlay")
        start, panel = await seen_whole(desk)
        for page in (start, panel, await desk.page("start"), await desk.page("panel")):
            await page.until(of("sides", text=FORGOTTEN % says, wrong_teams=True))
        assert start.of("settings")[-1]["team_names"] == ["Leviathan", "Cloud9"]  # it changes nothing by itself
        assert not overlay.of("sides")

    evening(files, api, play)


@pytest.mark.parametrize(
    "games",
    [
        [("Hydra Nation", "Yfp", THREE_OF_EACH)],
        [("Leviathan", "Cloud9", NOBODY), ("Hydra Nation", "Yfp", (105, *range(106, 111)))],
    ],
    ids=["three players of a side", "both picked teams have a player here"],
)
def test_a_few_players_from_elsewhere_say_nothing_about_the_teams(files, games):
    results(files, *games)
    api = Broadcasts({FIRST: night_shift_feed()})

    async def play(desk):
        start, panel = await seen_whole(desk)
        await asyncio.sleep(0.3)
        assert not [m for page in (start, panel) for m in page.of("sides") if m["text"]]

    evening(files, api, play)


def test_swapped_sides_are_told_before_wrong_teams(files):
    """Leviathan is on the other side, and Yfp plays where nobody picked it."""
    results(files, ("Yfp", "Leviathan", NOBODY))
    api = Broadcasts({FIRST: night_shift_feed()})

    async def play(desk):
        start, _ = await seen_whole(desk)
        await start.until(of("sides", text=SWAPPED, wrong_teams=False))
        await start.send("swap_sides")
        await start.until(of("sides", text=FORGOTTEN % (6, "Amber", "Yfp"), wrong_teams=True))

    evening(files, api, play)


def test_a_page_that_comes_back_is_told_that_the_notice_was_settled(files):
    """It may still show the old one, with a button that would swap the right teams."""
    results(files, ("Cloud9", "Leviathan", NOBODY))
    api = Broadcasts({FIRST: night_shift_feed()})

    async def play(desk):
        _, panel = await seen_whole(desk)
        await panel.until(of("sides", text=SWAPPED))
        await panel.send("keep_sides")
        await panel.until(of("sides", text=""), after=panel.seen.index(panel.of("sides")[-1]))
        await (await desk.page("start")).until(of("sides", text=""))

    evening(files, api, play)


def test_the_players_of_the_last_match_say_nothing_about_the_next_one(files):
    results(files, ("Cloud9", "Leviathan", NOBODY))
    api = Broadcasts({FIRST: night_shift_feed(), SECOND: Feed()})

    async def play(desk):
        start, panel = await seen_whole(desk)
        await panel.until(of("sides", text=SWAPPED))
        await desk.open(start, SECOND, confirmed=["live"])
        place = await panel.switched()
        for name in ("Cloud9", "Leviathan"):
            await start.send("pick_team", value={"side": 0, "name": name})
            await panel.until(lambda m, name=name: m["type"] == "settings" and m["team_names"][0] == name, after=place)
        await asyncio.sleep(0.3)
        assert not [m for m in panel.of("sides", after=place) if m["text"]]

    evening(files, api, play)


def test_keep_holds_when_a_lost_match_is_tried_again(files):
    results(files, ("Cloud9", "Leviathan", NOBODY))
    feeds = iter([Feed(*list(match_feed(seconds=60))[:-1], GaveUp("no answer for 60 s")), night_shift_feed()])
    api = Broadcasts({FIRST: lambda: next(feeds)})

    async def play(desk):
        start, panel = await seen_whole(desk)
        await panel.until(of("sides", text=SWAPPED))
        await panel.send("keep_sides")
        await start.until(of("match", state="lost"))
        await start.send("again")
        place = await panel.switched()
        await panel.until(tick_at(50), after=place)
        await asyncio.sleep(0.3)
        assert not [m for m in panel.of("sides", after=place) if m["text"]]

    evening(files, api, play)


def test_a_logo_that_only_the_config_file_knows_moves_with_its_name_to_the_next_match(files, tmp_path):
    files.stream_config = tmp_path / "stream.toml"
    files.stream_config.write_text(
        'team_names = ["Leviathan", "Guests"]\nteam_logos = ["leviathan.webp", "guests.png"]\n'
    )
    api = Broadcasts({FIRST: long_match()})

    async def play(desk):
        start = await desk.page("start")
        await desk.open(start, FIRST, teams=["Guests", "Cloud9"])
        assert start.of("settings")[-1]["team_logos"] == ["guests.png", "cloud9.webp"]

    evening(files, api, play)


def test_picking_the_right_teams_or_keep_settles_it(files):
    results(files, ("Hydra Nation", "Yfp", NOBODY))
    api = Broadcasts({FIRST: night_shift_feed(), SECOND: night_shift_feed()})

    async def play(desk):
        start, panel = await seen_whole(desk)
        told = await panel.until(lambda m: m["type"] == "sides" and m["text"])
        assert told["wrong_teams"]
        await panel.send("keep_sides")
        for page in (start, panel):
            await page.until(of("sides", text=""), after=page.seen.index(page.of("sides")[-1]))
        await desk.open(start, SECOND, confirmed=["live"])
        place = await panel.switched()
        await panel.until(lambda m: m["type"] == "sides" and m["wrong_teams"], after=place)  # Keep counts for one match
        place = len(panel.seen)
        for side, name in enumerate(("Hydra Nation", "Yfp")):
            await start.send("add_team", value={"name": name})
            await start.send("pick_team", value={"side": side, "name": name})
        await panel.until(of("sides", text="", wrong_teams=False), after=place)

    evening(files, api, play)


# The teams picked for the next match


@pytest.mark.parametrize("over", [True, False], ids=["over", "live"])
def test_teams_picked_for_the_next_match_become_the_teams_at_stop(files, over):
    api = Broadcasts({FIRST: long_match(over=over), SECOND: long_match()})

    async def play(desk):
        start, overlay = await desk.page("start"), await desk.page("overlay")
        await desk.open(start, FIRST, teams=["Leviathan", "Cloud9"])
        await overlay.until(tick_at(199))
        await start.send("stop", teams=["Cloud9", " Yfp "])
        if not over:
            await start.until(of("ask"))
            assert start.of("settings")[-1]["team_names"] == ["Leviathan", "Cloud9"]  # the match is still on stream
            await start.send("stop", teams=["Cloud9", " Yfp "], confirmed=["live"])
        picked = await overlay.until(of("settings", team_names=["Cloud9", "Yfp"]))
        assert picked["team_logos"] == ["cloud9.webp", ""]
        assert overlay.seen.index(picked) > await overlay.switched()  # never on a card of the last match
        await desk.open(start, SECOND)
        assert start.of("settings")[-1]["team_names"] == ["Cloud9", "Yfp"]

    evening(files, api, play)


def test_stop_that_only_cancels_an_opening_match_leaves_the_teams_alone(files):
    go_on = threading.Event()
    held = iter([lambda: None, lambda: go_on.wait(10)])
    api = Broadcasts({FIRST: long_match(), SECOND: long_match()})

    async def play(desk):
        start = await desk.page("start")
        await desk.open(start, FIRST, teams=["Leviathan", "Cloud9"])
        await start.send("open", match_id=SECOND, teams=["Cloud9", "Yfp"], confirmed=["live"])
        await start.until(of("match", opening=SECOND))
        await start.send("stop", teams=["Cloud9", "Yfp"])
        await start.until(of("match", opening=None), after=start.seen.index(start.of("match")[-1]))
        go_on.set()
        await asyncio.sleep(0.3)
        assert start.of("match")[-1]["match_id"] == FIRST
        assert start.of("settings")[-1]["team_names"] == ["Leviathan", "Cloud9"]

    evening(files, api, play, start_server=lambda: next(held)())


# The test card


def shown(m):
    return m["type"] == "test_card" and m["card"] is not None


def hidden(m):
    return m["type"] == "test_card" and m["card"] is None


def test_the_test_card_ignores_the_delay_and_stays_until_hide(files):
    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        await start.send("delay", value=600)
        await start.send("test_card", value=True)
        await overlay.until(shown)
        await start.until(of("status", test_card=True))
        late = await desk.page("overlay")  # OBS opened after the click
        await late.until(shown)
        await start.send("test_card", value=False)
        for page in (overlay, late):
            await page.until(hidden)
        await start.until(of("status", test_card=False), after=start.seen.index(start.of("status")[-1]))
        assert not panel.of("test_card")

    evening(files, Nothing(), play, start_server=no_docker)


def test_the_test_card_leaves_after_60_s(files, monkeypatch):
    assert start_module.TEST_CARD_S == 60
    monkeypatch.setattr(start_module, "TEST_CARD_S", 0.8)

    async def play(desk):
        start, overlay = await desk.page("start"), await desk.page("overlay")
        began = time.monotonic()
        await start.send("test_card", value=True)
        await overlay.until(shown)
        await overlay.until(hidden)
        assert 0.75 <= time.monotonic() - began < 5  # the clock of Windows moves in steps of 16 ms
        await start.until(
            of("status", test_card=False), after=start.seen.index(await start.until(of("status", test_card=True)))
        )

    evening(files, Nothing(), play)


def test_a_test_card_shown_again_has_its_own_60_s(files, monkeypatch):
    monkeypatch.setattr(start_module, "TEST_CARD_S", 1)

    async def play(desk):
        start, overlay = await desk.page("start"), await desk.page("overlay")
        for on in (True, False):
            await start.send("test_card", value=on)
        await overlay.until(hidden)
        await asyncio.sleep(0.6)
        after = len(overlay.seen)
        monkeypatch.setattr(start_module, "TEST_CARD_S", 60)
        await start.send("test_card", value=True)
        await overlay.until(shown, after)
        await asyncio.sleep(0.7)  # the 60 s of the first one are over
        assert not [m for m in overlay.seen[after:] if hidden(m)]

    evening(files, Nothing(), play)


@pytest.mark.parametrize("cmd", ["test_card", "sample"])
@pytest.mark.parametrize("state", ["opening", "live", "ended"])
def test_no_test_while_a_match_is_open(files, sample, cmd, state):
    go_on = threading.Event()
    api = Broadcasts({FIRST: long_match(over=state == "ended")})

    async def play(desk):
        start, overlay = await desk.page("start"), await desk.page("overlay")
        if state == "opening":
            await start.send("open", match_id=FIRST)
            await start.until(lambda m: m["type"] == "match" and m["opening"] == FIRST)
        else:
            await desk.open(start, FIRST)
            await start.until(match_is(state))
            await overlay.until(tick_at(199))
        await start.send(cmd, value=True)
        assert "match" in (await start.until(of("refused")))["text"]
        go_on.set()
        await overlay.until(tick_at(199))
        assert not overlay.of("test_card") and not [m for m in overlay.seen if m.get("test")]
        assert start.of("match")[-1]["match_id"] == FIRST

    evening(files, api, play, start_server=(lambda: go_on.wait(10)) if state == "opening" else lambda: None)


def test_opening_a_match_hides_the_test_card_before_its_first_second(files):
    api = Broadcasts({FIRST: short_match()})

    async def play(desk):
        start, overlay = await desk.page("start"), await desk.page("overlay")
        await start.send("test_card", value=True)
        await overlay.until(shown)
        await desk.open(start, FIRST)
        await overlay.until(tick_at(19))
        kinds = [m["type"] for m in overlay.seen]
        assert kinds.index("tick") > overlay.seen.index(overlay.of("test_card")[-1])
        assert hidden(overlay.of("test_card")[-1])

    evening(files, api, play)


# The recorded match


@pytest.fixture
def sample(files):
    """24 s of a match with a card at 1:50 and one that is only for the panel."""
    first = {**message(0.322, 0.562, {"walkers_0": 1}, start_s=100), "id": "swing-110-fight", "t_s": 110}
    lines = [
        {"type": "match", "match_id": SAMPLE, "teams": ["", ""], "opened_at": 0, "state": "saved"},
        {"type": "roster", "players": []},
        *({"type": "tick", "t_s": t, "p_team0": 0.6, "odds": ""} for t in range(100, 111)),
        first,
        {**first, "id": "swing-110-shrine", "on_air": False, "held": "cooldown"},
        *({"type": "tick", "t_s": t, "p_team0": 0.7, "odds": ""} for t in range(111, 125)),
        {"type": "end", "winner": 1},
    ]
    files.samples.mkdir(exist_ok=True)
    (files.samples / f"{SAMPLE}.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))


def test_the_recorded_match_plays_8_times_as_fast_without_docker_network_or_new_match(files, sample):
    assert start_module.SAMPLE_SPEED == 8
    api = Nothing()

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        began = time.monotonic()
        await start.send("sample")
        assert (await start.until(match_is("sample")))["match_id"] == SAMPLE
        await overlay.until(tick_at(124))
        assert 3 <= time.monotonic() - began < 10  # its 24 s
        for page in (panel, overlay):
            assert (await page.until(card))["id"] == "swing-110-fight"
            assert all(m["test"] is True for kind in ("tick", "swing") for m in page.of(kind))
        assert len(panel.of("swing")) == 2 and len(overlay.of("swing")) == 1
        assert not [m for m in panel.of("status") if m["feed"]["state"] == "late"]
        await start.until(match_is("none"), after=start.seen.index(start.of("match")[-1]))

    evening(files, api, play, start_server=no_docker)

    assert api.spectated == 0 and not files.recordings.exists()


def test_closing_the_program_does_not_wait_for_the_recorded_match(files, sample):
    async def play(desk):
        await (await desk.page("start")).send("sample")
        await (await desk.page("overlay")).until(tick_at(101))
        return time.monotonic()

    closing_at = evening(files, Nothing(), play)

    assert time.monotonic() - closing_at < 3


def test_the_recorded_match_does_not_wait_for_the_delay_and_leaves_it_alone(files, sample):
    async def play(desk):
        start, overlay = await desk.page("start"), await desk.page("overlay")
        await start.send("delay", value=60)
        await start.send("sample")
        await overlay.until(card)
        assert start.of("settings")[-1]["delay_s"] == 60
        await start.send("delay", value=90)
        await start.until(of("settings", delay_s=90))
        await overlay.until(tick_at(124))

    evening(files, Nothing(), play)


def test_opening_a_match_ends_the_recorded_one_without_a_question(files, sample):
    api = Broadcasts({FIRST: short_match()})

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        await start.send("sample")
        await overlay.until(tick_at(105))
        await desk.open(start, FIRST)
        assert not start.of("ask")
        late = await desk.page("panel")
        for page in (panel, overlay, late):
            after = 0 if page is late else await page.switched()
            await page.until(tick_at(19), after)
        await asyncio.sleep(1)  # the recorded card would have come by now
        for page in (panel, overlay, late):
            assert not [m for m in page.seen[0 if page is late else await page.switched() :] if m.get("test")]

    evening(files, api, play)


def test_stop_ends_the_recorded_match_and_a_note_has_nowhere_to_go(files, sample, monkeypatch):
    monkeypatch.setattr(start_module, "SAMPLE_SPEED", 3)  # or it can be over before it is stopped

    async def play(desk):
        start, panel, overlay = await desk.page("start"), await desk.page("panel"), await desk.page("overlay")
        await start.send("sample")
        await overlay.until(tick_at(102))
        await panel.send("note", value={"kind": "text", "text": "hello"})
        assert "no live match" in (await panel.until(of("note")))["error"]
        await start.send("stop")
        await start.until(match_is("none"), after=start.seen.index(start.of("match")[-1]))
        after = await overlay.switched()
        await asyncio.sleep(1)
        assert not overlay.of("tick", after) and not start.of("ask")

    evening(files, Nothing(), play)


def test_a_match_that_did_not_open_leaves_the_recorded_one_playing(files, sample):
    api = Broadcasts({})

    async def play(desk):
        start, overlay = await desk.page("start"), await desk.page("overlay")
        await start.send("sample")
        await overlay.until(tick_at(101))
        await start.send("open", match_id=FIRST)
        await start.until(lambda m: m["type"] == "match" and "did not open" in m["error"])
        await overlay.until(card)

    evening(files, api, play)


def test_a_damaged_recorded_match_says_so(files, sample):
    (files.samples / f"{SAMPLE}.jsonl").write_text('{"type": "tick", "t_s"')

    async def play(desk):
        start = await desk.page("start")
        await start.send("sample")
        assert "cannot be read" in (await start.until(of("refused")))["text"]

    evening(files, Nothing(), play)


def test_a_computer_without_the_recorded_match_says_so(files):
    async def play(desk):
        start, other = await desk.page("start"), await desk.page("start")
        await start.send("sample")
        assert (await start.until(of("refused")))["text"]
        await asyncio.sleep(0.2)
        assert not other.of("refused")  # nobody clicked there

    evening(files, Nothing(), play)


# Public matches


def public(match_id, score, minutes=22, **more):
    players = [{"team": i % 2, "hero_id": 1 if i < 2 else 99} for i in range(12)]
    start = time.time() - 60 * minutes - 5
    return {
        "match_id": match_id,
        "match_score": score,
        "start_time": start,
        "game_mode": 1,
        "match_mode_parsed": "Ranked",
        "players": players,
        **more,
    }


def test_the_public_matches_are_listed_only_when_asked_and_take_no_new_match(files):
    api = Broadcasts({}, active=[public(1, 100), public(2, 300, minutes=4), public(3, 200, game_mode=4)])

    async def play(desk):
        start, other = await desk.page("start"), await desk.page("start")
        await start.until(of("status"))
        assert not start.of("public")
        await start.send("public")
        listed = await start.until(of("public"))
        assert [(m["match_id"], m["mode"], m["minutes"]) for m in listed["matches"]] == [
            (2, "Ranked", 4),
            (1, "Ranked", 22),
        ]
        assert listed["matches"][0]["teams"] == [["Infernus"] + ["hero 99"] * 5] * 2 and listed["error"] == ""
        assert not other.of("public")

    evening(files, api, play)

    assert api.spectated == 0


def test_a_public_list_that_cannot_be_read_says_so(files):
    api = Broadcasts({})
    api.active = None

    async def play(desk):
        start = await desk.page("start")
        await start.send("public")
        listed = await start.until(of("public"))
        assert listed["matches"] == [] and listed["error"]

    evening(files, api, play)


def test_a_slow_public_list_does_not_hold_the_stream(files):
    asked, go_on = threading.Event(), threading.Event()
    feed = short_match()

    class Slow(Broadcasts):
        def __call__(self, url):
            if self.opened and url.endswith("/matches/active"):
                asked.set()
                go_on.wait(10)
            return super().__call__(url)

    async def play(desk):
        start, overlay = await desk.page("start"), await desk.page("overlay")
        await desk.open(start, FIRST)
        await overlay.until(tick_at(19))
        await start.send("public")
        await asyncio.to_thread(asked.wait, 10)
        feed.send(end())
        await overlay.until(of("end"))
        assert not start.of("public")
        go_on.set()
        await start.until(of("public"))

    evening(files, Slow({FIRST: feed}), play)


# Clicks that must cost nothing


def test_nothing_but_open_takes_a_new_match(files, sample):
    api = Broadcasts({FIRST: short_match()})
    values = {
        "delay": 5, "pick_team": {"side": 0, "name": "Cloud9"}, "add_team": {"name": "New Team"}, "remove_team": "New Team",
        "swap_sides": None, "keep_sides": None, "test_card": True, "sample": None, "public": None, "again": None, "stop": None,
    }  # fmt: skip

    async def play(desk):
        start = await desk.page("start")
        for cmd, value in values.items():
            await start.send(cmd, value=value)
        await start.until(of("public"))
        await asyncio.sleep(0.3)

    evening(files, api, play)

    assert (api.spectated, api.opened) == (0, [])


@pytest.mark.parametrize(
    "text",
    ['{"cmd": "delay"}', '{"cmd": "delay", "value": "x"}', '{"cmd": "pick_team", "value": 3}', '{"cmd": "add_team"}', '{"cmd": "add_team", "value": {"name": ["x"]}}',
     '{"cmd": "remove_team", "value": {}}', '{"cmd": "test_card", "value": {}}', '{"cmd": "sample", "value": 3}', '{"cmd": []}', "[]", "7", "{"],
)  # fmt: skip
def test_a_malformed_command_leaves_the_page_connected(files, text):
    async def play(desk):
        start = await desk.page("start")
        await start.ws.send(text)
        await start.send("delay", value=7)
        await start.until(of("settings", delay_s=7))

    evening(files, Nothing(), play)


def test_what_belongs_to_the_panel_is_not_taken_from_the_start_page(files):
    """The start page shows no cards, so it cannot send one or change how they go out."""

    async def play(desk):
        start = await desk.page("start")
        for cmd, value in (("mode", "manual"), ("display", "odds"), ("overlay_rejuv", True)):
            await start.send(cmd, value=value)
        await start.send("delay", value=7)
        settings = await start.until(of("settings", delay_s=7))
        assert (settings["mode"], settings["display"], settings["overlay_rejuv"]) == ("auto", "cards", False)

    evening(files, Nothing(), play)
