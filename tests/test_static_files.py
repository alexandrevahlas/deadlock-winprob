"""The server hands out the bundled fonts and the human-made assets by plain file name only."""

from http import HTTPStatus

from deadlock_winprob.static_files import FONT_TYPES, FONTS, asset
from deadlock_winprob.teams import IMAGE_TYPES


class Connection:
    def respond(self, status, text):
        return status


def test_a_bundled_font_is_served_with_its_type():
    response = asset(Connection(), FONTS, "BarlowCondensed-Bold.ttf", FONT_TYPES)

    assert response.status_code == HTTPStatus.OK
    assert response.headers["Content-Type"] == "font/ttf"


def test_paths_other_files_and_other_types_are_refused(tmp_path):
    (tmp_path / "logo.png").write_bytes(b"png")
    (tmp_path / "notes.txt").write_text("x")

    assert asset(Connection(), tmp_path, "logo.png", IMAGE_TYPES).status_code == HTTPStatus.OK
    for name in ("../logo.png", "sub/logo.png", ".logo.png", "notes.txt", "missing.png"):
        assert asset(Connection(), tmp_path, name, IMAGE_TYPES) == HTTPStatus.NOT_FOUND, name
