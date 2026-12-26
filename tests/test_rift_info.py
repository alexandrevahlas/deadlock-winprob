"""Rift and Soul Urn information on runner rows: shown on stream, never a model input."""

from live_fixtures import hud_announcement, stream, team_msg
from swing_fixtures import fitted_model

from deadlock_winprob import live_runner
from deadlock_winprob.swings import detect_swings, load_config

MODEL = fitted_model()
RIFT_WARNING = "#Citadel_HUD_Koth_Warning"
URN_PICKUP, URN_RETURN, RIFT_SECURED = 1, 2, 3


def run(changes: dict) -> list[dict]:
    return [r for r in live_runner.run(stream(changes, until=300.0), MODEL) if "t_s" in r]


def test_a_rift_is_dated_from_its_announcement_to_the_team_that_secures_it():
    rows = run(
        {
            100.0: [hud_announcement(100.0, RIFT_WARNING)],
            155.5: [team_msg(155.5, RIFT_SECURED, 3, player=9, souls=1512)],
        }
    )
    by_s = {r["t_s"]: r for r in rows}

    assert by_s[99]["rifts"] == []
    assert by_s[120]["rifts"] == [{"appeared_s": 100, "secured_s": None, "secured_by": None, "souls": [0, 0]}]
    assert by_s[155]["rifts"] == [{"appeared_s": 100, "secured_s": 155, "secured_by": 1, "souls": [0, 1512]}]


def test_a_rift_secured_before_any_announcement_was_seen_has_no_start():
    rows = run({155.5: [team_msg(155.5, RIFT_SECURED, 2, souls=2814)]})

    assert rows[-1]["rifts"] == [{"appeared_s": None, "secured_s": 155, "secured_by": 0, "souls": [2814, 0]}]


def test_each_announcement_starts_a_new_rift():
    rows = run(
        {
            50.0: [hud_announcement(50.0, RIFT_WARNING)],
            80.0: [team_msg(80.0, RIFT_SECURED, 2, souls=1000)],
            200.0: [hud_announcement(200.0, RIFT_WARNING)],
            250.0: [team_msg(250.0, RIFT_SECURED, 3, souls=2000)],
        }
    )

    assert [(r["appeared_s"], r["secured_by"], r["souls"]) for r in rows[-1]["rifts"]] == [
        (50, 0, [1000, 0]),
        (200, 1, [0, 2000]),
    ]


def test_a_repeated_message_counts_once():
    secured = team_msg(155.5, RIFT_SECURED, 3, souls=1512)
    rows = run({100.0: [hud_announcement(100.0, RIFT_WARNING)], 155.5: [secured, secured]})

    assert rows[-1]["rifts"][0]["souls"] == [0, 1512]


def test_other_announcements_make_no_rift():
    rows = run({100.0: [hud_announcement(100.0, "#Citadel_HUD_CorruptedItemShopSpawn")]})

    assert rows[-1]["rifts"] == []


def test_rifts_and_urns_never_change_the_features():
    plain = run({})
    with_events = run(
        {
            100.0: [hud_announcement(100.0, RIFT_WARNING), team_msg(100.0, URN_PICKUP, 2, player=1)],
            155.5: [team_msg(155.5, RIFT_SECURED, 3, souls=1512)],
            200.0: [team_msg(200.0, URN_RETURN, 2, player=1, souls=994)],
        }
    )

    assert [(r["features"], r["p_team0"]) for r in with_events] == [(r["features"], r["p_team0"]) for r in plain]


def test_an_urn_taken_from_its_carrier_goes_to_the_team_that_returns_it():
    rows = run(
        {
            100.0: [team_msg(100.0, URN_PICKUP, 3, player=12)],
            130.0: [team_msg(130.0, URN_PICKUP, 2, player=1)],
            155.0: [team_msg(155.0, URN_RETURN, 2, player=1, souls=994)],
        }
    )
    by_s = {r["t_s"]: r for r in rows}

    assert by_s[120]["urns"] == [{"picked_s": 100, "team": 1, "returned_s": None, "souls": 0}]
    assert by_s[140]["urns"] == [{"picked_s": 100, "team": 0, "returned_s": None, "souls": 0}]
    assert by_s[155]["urns"] == [{"picked_s": 100, "team": 0, "returned_s": 155, "souls": 994}]


def test_an_urn_that_ran_out_of_time_was_returned_by_nobody():
    # Match 159751302: picked up at 22:28, gone 90 s later in a message without a player.
    rows = run(
        {100.0: [team_msg(100.0, URN_PICKUP, 2, player=1)], 190.0: [team_msg(190.0, URN_RETURN, 2, player=None)]}
    )

    assert rows[-1]["urns"] == [{"picked_s": 100, "team": None, "returned_s": 190, "souls": 0}]


def test_a_contested_rift_is_one_rift_credited_to_the_team_with_more_rift_souls():
    rows = run(
        {
            100.0: [hud_announcement(100.0, RIFT_WARNING)],
            155.0: [team_msg(155.0, RIFT_SECURED, 2, souls=900)],
            156.0: [team_msg(156.0, RIFT_SECURED, 3, souls=600)],
        }
    )

    assert rows[-1]["rifts"] == [{"appeared_s": 100, "secured_s": 155, "secured_by": 0, "souls": [900, 600]}]
    assert [(s.trigger, s.team) for s in detect_swings(rows, load_config()) if s.trigger == "Rift"] == [("Rift", 0)]


def test_a_rift_capture_without_souls_still_names_the_team_that_secured_it():
    rows = run({100.0: [hud_announcement(100.0, RIFT_WARNING)], 155.5: [team_msg(155.5, RIFT_SECURED, 3, souls=None)]})

    assert rows[-1]["rifts"][0]["secured_by"] == 1
    assert [s.team for s in detect_swings(rows, load_config()) if s.trigger == "Rift"] == [1]
