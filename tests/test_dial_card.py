"""What a card says: its header, who had the buff, its picture and its two rows."""

import subprocess
from pathlib import Path

import pytest

from deadlock_winprob.delivery import StreamSettings, load_stream_settings
from deadlock_winprob.icons import ICONS
from dial_fixtures import START_S, message, mid_boss

ASSETS = Path(__file__).parent.parent / "frontend" / "assets"


def card(*args, **kwargs) -> dict:
    return message(*args, **kwargs)["card"]


# Takes the Lead


@pytest.mark.parametrize(("before", "after", "team"), [(0.787, 0.378, 1), (0.445, 0.66, 0)])
def test_a_lead_card_names_the_team_and_always_says_takes(before, after, team):
    made = card(before, after, lead=True)

    assert (made["cause"], made["header"], made["header_team"], made["team"]) == ("Takes the lead", "Takes the Lead", team, team)


def test_in_a_list_the_words_say_it_is_the_win_probability():
    made = card(0.787, 0.378, lead=True)

    assert made["lines"] == ["Buff Enjoyers 21% → 62%", "Buff Enjoyers takes the lead in win probability"]
    # The viewer lists a card by its header; this one is never shown alone.
    app = (ASSETS.parent / "viewer" / "app.js").read_text()
    assert "listTitle(card, teamNames())" in app and "card.header}, " not in app and 'node("span", card.header)' not in app


# Who had the buff


def test_one_team_with_every_rejuvenator_had_the_buff():
    made = card(0.572, 0.901, trigger="Rejuv push", team=1, mid_bosses=[mid_boss([0, 3], claimed_by=1)])

    assert made["header"] == "Rejuvenator Buff Recap"
    assert made["credit"] == {"team": 1, "text": "had the buff", "pickups": None}


@pytest.mark.parametrize(("pickups", "last"), [([2, 1], 1), ([2, 1], 0), ([1, 2], 0), ([1, 1], 1)])
def test_a_split_buff_gives_the_count_and_no_team(pickups, last):
    made = card(0.231, 0.672, trigger="Rejuv push", team=last, mid_bosses=[mid_boss(pickups, claimed_by=last)])

    assert made["credit"] == {"team": None, "text": "Rejuvenators", "pickups": pickups}


def test_the_recap_counts_its_own_mid_boss_not_an_earlier_one():
    bosses = [mid_boss([0, 3], claimed_by=1, killed_s=START_S - 500), mid_boss([2, 1], claimed_by=1)]

    assert card(0.231, 0.672, trigger="Rejuv push", team=1, mid_bosses=bosses)["credit"]["pickups"] == [2, 1]


def test_a_rift_card_says_who_took_it():
    rift = {"appeared_s": START_S - 30, "secured_s": START_S + 2, "secured_by": 0, "souls": [2800, 0]}
    made = card(0.50, 0.58, trigger="Rift", team=0, rifts=[rift])

    assert (made["header"], made["credit"]) == ("Unstable Rift", {"team": 0, "text": "took the rift", "pickups": None})


@pytest.mark.parametrize("kwargs", [{"taken": {"walkers_0": 1}}, {"lead": True}, {"trigger": "End of lanes"}])
def test_other_cards_credit_nobody(kwargs):
    assert card(0.40, 0.62, **kwargs)["credit"] is None


@pytest.mark.parametrize(
    ("killed_by", "pickups", "claimed_by", "header"),
    [
        (0, [1, 2], 1, "Mid Boss Stolen"),
        (0, [2, 1], 1, "Mid Boss Down"),  # the last pickup was the other team's, the killers had more
        (0, [1, 1], 1, "Mid Boss Down"),
        (1, [0, 3], 1, "Mid Boss Down"),
    ],
)
def test_a_mid_boss_is_stolen_only_if_the_other_team_picked_up_more(killed_by, pickups, claimed_by, header):
    bosses = [mid_boss(pickups, killed_by, claimed_by, killed_s=START_S)]
    made = card(0.60, 0.45 if claimed_by else 0.75, {f"mid_boss_claims_{claimed_by}": 1}, trigger="Mid Boss", team=claimed_by, mid_bosses=bosses)

    assert (made["header"], made["icon"], made["stolen"]) == (header, header, header == "Mid Boss Stolen")


# The picture: a Shrine and a Patron are the ones of the team that lost them


@pytest.mark.parametrize(("feature", "word"), [("shrines", "Shrine Down"), ("patrons", "Down")])
@pytest.mark.parametrize(("taker", "side"), [(0, "Archmother"), (1, "Hidden King")])
def test_a_shrine_or_patron_card_shows_the_one_that_fell(feature, word, taker, side):
    before = 0.60 if taker == 0 else 0.40
    made = card(before, 0.80 if taker == 0 else 0.20, {f"{feature}_{taker}": 1})

    assert (made["team"], made["icon"]) == (taker, f"{side} {word}")


@pytest.mark.parametrize("team", [0, 1])
@pytest.mark.parametrize(
    ("took", "lost", "header"), [(2, 0, "2 Shrines Down"), (1, 1, "Shrine Down"), (2, 1, "2 Shrines Down"), (1, 2, "Shrine Down")]
)
def test_a_shrine_card_counts_and_shows_only_what_the_gaining_team_took(team, took, lost, header):
    taken = {f"shrines_{team}": took, f"shrines_{1 - team}": lost}
    made = card(0.40 if team == 0 else 0.60, 0.70 if team == 0 else 0.30, taken)

    assert (made["team"], made["cause"], made["header"]) == (team, "Shrine", header)
    assert made["icon"] == ("Archmother" if team == 0 else "Hidden King") + " Shrine Down"


@pytest.mark.parametrize(("taker", "side"), [(0, "Archmother"), (1, "Hidden King")])
@pytest.mark.parametrize("shrines", [1, 2])
@pytest.mark.parametrize("walkers", [0, 1])
def test_a_patron_that_falls_with_shrines_names_the_card(taker, side, shrines, walkers):
    taken = {f"shrines_{taker}": shrines, f"patrons_{taker}": 1, f"walkers_{taker}": walkers}
    made = card(0.60 if taker == 0 else 0.40, 0.90 if taker == 0 else 0.10, taken)

    assert (made["team"], made["cause"], made["header"], made["icon"]) == (taker, "Patron", "Patron Down", f"{side} Down")


@pytest.mark.parametrize(("taker", "side"), [(0, "Archmother"), (1, "Hidden King")])
@pytest.mark.parametrize("also", [{"walkers": 1}, {"barrack_bosses": 1}, {"barrack_bosses": 4}, {"mid_boss_claims": 1}, {"walkers": 1, "mid_boss_claims": 1}, {}])
def test_a_patron_always_names_the_card(taker, side, also):
    # The Shrines can fall in an earlier fight, and at 20:00 a Walker is worth more than the Patron's first phase.
    taken = {f"{feature}_{taker}": n for feature, n in {"patrons": 1, **also}.items()}
    made = card(0.60 if taker == 0 else 0.40, 0.90 if taker == 0 else 0.10, taken, start_s=1200)

    assert (made["team"], made["cause"], made["header"], made["icon"]) == (taker, "Patron", "Patron Down", f"{side} Down")


@pytest.mark.parametrize("stolen", [False, True])
@pytest.mark.parametrize(("taker", "side"), [(0, "Archmother"), (1, "Hidden King")])
def test_a_patron_that_falls_with_a_mid_boss_names_its_card(taker, side, stolen):
    boss = mid_boss([3, 0] if taker == 0 else [0, 3], killed_by=1 - taker if stolen else taker, claimed_by=taker, killed_s=START_S)
    taken = {f"patrons_{taker}": 1, f"mid_boss_claims_{taker}": 1}
    made = card(0.55 if taker == 0 else 0.45, 0.85 if taker == 0 else 0.15, taken, trigger="Mid Boss", team=taker, mid_bosses=[boss])

    assert (made["header"], made["icon"], made["stolen"], made["rejuvs"]) == ("Patron Down", f"{side} Down", False, None)


@pytest.mark.parametrize("team", [0, 1])
def test_a_patron_the_gaining_team_lost_does_not_name_its_card(team):
    taken = {f"shrines_{team}": 2, f"patrons_{1 - team}": 1}
    made = card(0.40 if team == 0 else 0.60, 0.70 if team == 0 else 0.30, taken)

    assert (made["team"], made["header"]) == (team, "2 Shrines Down")


def test_every_picture_ships_with_the_repo_with_its_owner_and_nothing_else_is_left():
    icons = load_stream_settings().icons
    listed = subprocess.run(["git", "ls-files", "frontend/assets"], cwd=ASSETS.parents[1], capture_output=True, text=True, check=True)
    tracked = {Path(file).name for file in listed.stdout.splitlines()}
    readme = (ASSETS / "README.md").read_text()

    assert set(icons.values()) <= tracked
    assert "Team Fight" not in icons and "Soul Lead" not in icons
    assert {"team_fight.svg", "souls.svg"}.isdisjoint(tracked | set(ICONS))
    assert icons["Archmother Shrine Down"] != icons["Hidden King Shrine Down"]
    for file in tracked - {"README.md"}:
        assert file in readme, file


def test_no_picture_is_larger_than_512_pixels():
    from PIL import Image

    for file in set(load_stream_settings().icons.values()):
        if not file.endswith(".svg"):
            with Image.open(ASSETS / file) as picture:
                assert max(picture.size) <= 512, file


# The two rows


def test_the_rows_are_the_kills_then_the_souls_of_the_swing_itself():
    assert card(0.787, 0.378, lead=True)["rows"] == [{"label": "Kills", "text": ["2", "4"]}, {"label": "Souls", "text": ["+9.6k", "+10.4k"]}]


@pytest.mark.parametrize("trigger", ["Mid Boss", "Rejuv push", "Rift", None])
def test_no_card_has_another_row(trigger):
    taken = {"walkers_0": 1, "shrines_0": 2, "mid_boss_claims_0": 1}
    made = card(0.40, 0.70, taken, trigger=trigger, team=0, mid_bosses=[mid_boss([3, 0], killed_s=START_S)])

    assert [r["label"] for r in made["rows"]] == ["Kills", "Souls"]
    assert len(made["stats"]) >= 2  # the viewer's list keeps its own, with the objectives and Rejuvs


def test_end_of_lanes_has_the_totals_since_the_start_without_a_plus():
    made = card(0.80, 0.80, trigger="End of lanes", team=0)

    assert made["rows"] == [{"label": "Kills", "text": ["32", "39"]}, {"label": "Souls", "text": ["259.6k", "250.4k"]}]


def test_no_kills_row_at_zero_and_no_row_with_unknown_numbers():
    taken = {"walkers_0": 1}

    assert [r["label"] for r in card(0.40, 0.55, taken, kills=(0, 0))["rows"]] == ["Souls"]
    assert [r["label"] for r in card(0.40, 0.55, taken, kills=(0, 1))["rows"]] == ["Kills", "Souls"]
    assert card(0.40, 0.55, taken, totals=False)["rows"] == []


def test_a_team_that_lost_souls_reads_zero():
    assert card(0.40, 0.55, {"walkers_0": 1}, souls=(5000, -300))["rows"][1]["text"] == ["+5.0k", "+0"]


# Position


def test_the_card_goes_12_px_from_the_right_and_ends_at_639_by_default():
    for settings in (load_stream_settings(), StreamSettings()):
        assert (settings.card_side, settings.card_edge_px, 1080 - settings.card_bottom_px) == ("right", 12, 639)


@pytest.mark.parametrize("line", ['card_side = "top"', "card_edge_px = -1", "card_bottom_px = 1080"])
def test_a_position_off_the_screen_is_refused(tmp_path, line):
    file = tmp_path / "stream.toml"
    file.write_text(line)

    with pytest.raises(ValueError, match=line.split(" ")[0]):
        load_stream_settings(file)
