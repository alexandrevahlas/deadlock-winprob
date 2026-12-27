"""The file to double-click: Start.command on a Mac, Start.bat on Windows."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from deadlock_winprob.first_run import UPDATED

ROOT = Path(__file__).resolve().parents[1]
UV = """#!/bin/sh
echo "$PWD: $@" >> "{log}"
read code < "{codes}"
tail -n +2 "{codes}" > "{codes}.left"; mv "{codes}.left" "{codes}"
exit $code
"""
# What the installer of uv does: it puts uv in ~/.local/bin.
CURL = """#!/bin/sh
echo "$@" >> "{asked}"
echo 'mkdir -p "$HOME/.local/bin" && cp "{uv}" "$HOME/.local/bin/uv"'
"""


def script(path, text):
    path.write_text(text)
    path.chmod(0o755)


@pytest.fixture
def mac(tmp_path):
    """Double-click Start.command in a folder with a space in its name. Returns what uv was asked, and the screen."""
    folder, tools, home = tmp_path / "Win odds", tmp_path / "tools", tmp_path / "home"
    for made in (folder, tools, home):
        made.mkdir()
    shutil.copy(ROOT / "Start.command", folder)
    log, codes, asked = tmp_path / "log", tmp_path / "codes", tmp_path / "asked"
    script(tmp_path / "uv", UV.format(log=log, codes=codes))
    script(tools / "curl", CURL.format(asked=asked, uv=tmp_path / "uv"))

    def go(answers="\n", exits=(0,), installed=True):
        codes.write_text("".join(f"{code}\n" for code in exits))
        if installed:
            shutil.copy(tmp_path / "uv", tools / "uv")
        env = {"PATH": f"{tools}:/usr/bin:/bin", "HOME": str(home)}
        done = subprocess.run(
            [folder / "Start.command"], cwd="/", env=env, input=answers, capture_output=True, text=True, timeout=20
        )
        ran = log.read_text().splitlines() if log.exists() else []
        return ran, done.stdout + done.stderr, asked.read_text() if asked.exists() else ""

    go.folder = folder
    return go


on_a_mac = pytest.mark.skipif(sys.platform == "win32", reason="a shell script")


@on_a_mac
def test_it_starts_the_program_in_its_own_folder(mac):
    ran, _, asked = mac()

    assert ran == [f"{mac.folder.resolve()}: run --frozen winprob start"] and not asked


@on_a_mac
def test_after_an_update_it_starts_again_by_itself(mac):
    ran, _, _ = mac(exits=(UPDATED, UPDATED, 0))

    assert [line.split(": ")[1] for line in ran] == ["run --frozen winprob start"] + [
        "run --frozen winprob start --no-browser"
    ] * 2  # its page is still open


@on_a_mac
def test_a_program_that_fails_is_not_started_again_and_the_window_stays_to_be_read(mac):
    ran, screen, _ = mac(exits=(1, 0))

    assert len(ran) == 1 and "Enter" in screen


@on_a_mac
def test_uv_is_installed_after_a_yes(mac):
    ran, screen, asked = mac(answers="y\n\n", installed=False)

    assert "uv" in screen and "https://astral.sh/uv/install.sh" in asked and len(ran) == 1


@on_a_mac
@pytest.mark.parametrize("answer", ["n\n\n", "\n\n", ""])
def test_nothing_is_installed_without_a_yes(mac, answer):
    ran, _, asked = mac(answers=answer, installed=False)

    assert not asked and not ran


@on_a_mac
def test_an_installer_that_fails_is_said(mac):
    script(mac.folder.parent / "tools" / "curl", "#!/bin/sh\nexit 6\n")
    ran, screen, _ = mac(answers="y\n\n", installed=False)

    assert not ran and "uv was not installed" in screen and "Starting" not in screen


@on_a_mac
def test_an_update_can_change_the_file_while_it_runs(mac):
    longer = (
        (mac.folder / "Start.command").read_text().replace("#!/bin/bash\n", "#!/bin/bash\n" + "# a longer file\n" * 50)
    )
    uv = mac.folder.parent / "uv"
    script(
        uv, uv.read_text().replace("exit $code", f"cat > '{mac.folder}/Start.command' <<'END'\n{longer}END\nexit $code")
    )
    ran, screen, _ = mac(exits=(UPDATED, 0))

    assert len(ran) == 2 and "not found" not in screen and screen.count("Enter") == 1


def test_both_files_can_be_double_clicked_after_a_download():
    assert os.access(ROOT / "Start.command", os.X_OK)
    rules = (ROOT / ".gitattributes").read_text().splitlines()
    assert "*.bat text eol=crlf" in rules
    assert "*.patch text eol=lf" in rules  # git on Windows would change it, and it would no longer apply


def test_the_windows_file_does_the_same():
    """Read, not run: it was tried by hand on Windows 11."""
    text = (ROOT / "Start.bat").read_text()

    for needed in (
        'cd /d "%~dp0"',
        "PYTHONUTF8=1",
        "uv run --frozen winprob start",
        str(UPDATED),
        "https://astral.sh/uv/install.ps1",
        "set /p",
        "pause",
    ):
        assert needed in text
