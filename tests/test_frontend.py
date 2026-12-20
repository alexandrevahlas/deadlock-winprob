"""The overlay and panel are text and CSS only, plus the bundled font and human-made assets (brief test 8)."""

import re
import subprocess
from pathlib import Path

FRONTEND = Path(__file__).parent.parent / "frontend"
ASSETS = FRONTEND / "assets"
FONTS = FRONTEND / "fonts"
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".bmp"}


def test_the_frontend_folder_has_the_overlay_and_the_panel():
    assert (FRONTEND / "overlay.html").is_file()
    assert (FRONTEND / "panel.html").is_file()


def test_no_image_files_exist_under_the_frontend_folder_outside_the_human_made_assets():
    images = [p for p in FRONTEND.rglob("*") if p.suffix.lower() in IMAGE_SUFFIXES and ASSETS not in p.parents]

    assert images == []


def test_the_assets_folder_ships_empty_apart_from_its_human_made_only_note():
    tracked = subprocess.run(["git", "ls-files", str(ASSETS)], capture_output=True, text=True, check=True).stdout.split()

    assert [Path(t).name for t in tracked] == ["README.md"]
    assert "Human-made assets only" in (ASSETS / "README.md").read_text()


def test_no_page_embeds_an_image_and_url_only_loads_the_bundled_fonts():
    fonts = {p.name for p in FONTS.glob("*.ttf")}
    for page in FRONTEND.rglob("*"):
        if page.suffix in {".html", ".css", ".js"}:
            text = page.read_text()
            assert "<img" not in text.lower() and "data:image" not in text.lower(), page
            for target in re.findall(r"url\(([^)]*)\)", text, flags=re.IGNORECASE):
                name = target.strip("\"' ").removeprefix("/fonts/")
                assert target.strip("\"' ").startswith("/fonts/") and name in fonts, (page, target)


def test_the_fonts_folder_holds_only_the_font_files_and_their_licence():
    assert sorted(p.name for p in FONTS.iterdir()) == [
        "BarlowCondensed-Bold.ttf",
        "BarlowCondensed-Regular.ttf",
        "BarlowCondensed-SemiBold.ttf",
        "OFL.txt",
        "Poppins-Bold.ttf",
        "Poppins-OFL.txt",
        "Poppins-Regular.ttf",
        "Poppins-SemiBold.ttf",
    ]


def test_the_panel_shows_every_held_card_as_held_not_on_air():
    # Held reasons beyond early and cooldown ("in Rejuv push", "in Rift") must not fall through to "on air".
    panel = (FRONTEND / "panel.html").read_text()

    assert 'else if (swing.held) status.textContent = "held: " + swing.held;' in panel
    assert panel.index('"held: " + swing.held') < panel.index('status.textContent = "on air"')
