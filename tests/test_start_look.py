"""The start page, the notice about the sides and the test card, in a real browser."""

from functools import cache
from pathlib import Path

import pytest

from deadlock_winprob.live_events import NOT_SENT
from deadlock_winprob.start import TEST_CARD
from dial_fixtures import NAMES, settings
from pages import needs_browser, play
from test_dial_page import SCENES as CARDS
from test_panel_page import GAME, NOW_S, SPLIT, rejuv, scene, swing, tick
from test_start_pages import ID, MATCH, OPEN, WALKER, YES, click

pytestmark = needs_browser
START_LOOK = (Path(__file__).parent / "start_look.js").read_text()
LONG = ["Wandering Night Watchmen", "Interdimensional Rejects"]  # 24 letters, the longest name there can be
WIDTHS = (640, 1000, 1101, 1440, 1920)
SWAPPED = "The sides look swapped. 6 of the players on Sapphire last played for Leviathan."
OVERLAY_LINK = "http://127.0.0.1:{port}/overlay.html"

TEAMS = {
    "type": "teams",
    "teams": {"Leviathan": "leviathan.webp", "Buff Enjoyers": "buff_enjoyers.png", "Cloud9": "cloud9.webp"},
    "error": "",
}
READY = {"type": "status", "overlays": 1, "spectates_left": 6, "test_card": False, "feed": "live"}
NONE = {**MATCH, "match_id": None, "state": "none", "night_shift": "", "viewer_port": 8780}
LIVE = {**MATCH, "night_shift": "On: 11 of 12 players known", "viewer_port": 8780}
SAMPLE = {**NONE, "match_id": 157337251, "state": "sample"}
SIDES = {"type": "sides", "text": SWAPPED}
FORGOTTEN = "Are these the right teams? 5 of the players on Sapphire last played for Leviathan."
WRONG = {"type": "sides", "text": FORGOTTEN, "wrong_teams": True}
PUBLIC = {"type": "public", "error": "", "matches": [
    {"match_id": 158000007, "mode": "Ranked", "minutes": 22, "teams": [["Dynamo", "Seven"], ["Vyper", "Abrams"]]},
    {"match_id": 158000008, "mode": "Unranked", "minutes": 4, "teams": [["Haze"], ["<b>Lash</b>"]]},
]}  # fmt: skip
NIGHT_SHIFT_ONLY = "Night Shift games are private and never listed here"
ASK = {"type": "ask", "ask": "delay", "text": "The stream is still 40 s behind."}
PICTURE = """
    const chosen = new DataTransfer();
    chosen.items.add(new File([%s], "new.svg", {type: "image/svg+xml"}));
    document.getElementById("team-logo").files = chosen.files;
    document.getElementById("team-logo").dispatchEvent(new Event("change", {bubbles: true}));
"""
SVG = '\'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>\''
CLIPBOARD = (
    "Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {writeText: async (text) => { %s }}})"
)


def write(field, value):
    """Type a value in a field and leave it."""
    return f"{{ const e = document.getElementById('{field}'); e.value = '{value}'; for (const t of ['input', 'change']) e.dispatchEvent(new Event(t, {{bubbles: true}})); }}"


def pick(field, text):
    return f"{{ const e = document.getElementById('{field}'); e.selectedIndex = [...e.options].findIndex((o) => o.text === '{text}'); e.dispatchEvent(new Event('change', {{bubbles: true}})); }}"


def page(*steps, match=NONE, size=(1440, 900), **changes):
    """Steps are the JavaScript to run, or the messages to send, one after the other."""
    steps = [
        {"run": s} if isinstance(s, str) else {"messages": s} if isinstance(s, list) else s for s in steps or ([],)
    ]
    one = scene(
        TEAMS, match, READY, page="start.html", steps=[{"at": 1 + i, **step} for i, step in enumerate(steps)], **changes
    )
    return {**one, "look": START_LOOK, "size": list(size)}


FEED_LATE = "The feed is late. Try again once it is back."


def matched(ahead_s=0, error=""):
    return {"type": "clock_matched", "error": error, "ahead_s": ahead_s}


SCENES = {
    **{f"idle at {width}": page(size=(width, 900), team_names=LONG) for width in WIDTHS},
    **{f"live at {width}": page([SIDES], click("next-teams"), match=LIVE, size=(width, 900), team_names=LONG) for width in WIDTHS},
    "no count": page([{**READY, "spectates_left": None}]),
    "idle": page([], [{**READY, "overlays": 0, "spectates_left": 1}], [{**READY, "overlays": 2, "spectates_left": 0}]),
    "live": page([{"type": "clock", "t_s": 42}], [SIDES], click("swap-sides"), click("keep-sides"), [{**SIDES, "text": ""}], match=LIVE),
    "late": page(
        [{"type": "clock", "t_s": 1642}, {**READY, "feed": "late"}], [READY], [{**READY, "feed": "paused"}],
        [{**READY, "feed": "late"}, {**LIVE, "state": "ended"}], match=LIVE,
    ),
    "not sent yet": page([{**READY, "feed": "waiting"}, {**LIVE, "why": f"{NOT_SENT}, trying again by itself"}], [READY, LIVE]),
    "opening": page([{**NONE, "opening": 158000001}]),
    "no viewer": page([{**LIVE, "viewer": False}]),
    "ended": page([{**LIVE, "state": "ended"}]),
    "lost": page([{**LIVE, "state": "lost", "error": "The feed did not come back. No connection to Valve."}], click("again")),
    "trying": page([{**LIVE, "why": "No connection to Valve, trying again by itself"}]),
    "saved badly": page([{**settings(), "warning": "Set the delay before going on air."}, {**LIVE, "warnings": ["Not saved."]}]),
    "restored": page(mode="manual", display="odds", delay_s=45, overlay_rejuv=True),
    "ids": page(*(step for text in ("", "abc", "12.5", "-4", "0") for step in (write("match", text), click("open"))), write("match", " 158000001 "), click("open")),
    "enter": page(*({"run": f"document.getElementById('match').value = '158000001'; document.getElementById('{field}')?.focus()", "enter": field} for field in ("match", "delay", "night-shift"))),
    "enter in the team form": page(pick("team0", "Add a team"), {"run": write("team-name", "Zed"), "enter": "team-name"}),
    "delay": page(write("delay", "60"), write("delay", "601"), write("delay", ""), write("delay", "0")),
    "match the clock": page(
        write("stream-clock", " 12:34 ") + ";" + click("match-now"), [matched(error=FEED_LATE)], click("match-now"),
        [settings(delay_s=12), matched()], match=LIVE,
    ),
    "ahead of the feed": page([settings(delay_s=0), matched(ahead_s=12)], [settings(delay_s=0)], [settings(delay_s=3)], match=LIVE),
    "ahead, then another match": page([matched(ahead_s=12)], [{**LIVE, "match_id": 158000002}], match=LIVE),
    "refused, then another match": page([matched(error=FEED_LATE)], [{**LIVE, "match_id": 158000002}], match=LIVE),
    "teams": page(pick("team1", "Cloud9"), click("swap")),
    "typed names": page(team_names=["Guests", "Cloud9"]),
    "next teams": page(click("next-teams"), pick("next0", "Cloud9"), click("next-swap"), ID + ";" + click("open"), match=LIVE),
    "wrong teams": page([WRONG], click("keep-sides"), [{**WRONG, "text": "", "wrong_teams": False}], [SIDES], match=LIVE),
    "a cut with a notice": page([SIDES], "overlaySocket.onclose()", {"at": 5}, [{**SIDES, "text": ""}, LIVE], match=LIVE),
    "opening the next match": page(
        click("next-teams"), pick("next0", "Cloud9"), [{**LIVE, "opening": 158000002}],
        [{"type": "clock", "t_s": 900}, {**LIVE, "match_id": 158000002}, settings(team_names=["Cloud9", NAMES[1]])], match=LIVE,
    ),
    "switch off": page(click("night-shift") + ";" + click("night-shift"), [{**LIVE, "night_shift": "Off", "night_shift_on": False}], write("match", "158000002"), click("open")),
    "a form open at stop": page(
        click("next-teams"), pick("next1", "Add a team"), [NONE], write("team-name", "New Team"), click("save-team"),
        [{**TEAMS, "teams": {**TEAMS["teams"], "New Team": ""}}], match=LIVE,
    ),
    "a finished match": page(ID, [LIVE], [{**LIVE, "state": "ended"}], click("open"), [NONE]),
    "stopped to open it again": page(ID, [LIVE], [NONE], click("open")),
    "next teams, then stop": page(
        click("next-teams"), pick("next1", "Cloud9"), YES + ";" + click("stop"), [ASK], [settings(team_names=[NAMES[0], "Cloud9"]), NONE], ID + ";" + click("open"),
        match={**LIVE, "state": "ended"},
    ),
    "next teams, then the next match": page(click("next-teams"), pick("next0", "Cloud9"), [{**LIVE, "match_id": 158000002}, settings(team_names=["Cloud9", NAMES[1]])], ID + ";" + click("open"), match=LIVE),
    "add a team": page(
        pick("team1", "Add a team"), write("team-name", "New Team") + PICTURE % SVG, click("save-team"),
        [{**TEAMS, "teams": {**TEAMS["teams"], "New Team": "team-1.svg"}}],
    ),
    "add a team for the next match": page(
        click("next-teams"), pick("next1", "Add a team"), write("team-name", "New Team"), click("save-team"),
        [{**TEAMS, "teams": {**TEAMS["teams"], "New Team": ""}}], ID + ";" + click("open"), match=LIVE,
    ),
    "a team refused": page(pick("team1", "Add a team"), write("team-name", "New Team"), click("save-team"), [{**TEAMS, "error": "disk full"}], click("cancel-team")),
    "another page adds a team": page(
        pick("team1", "Add a team"), click("save-team") + ";" + write("team-name", "New Team"),
        [{**TEAMS, "teams": {**TEAMS["teams"], "New Team": ""}}], [{**TEAMS, "error": "disk full"}],
    ),
    "a large logo": page(pick("team1", "Add a team"), write("team-name", "New Team") + PICTURE % "'x'.repeat(2000001)", click("save-team")),
    "a team without a name": page(pick("team1", "Add a team"), click("save-team")),
    "change or remove a team": page(pick("team1", "Add a team"), write("team-name", "Cloud9"), click("remove-team")),
    "copy": page(CLIPBOARD % "window.copied = text", click("copy")),
    "copy refused": page(CLIPBOARD % "throw new Error('no')", click("copy")),
    "test card": page(click("test-card"), [{**READY, "test_card": True}], click("test-card")),
    "sample": page(click("sample"), [SAMPLE], click("stop")),
    "refused": page([{"type": "refused", "text": "Not while a match is open."}]),
    "public": page(click("public"), [PUBLIC], "document.querySelector('#public-matches button').click()"),
    "public, none": page(click("public"), [{**PUBLIC, "matches": [], "error": "The list could not be read."}]),
    "typing": page(
        "document.getElementById('match').focus(); document.getElementById('match').value = '1580'; window.kept = document.getElementById('team0')",
        [{"type": "clock", "t_s": 1}, {**READY, "spectates_left": 5}, NONE, settings(delay_s=3)],
    ),
    "typing the delay": page("document.getElementById('delay').focus(); document.getElementById('delay').value = '4'", [settings(delay_s=3)]),
    "a name that looks like a page": page(team_names=["<b>Bold</b>", "Cloud9"]),
    "cut off": page("overlaySocket.onclose()", {"at": 5}, [READY, NONE]),
}  # fmt: skip


@cache
def played():
    return dict(zip(SCENES, play(list(SCENES.values()))))


def views(name):
    return played()[name]


def sent(name):
    return views(name)[-1]["sent"]


@pytest.mark.parametrize("name", [f"{state} at {width}" for state in ("idle", "live") for width in WIDTHS])
def test_the_page_fits_its_window_and_no_text_is_under_12_px(name):
    seen = views(name)[-1]

    assert seen["width"][0] <= seen["width"][1]
    assert seen["small"] == [] and seen["cut"] == []


def test_the_page_says_what_is_ready_before_a_match():
    ready, last_one, none_left = views("idle")

    assert "next match" in ready["page"].lower()
    assert "Uses 1 new match, 6 left this hour." in ready["page"] and "The overlay is open in 1 place" in ready["page"]
    assert {"leviathan.webp", "buff_enjoyers.png"} <= set(ready["logos"])
    assert "1 left this hour" in last_one["page"] and "The overlay is open in 0 places" in last_one["page"]
    assert "0 left this hour" in none_left["page"] and "The overlay is open in 2 places" in none_left["page"]
    assert not none_left["controls"]["open"]["disabled"]  # a match somebody already watches costs nothing
    assert {"open", "match", "night-shift", "delay", "copy", "test-card", "sample", "public", "swap"} <= set(
        ready["controls"]
    )
    assert not {"stop", "again", "swap-sides", "keep-sides", "next-teams"} & set(ready["controls"])


def test_the_cards_are_mentioned_only_when_they_are_not_as_usual():
    assert "Cards" not in views("idle")[0]["page"] and "Cards wait for a click" in views("restored")[0]["page"]


def test_a_count_that_cannot_be_read_is_left_out():
    [seen] = views("no count")

    assert "Uses 1 new match." in seen["page"] and "null" not in seen["page"]


def test_a_live_match_shows_its_clock_the_switch_and_the_way_to_the_other_pages():
    clock, *_ = views("live")

    assert "0:42" in clock["page"] and "158000001" in clock["page"] and "11 of 12 players known" in clock["page"]
    assert clock["controls"]["panel"]["href"].endswith("/panel.html")
    assert clock["controls"]["viewer"]["href"].endswith(":8780/")
    assert (
        clock["controls"]["night-shift"]["disabled"]
        and clock["controls"]["test-card"]["disabled"]
        and clock["controls"]["sample"]["disabled"]
    )
    assert "stop" in clock["controls"] and clock["controls"]["open"]["text"] == "Switch"


def test_a_viewer_that_stopped_has_no_link():
    [seen] = views("no viewer")

    assert "viewer" not in seen["controls"] and "The viewer is not running" in seen["page"]


def test_the_notice_about_the_sides_offers_both_answers_and_leaves_once_settled():
    before, told, _, _, settled = views("live")

    assert SWAPPED not in before["page"] and SWAPPED in told["page"] and SWAPPED not in settled["page"]
    assert sent("live") == [{"cmd": "swap_sides"}, {"cmd": "keep_sides"}]


def test_teams_left_from_the_last_match_can_only_be_kept_or_picked():
    told, _, settled, swapped = views("wrong teams")

    assert FORGOTTEN in told["page"] and "keep-sides" in told["controls"] and "swap-sides" not in told["controls"]
    assert sent("wrong teams") == [{"cmd": "keep_sides"}]
    assert "keep-sides" not in settled["controls"] and "swap-sides" in swapped["controls"]


def test_a_match_that_opens_locks_what_cannot_change_and_can_be_stopped():
    [seen] = views("opening")

    assert "opening 158000001" in seen["page"].lower() and "stop" in seen["controls"]
    assert all(seen["controls"][name]["disabled"] for name in ("night-shift", "test-card", "sample"))


def test_a_match_that_ended_was_lost_or_is_trying_says_so():
    [ended] = views("ended")
    lost, _ = views("lost")
    [trying] = views("trying")

    assert "the match is over" in ended["page"].lower() and "again" not in ended["controls"]
    assert "The feed did not come back. No connection to Valve." in lost["page"] and "again" in lost["controls"]
    assert sent("lost") == [{"cmd": "again", "confirmed": []}]
    assert "No connection to Valve, trying again by itself" in trying["page"] and "again" not in trying["controls"]


def test_what_was_not_saved_and_what_came_back_after_a_restart_are_said():
    [badly] = views("saved badly")
    [restored] = views("restored")

    assert "Set the delay before going on air." in badly["page"] and "Not saved." in badly["page"]
    assert restored["controls"]["delay"]["value"] == "45"
    assert all(text in restored["page"] for text in ("Cards wait for a click", "odds line", "Rejuv buff on overlay"))


def test_only_a_whole_number_above_0_is_sent_as_a_match_id():
    *_, valid = views("ids")

    assert valid["sent"] == [OPEN]
    assert "Type the match id" in views("ids")[1]["page"] and "Type the match id" not in valid["page"]


def test_enter_in_a_field_opens_no_match_and_saves_no_team():
    assert not [m for m in sent("enter") if m["cmd"] == "open"]
    assert sent("enter in the team form") == []


def test_the_delay_is_sent_only_from_0_to_600():
    _, over, empty, _ = views("delay")

    assert sent("delay") == [{"cmd": "delay", "value": 60}, {"cmd": "delay", "value": 0}]
    assert (
        "from 0 to 600" in over["page"]
        and "from 0 to 600" in empty["page"]
        and "from 0 to 600" not in views("delay")[-1]["page"]
    )


def test_the_delay_says_what_it_counts_from_and_how_to_find_it_during_a_match():
    before, live = views("idle")[0], views("live")[0]

    assert "Behind Valve's feed, not the game." in before["page"] and "match-now" not in before["controls"]
    assert "Type a time, press Match when the stream shows it." in live["page"]
    assert {"stream-clock", "match-now", "delay"} <= set(live["controls"])
    for state in ("ended", "lost", "opening"):
        assert "stream-clock" not in views(state)[0]["controls"]


def test_a_late_feed_is_not_called_live():
    late, back, paused, over = [view["page"] for view in views("late")]

    assert "LATE" in late and "LIVE" not in late and "27:22" in late
    assert "LIVE" in back and "PAUSED" in paused
    assert "THE MATCH IS OVER" in over and "LATE" not in over


def test_a_match_that_is_not_sent_yet_is_not_called_live():
    waiting, started = [view["page"] for view in views("not sent yet")]

    assert "WAITING FOR THE GAME" in waiting and "LIVE" not in waiting and NOT_SENT in waiting
    assert "LIVE" in started and "WAITING" not in started and NOT_SENT not in started


def test_match_sends_the_typed_clock_and_keeps_it_until_it_worked():
    pressed, late, _, done = views("match the clock")

    assert pressed["sent"] == [{"cmd": "match_clock", "value": "12:34"}] and len(done["sent"]) == 2
    assert FEED_LATE in late["page"] and "12:34" in late["controls"]["stream-clock"]["value"]
    assert FEED_LATE not in done["page"] and done["controls"]["stream-clock"]["value"] == ""
    assert done["controls"]["delay"]["value"] == "12" and "ahead of the feed" not in done["page"]


def test_a_stream_ahead_of_the_feed_is_told_until_the_delay_or_the_match_changes():
    said, other_setting, new_delay = views("ahead of the feed")

    for seen in (said, other_setting, views("ahead, then another match")[0]):
        assert "The stream is 12 s ahead of the feed: cards come late." in seen["page"]
        assert "Type a time" not in seen["page"]  # one line at a time
    assert "Type a time" in new_delay["page"]
    assert "ahead" not in new_delay["page"] and "ahead" not in views("ahead, then another match")[1]["page"]
    assert FEED_LATE not in views("refused, then another match")[1]["page"]


def test_a_team_is_picked_from_the_list_and_the_sides_swapped():
    first, _ = views("teams")

    assert first["options"]["team0"] == ["Buff Enjoyers", "Cloud9", "Leviathan", "Add a team"]
    assert sent("teams") == [{"cmd": "pick_team", "value": {"side": 1, "name": "Cloud9"}}, {"cmd": "swap_sides"}]


def test_a_name_typed_on_the_panel_shows_although_it_is_not_in_the_list():
    [seen] = views("typed names")

    assert "GUESTS" in seen["page"].upper() and seen["options"]["team0"][0] == "Guests"


def test_the_teams_of_the_next_match_go_with_switch_and_not_before():
    _, picked, swapped, _ = views("next teams")

    assert picked["sent"] == swapped["sent"] == []
    assert "On stream once you press Switch" in picked["page"]
    assert sent("next teams") == [{**OPEN, "teams": ["Buff Enjoyers", "Cloud9"]}]


def test_a_page_that_comes_back_drops_the_notice_that_was_settled():
    told, *_, back = views("a cut with a notice")

    assert SWAPPED in told["page"] and SWAPPED not in back["page"] and "swap-sides" not in back["controls"]


def test_the_next_teams_are_locked_once_they_were_sent():
    _, _, opening, there = views("opening the next match")

    assert all(opening["controls"][name]["disabled"] for name in ("next0", "next1", "next-swap"))
    assert "next0" not in there["controls"] and not there["controls"]["next-teams"]["disabled"]
    assert there["controls"]["team0"]["value"] == "Cloud9" and "15:00" not in there["page"]


def test_the_switch_shows_what_the_match_was_opened_with():
    _, live, *_ = views("switch off")

    assert not live["controls"]["night-shift"]["checked"]
    assert sent("switch off") == [{**OPEN, "match_id": 158000002, "night_shift": False}]


def test_a_team_added_for_a_match_that_was_stopped_is_picked_at_once():
    assert sent("a form open at stop")[1:] == [{"cmd": "pick_team", "value": {"side": 1, "name": "New Team"}}]


def test_switch_does_not_open_the_finished_match_again():
    _, _, _, clicked, after = views("a finished match")

    assert clicked["sent"] == [] and "Type the match id" in clicked["page"]
    assert after["controls"]["match"]["value"] == ""


def test_a_live_match_that_was_stopped_can_be_opened_again():
    assert sent("stopped to open it again") == [OPEN]


def test_the_picks_for_the_next_match_go_with_stop_too():
    """Nothing is on stream then. The next match airs with them."""
    *_, stopped, opened = views("next teams, then stop")
    stop = {"cmd": "stop", "teams": [NAMES[0], "Cloud9"], "confirmed": []}

    assert opened["sent"] == [stop, {**stop, "confirmed": ["delay"]}, OPEN]
    assert stopped["controls"]["team1"]["value"] == "Cloud9"


def test_the_picks_for_the_next_match_are_used_once():
    assert sent("next teams, then the next match") == [OPEN]


def test_a_new_team_shows_its_picture_and_is_picked_once_it_is_saved():
    form, filled, saved, listed = views("add a team")

    assert {"team-name", "team-logo", "save-team", "cancel-team"} <= set(
        form["controls"]
    ) and "remove-team" not in form["controls"]
    assert len(filled["logos"]) == len(form["logos"]) + 1  # a preview
    [add] = saved["sent"]
    assert (add["cmd"], add["value"]["name"], add["value"]["file"]) == ("add_team", "New Team", "new.svg") and add[
        "value"
    ]["data"]
    assert listed["sent"][1:] == [{"cmd": "pick_team", "value": {"side": 1, "name": "New Team"}}]
    assert "team-name" not in listed["controls"]


def test_a_team_added_for_the_next_match_waits_for_it():
    assert sent("add a team for the next match") == [
        {"cmd": "add_team", "value": {"name": "New Team"}},
        {**OPEN, "teams": [NAMES[0], "New Team"]},
    ]


def test_a_team_that_was_not_saved_says_why_and_keeps_the_form():
    _, _, _, refused, cancelled = views("a team refused")

    assert "disk full" in refused["page"] and refused["controls"]["team-name"]["value"] == "New Team"
    assert "team-name" not in cancelled["controls"] and "disk full" not in cancelled["page"]
    assert [m["cmd"] for m in cancelled["sent"]] == ["add_team"]
    assert "up to 2 MB" in views("a large logo")[-1]["page"] and sent("a large logo") == []
    assert "a team needs a name" in views("a team without a name")[-1]["page"] and sent("a team without a name") == []


def test_what_another_page_does_with_the_list_leaves_this_form_alone():
    *_, listed, failed = views("another page adds a team")

    assert failed["controls"]["team-name"]["value"] == "New Team" and "disk full" not in failed["page"]
    assert "New Team" in listed["options"]["team0"] and sent("another page adds a team") == []


def test_a_registered_name_in_the_form_changes_that_team_or_removes_it():
    _, typed, _ = views("change or remove a team")

    assert "cloud9.webp" in typed["logos"] and "remove-team" in typed["controls"]
    assert sent("change or remove a team") == [{"cmd": "remove_team", "value": "Cloud9"}]


def test_the_overlay_link_is_copied_and_can_be_dragged_into_obs():
    ready, copied = views("copy")
    link = ready["controls"]["copy"]["href"]

    assert (
        copied["copied"].endswith("/overlay.html")
        and copied["copied"].startswith("http://localhost:")
        and "Copied" in copied["page"]
    )
    assert link.startswith(copied["copied"] + "?")
    assert {"layer-name=Win%20probability", "layer-width=1920", "layer-height=1080"} == set(
        link.split("?")[1].split("&")
    )
    assert "/overlay.html" in views("copy refused")[-1]["page"]  # to copy by hand


def test_the_test_card_button_shows_and_hides():
    _, showing, _ = views("test card")

    assert "hide" in showing["controls"]["test-card"]["text"].lower()
    assert sent("test card") == [{"cmd": "test_card", "value": True}, {"cmd": "test_card", "value": False}]


def test_the_recorded_match_is_started_and_stopped_and_never_called_live():
    _, playing, _ = views("sample")

    assert "live" not in playing["page"].lower() and "157337251" not in playing["page"]
    assert not playing["controls"]["open"]["disabled"]
    assert playing["controls"]["open"]["text"] == "Open the match"
    assert sent("sample") == [{"cmd": "sample"}, {"cmd": "stop", "confirmed": []}]
    assert "Not while a match is open." in views("refused")[-1]["page"]


def test_use_only_fills_in_the_id():
    _, listed, used = views("public")

    assert [line.split(" Use")[0] for line in listed["public"]] == [
        "Ranked 22 min in Dynamo, Seven Vyper, Abrams",
        "Unranked 4 min in Haze <b>Lash</b>",
    ]
    assert NIGHT_SHIFT_ONLY in listed["page"]
    assert used["controls"]["match"]["value"] == "158000007" and used["sent"] == [{"cmd": "public"}]
    assert "The list could not be read." in views("public, none")[-1]["page"]


def test_news_from_the_server_does_not_disturb_what_is_being_typed():
    _, after = views("typing")

    assert after["controls"]["match"]["value"] == "1580" and after["focus"] == "match" and after["kept"]
    assert views("typing the delay")[-1]["controls"]["delay"]["value"] == "4"


def test_a_team_name_is_never_read_as_a_page():
    assert "<B>BOLD</B>" in views("a name that looks like a page")[0]["page"].upper()


def test_a_page_without_its_program_says_so_until_it_is_back():
    cut, _, back = views("cut off")

    assert "not running" in cut["page"] and "not running" not in back["page"]


# The panel


PANEL = {
    "sides": scene(*GAME, {"type": "sides", "text": SWAPPED}, steps=[
        {"at": 1}, {"at": 2, "run": click("swap-sides")}, {"at": 3, "run": click("keep-sides")},
        {"at": 4, "messages": [{"type": "sides", "text": ""}]}, {"at": 5, "messages": [{"type": "sides", "text": SWAPPED}]}, {"at": 6, "messages": [{"type": "reset"}]},
    ]),
    "wrong teams": scene(*GAME, WRONG, steps=[{"at": 1}, {"at": 2, "messages": [{**WRONG, "text": "", "wrong_teams": False}]}, {"at": 3, "messages": [SIDES]}]),
    "teams": scene(*GAME, TEAMS, steps=[{"at": 1, "run": "document.getElementById('teams').open = true"}, {"at": 2, "run": click("swap")}]),
}  # fmt: skip


@cache
def on_panel():
    return dict(zip(PANEL, play(list(PANEL.values()))))


def test_the_panel_has_the_notice_too():
    told, _, answered, settled, again, following = on_panel()["sides"]

    assert SWAPPED in told["page"] and answered["sent"] == [{"cmd": "swap_sides"}, {"cmd": "keep_sides"}]
    assert SWAPPED not in settled["page"] and SWAPPED in again["page"] and SWAPPED not in following["page"]


def test_the_panel_offers_only_keep_when_the_teams_are_wrong():
    told, settled, swapped = [seen["page"] for seen in on_panel()["wrong teams"]]

    assert FORGOTTEN + " Keep" in told and "Swap sides" not in told
    assert "Keep" not in settled and SWAPPED + " Swap sides Keep" in swapped


def test_the_panel_keeps_the_picks_and_swap_and_leaves_the_list_to_the_start_page():
    opened, swapped = on_panel()["teams"]

    assert (
        "Swap sides" in opened["page"]
        and "add team" not in opened["page"].lower()
        and "remove" not in opened["page"].lower()
    )
    assert swapped["sent"] == [{"cmd": "swap_sides"}]


# The overlay

ON = {"type": "test_card", "card": TEST_CARD}
OFF = {"type": "test_card", "card": None}
REAL = swing("walker", 0.322, 0.562, WALKER)
MARKED = {"test": True}

OVERLAY = {
    "test card": scene(
        ON,
        page="overlay.html",
        steps=[{"at": 2}, {"at": 59}, {"at": 60, "messages": [OFF]}, {"at": 62, "messages": [REAL]}],
    ),
    "test card, then cut off": scene(
        ON,
        page="overlay.html",
        steps=[{"at": 2, "run": "overlaySocket.onclose()"}, {"at": 5}, {"at": 6, "messages": [REAL]}],
    ),
    "test card and a card": scene(ON, page="overlay.html", steps=[{"at": 2, "messages": [REAL]}, {"at": 5}]),
    "odds display": scene(ON, page="overlay.html", display="odds"),
    "sample": scene(
        {**REAL, **MARKED}, page="overlay.html", steps=[{"at": 2}, {"at": 12, "messages": [{**REAL, "id": "next"}]}]
    ),
    "sample line": scene(
        {**tick(NOW_S, 0.9), **MARKED},
        {**rejuv(NOW_S, SPLIT, [1, 2]), **MARKED},
        page="overlay.html",
        display="odds",
        overlay_rejuv=True,
    ),
    "real line": scene(
        tick(NOW_S, 0.9), rejuv(NOW_S, SPLIT, [1, 2]), page="overlay.html", display="odds", overlay_rejuv=True
    ),
    "left": scene(ON, page="overlay.html", card_side="left", card_edge_px=30),
}


@cache
def on_overlay():
    return dict(zip(OVERLAY, play(list(OVERLAY.values()))))


def test_the_test_card_says_test_and_stays_until_it_is_hidden():
    shown, later, hidden, real = on_overlay()["test card"]

    assert "TEST" in shown["card"]["text"] and "TEST" in later["card"]["text"]
    assert hidden["card"] is None
    assert real["card"] and "TEST" not in real["card"]["text"]


def test_a_test_card_leaves_with_its_program_and_real_cards_show_again():
    *_, real = on_overlay()["test card, then cut off"]

    assert real["card"] and "TEST" not in real["card"]["text"]


def test_no_card_takes_the_place_of_the_test_card():
    assert all("TEST" in seen["card"]["text"] for seen in on_overlay()["test card and a card"])


def test_the_test_card_shows_also_when_the_overlay_has_the_odds_line():
    assert "TEST" in on_overlay()["odds display"][0]["card"]["text"]


def test_everything_of_the_recorded_match_says_test_and_nothing_real_does():
    marked, real = on_overlay()["sample"]

    assert "TEST" in marked["card"]["text"] and "TEST" not in real["card"]["text"]
    assert (
        on_overlay()["sample line"][0]["page"].count("TEST") == 2 and "TEST" not in on_overlay()["real line"][0]["page"]
    )


def test_the_test_card_takes_all_the_room_a_card_can_take():
    """Its place is right only if every other card fits in it. With names of two lines, the most a team name can take."""
    names = {"team_names": LONG}
    cards = [
        {**one, "settings": settings(**names), "at": [2.5], "frame_ms": None, "shot": False}
        for one in CARDS.values()
        if "steps" not in one
    ]
    [test], *others = play([{**cards[0], "messages": [ON]}, *cards])

    top = min(view["card"]["top"] for [view] in others if view["shown"])
    assert test["card"]["top"] <= top
    assert {(view["card"]["right"], view["card"]["bottom"]) for [view] in others if view["shown"]} == {
        (test["card"]["right"], test["card"]["bottom"])
    }


def test_the_test_card_stands_where_the_settings_put_the_cards():
    [left] = on_overlay()["left"]

    assert left["card"]["box"]["left"] == 30
