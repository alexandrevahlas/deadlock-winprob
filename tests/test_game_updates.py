from datetime import datetime

from match_fixtures import make_match

from deadlock_winprob.build_training_data import flat_row
from deadlock_winprob.dump import update_times
from deadlock_winprob.training_data import match_rows, update_for

UPDATES = [datetime(2026, 9, 29, 20, 25, 11), datetime(2026, 11, 30, 2, 4, 28), datetime(2026, 11, 30, 15, 23, 43)]


def test_announcements_that_name_an_update_are_game_updates():
    news = {
        "appnews": {
            "newsitems": [
                {"title": "Minor Update - 11-30-2026", "date": 1796052223},
                {"title": "Halloween 2026 + Gameplay Update", "date": 1793393509},
                {"title": "Street Brawl Hotfix - 12-19-2026", "date": 1797742073},
                {"title": "Holiday Greetings from NYC", "date": 1796934201},
            ]
        }
    }

    assert update_times(news) == [datetime(2026, 10, 30, 20, 51, 49), datetime(2026, 11, 30, 15, 23, 43)]


def test_a_match_belongs_to_the_newest_update_at_or_before_its_start():
    assert update_for(datetime(2026, 11, 30, 15, 23, 43), UPDATES) == UPDATES[2]
    assert update_for(datetime(2026, 11, 30, 15, 23, 42), UPDATES) == UPDATES[1]  # same day, earlier update
    assert update_for(datetime(2026, 9, 1), UPDATES) is None


def test_rows_carry_their_game_update():
    row = flat_row(match_rows(make_match())[0], UPDATES[:1], UPDATES)  # the fixture starts 2026-12-12

    assert row["game_update"] == UPDATES[2]
    assert row["patch"] == "2026-09-29"
