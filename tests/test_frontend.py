"""The overlay and panel are text and CSS only (brief test 8)."""

from pathlib import Path

FRONTEND = Path(__file__).parent.parent / "frontend"
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".bmp"}


def test_the_frontend_folder_has_the_overlay_and_the_panel():
    assert (FRONTEND / "overlay.html").is_file()
    assert (FRONTEND / "panel.html").is_file()


def test_no_image_files_exist_under_the_frontend_folder():
    images = [p for p in FRONTEND.rglob("*") if p.suffix.lower() in IMAGE_SUFFIXES]

    assert images == []


def test_no_page_embeds_an_image():
    for page in FRONTEND.rglob("*"):
        if page.suffix in {".html", ".css", ".js"}:
            text = page.read_text().lower()
            assert "<img" not in text and "data:image" not in text and "url(" not in text, page
