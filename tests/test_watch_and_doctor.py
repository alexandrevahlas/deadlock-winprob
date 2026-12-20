"""Watching stops cleanly with a replayable recording (brief test 5); doctor reports each failure (test 6)."""

import hashlib
import io
import json
import subprocess
import threading
import urllib.error

import pytest

from deadlock_winprob import doctor
from deadlock_winprob.delivery import encode, pipeline
from deadlock_winprob.live_events import read_recording
from deadlock_winprob.watch import WatchError, ensure_container, recorded, spectate_logged, spectates_left
from live_fixtures import hero_killed, pawn, stream
from swing_fixtures import fitted_model
from test_delivery import LOOSE

MODEL = fitted_model()


def done(returncode: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


# 5. Stopping a watch


def test_stopping_closes_the_recording_and_it_replays_to_the_same_messages(tmp_path):
    events = stream({30.0: [pawn(30.0, 107, 3, health=0), hero_killed(30.0, victim=107, attacker=101, victim_team=3)]}, until=200.0)
    path = tmp_path / "1.jsonl.gz"
    stop, closed = threading.Event(), threading.Event()
    seen = []

    for i, event in enumerate(recorded(events, path, stop, closed)):
        seen.append(event)
        if i == 500:
            stop.set()  # what Ctrl-C does

    assert closed.is_set()
    assert len(seen) == 501 < len(events)
    assert list(read_recording(path)) == seen
    live = [encode(m) for m in pipeline(seen, MODEL, LOOSE)]
    replay = [encode(m) for m in pipeline(read_recording(path), MODEL, LOOSE)]
    assert live == replay


def test_the_container_is_started_or_run_and_a_stopped_docker_is_explained():
    calls = []

    def run(states):
        def go(args):
            calls.append(args)
            return states.pop(0)

        return go

    ensure_container(run([done(stdout="false\n"), done()]))
    assert calls[-1] == ["docker", "start", "live-events-patched"]
    ensure_container(run([done(1, stderr="Error: No such object: live-events-patched"), done()]))
    assert calls[-1][:3] == ["docker", "run", "-d"]
    with pytest.raises(WatchError, match="Docker is not running"):
        ensure_container(run([done(1, stderr="Cannot connect to the Docker daemon")]))


def test_spectates_are_logged_and_the_limit_says_when_the_next_one_is_free(tmp_path):
    log = tmp_path / "spectates.jsonl"
    for i in range(6):
        spectate_logged(1, now=1000.0 + i, log=log, get_url=lambda m: "https://broadcast")
    assert spectates_left(1500.0, log) == 0
    assert spectates_left(4700.0, log) == 6

    def limited(match_id):
        raise urllib.error.HTTPError("u", 429, "Too Many Requests", {}, io.BytesIO(b""))

    with pytest.raises(WatchError, match="spectate limit reached.*next one in about 52 min"):
        spectate_logged(1, now=1500.0, log=log, get_url=limited)


def test_a_match_that_cannot_be_spectated_says_it_may_be_over_or_private(tmp_path):
    def gone(match_id):
        raise urllib.error.HTTPError("u", 404, "Not Found", {}, io.BytesIO(b"match not found"))

    with pytest.raises(WatchError, match="over or private"):
        spectate_logged(7, now=0.0, log=tmp_path / "s.jsonl", get_url=gone)


# 6. Doctor


@pytest.fixture
def ready(tmp_path):
    patch = tmp_path / "live-events.patch"
    patch.write_text("diff")
    model, heroes = tmp_path / "model.json", tmp_path / "heroes.json"
    model.write_text("{}")
    heroes.write_text("{}")
    label = hashlib.sha256(b"diff").hexdigest()
    return {"patch": patch, "model": model, "heroes": heroes, "spectate_log": tmp_path / "s.jsonl", "label": label}


def run_docker(container: subprocess.CompletedProcess, image: subprocess.CompletedProcess):
    return lambda args: container if args[1] == "inspect" else image


def results(ready, run, free=50e9, **changes):
    paths = {k: v for k, v in ready.items() if k != "label"} | changes
    return {c.name: c for c in doctor.checks(run=run, now=10_000.0, free_bytes=lambda: int(free), **paths)}


def test_doctor_is_all_ok_when_everything_is_ready(ready):
    checks = results(ready, run_docker(done(stdout="true\n"), done(stdout=ready["label"] + "\n")))

    assert all(c.ok for c in checks.values()), [c.line() for c in checks.values()]


@pytest.mark.parametrize(
    "case,name,says",
    [
        ("docker down", "docker", "start Docker Desktop"),
        ("no container", "docker", "build the image"),
        ("old image", "image", "another patch"),
        ("no label", "image", "rebuild with --label"),
        ("no model", "model", "train_model"),
        ("no heroes", "heroes", "winprob find --top"),
        ("quota used", "spectate", "0 of 6"),
        ("disk full", "disk", "free some space"),
    ],
)
def test_doctor_reports_each_failure_with_what_to_do(ready, tmp_path, case, name, says):
    container, image, free, changes = done(stdout="true\n"), done(stdout=ready["label"]), 50e9, {}
    if case == "docker down":
        container = done(1, stderr="Cannot connect to the Docker daemon")
    elif case == "no container":
        container = done(1, stderr="Error: No such object")
    elif case == "old image":
        image = done(stdout="0" * 64)
    elif case == "no label":
        image = done(stdout="<no value>")
    elif case == "no model":
        changes["model"] = tmp_path / "missing.json"
    elif case == "no heroes":
        changes["heroes"] = tmp_path / "missing-heroes.json"
    elif case == "quota used":
        ready["spectate_log"].write_text("".join(json.dumps({"match_id": 1, "time": 9_000.0 + i}) + "\n" for i in range(6)))
    elif case == "disk full":
        free = 2e9

    check = results(ready, run_docker(container, image), free=free, **changes)[name]

    assert not check.ok
    assert says in check.message


def test_a_match_that_never_streams_leaves_no_recording(tmp_path):
    path = tmp_path / "1.jsonl.gz"
    closed = threading.Event()

    assert list(recorded([], path, threading.Event(), closed)) == []
    assert closed.is_set() and not path.exists()
