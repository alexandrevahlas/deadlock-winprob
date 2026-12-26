"""Hero portraits come from one host, are fetched once, and may be missing."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import IncompleteRead
from pathlib import Path

import pytest

from deadlock_winprob.portraits import PORTRAIT_HOST, Portraits

WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 "


def source(images, calls):
    heroes = [
        {"id": 1, "name": "Infernus", "images": {"icon_image_small_webp": images}},
        {"id": 2, "name": "Seven", "images": None},
    ]

    def get(url):
        calls.append(url)
        return json.dumps(heroes).encode() if url.endswith("/heroes") else WEBP

    return get


def test_a_portrait_is_fetched_once_and_kept(tmp_path):
    calls = []
    get = source(PORTRAIT_HOST + "inferno_sm.webp", calls)
    assert Portraits(tmp_path / "p", get).image("Infernus") == WEBP
    assert Portraits(tmp_path / "p", get).image("Infernus") == WEBP
    assert len(calls) == 2  # the hero list and the image
    assert sorted(p.name for p in (tmp_path / "p").iterdir()) == ["1.webp", "index.json"]  # the hero id, not the name


def test_unknown_heroes_and_other_hosts_give_no_portrait(tmp_path):
    calls = []
    portraits = Portraits(tmp_path / "p", source("http://localhost:3000/x.webp", calls))
    assert portraits.image("Infernus") is None
    assert portraits.image("Seven") is None
    assert portraits.image("../../secret") is None
    assert len(calls) == 1


@pytest.mark.parametrize("failure", [OSError("offline"), IncompleteRead(b"RIFF")], ids=repr)
def test_no_network_gives_no_portrait(tmp_path, failure):
    def failing(url):
        raise failure

    assert Portraits(tmp_path / "p", failing).image("Infernus") is None


def test_portraits_asked_for_together_on_the_first_run_all_come_whole(tmp_path, monkeypatch):
    write = Path.write_bytes

    def slow(path: Path, body: bytes) -> int:
        """A write that leaves an empty file on disk for a while."""
        write(path, b"")
        time.sleep(0.05)
        return write(path, body)

    monkeypatch.setattr(Path, "write_bytes", slow)
    monkeypatch.setattr(Path, "write_text", lambda path, text: slow(path, text.encode()))
    body = b"RIFF0000WEBPimage"
    lists = []

    def get(url: str) -> bytes:
        if url.endswith("/heroes"):
            lists.append(url)
            return json.dumps(
                [{"id": 1, "name": "Haze", "images": {"icon_image_small_webp": PORTRAIT_HOST + "haze.webp"}}]
            ).encode()
        return body

    portraits = Portraits(tmp_path / "p", get)

    def ask(delay: float) -> bytes | None:
        time.sleep(delay)
        return portraits.image("Haze")

    with ThreadPoolExecutor(12) as pool:
        found = list(pool.map(ask, [i * 0.01 for i in range(12)]))
    assert found == [body] * 12
    assert len(lists) == 1
    assert sorted(p.name for p in (tmp_path / "p").iterdir()) == ["1.webp", "index.json"]


def test_a_hero_list_that_fails_is_not_asked_for_again_at_once(tmp_path):
    calls = []

    def offline(url):
        calls.append(url)
        raise OSError("timed out")

    portraits = Portraits(tmp_path / "p", offline)
    assert [portraits.image("Haze") for _ in range(12)] == [None] * 12
    assert len(calls) == 1
    portraits.failed_at -= 61
    portraits.image("Haze")
    assert len(calls) == 2
