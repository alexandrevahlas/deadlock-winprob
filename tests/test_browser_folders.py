"""The browser of the page tests leaves nothing behind. Each run left a folder of about 10 MB, and a run that crashed also left the browser."""

import json
import os
import subprocess
import sys
import time

import pytest
from pages import CHROME, FRONTEND, NODE, TESTS, needs_browser
from test_viewer_dial import scene

pytestmark = [needs_browser, pytest.mark.skipif(sys.platform == "win32", reason="needs pgrep")]


@pytest.fixture
def browser(tmp_path):
    """Starts browser.mjs with its own folder for temporary files."""

    def start(scenes) -> subprocess.Popen:
        command = [NODE, TESTS / "browser.mjs", CHROME, FRONTEND]
        run = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            env={**os.environ, "TMPDIR": str(tmp_path)},
        )
        run.stdin.write(json.dumps(scenes))
        run.stdin.close()
        return run

    return start


def running(folder) -> bool:
    return subprocess.run(["pgrep", "-f", str(folder)], capture_output=True).returncode == 0


def assert_nothing_is_left(folder) -> None:
    for _ in range(50):  # the parts of the browser end just after it
        if not running(folder):
            break
        time.sleep(0.1)
    assert not running(folder)
    assert list(folder.glob("dial-*")) == []  # on Linux, Chrome leaves an empty folder of its own


@pytest.mark.parametrize(
    "scenes, code",
    [([scene()], 0), ([scene(steps=[{"at": 1, "run": "throw new Error('broken')"}])], 1), ({"not": "a list"}, 1)],
    ids=["a run that passes", "a page that throws", "a run that crashes"],
)
def test_nothing_is_left_after(browser, tmp_path, scenes, code):
    run = browser(scenes)
    assert run.wait(60) == code, run.stderr.read()

    assert_nothing_is_left(tmp_path)


def test_nothing_is_left_when_the_tests_are_stopped(browser, tmp_path):
    run = browser([scene(steps=[{"at": 1, "run": "while (true);"}])])
    for _ in range(100):
        if list(tmp_path.glob("dial-*/Default")):
            break
        time.sleep(0.1)
    assert running(tmp_path)
    run.terminate()
    run.wait(10)

    assert_nothing_is_left(tmp_path)
