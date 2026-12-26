"""Watching stops cleanly with a replayable recording; doctor reports each failure."""

import hashlib
import io
import json
import subprocess
import threading
import urllib.error
import urllib.request

import pytest
from live_fixtures import hero_killed, pawn, stream
from swing_fixtures import fitted_model
from test_delivery import LOOSE

from deadlock_winprob import doctor, preflight
from deadlock_winprob import watch as watch_module
from deadlock_winprob.container import ensure_container
from deadlock_winprob.delivery import encode, pipeline
from deadlock_winprob.live_events import read_recording
from deadlock_winprob.model import Model, save
from deadlock_winprob.preflight import WatchError
from deadlock_winprob.pregame import NightShiftRatings, Ratings, aired_ratings, aired_ratings_file
from deadlock_winprob.recorder import recorded
from deadlock_winprob.spectates import spectate_logged, spectates_left

MODEL = fitted_model()


def done(returncode: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


# Stopping a watch


def test_stopping_closes_the_recording_and_it_replays_to_the_same_messages(tmp_path):
    events = stream(
        {30.0: [pawn(30.0, 107, 3, health=0), hero_killed(30.0, victim=107, attacker=101, victim_team=3)]}, until=200.0
    )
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
    assert "127.0.0.1:3000:3000" in calls[-1]  # not open to other computers on the network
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


def test_a_spectate_log_cut_by_a_crash_keeps_counting(tmp_path):
    log = tmp_path / "spectates.jsonl"
    spectate_logged(1, now=1000.0, log=log, get_url=lambda m: "https://broadcast")
    with log.open("a") as f:
        f.write('{"match_id": 2, "ti')

    assert spectates_left(1500.0, log) == 5
    spectate_logged(3, now=1500.0, log=log, get_url=lambda m: "https://broadcast")
    assert spectates_left(1500.0, log) == 4


# The pre-game ratings of `watch --pregame`


@pytest.fixture
def ratings_used(tmp_path, monkeypatch):
    """Runs `watch` on match 5 with everything around it faked; gives the ratings it plays the match
    with. active is the public match list, or the error that reading it gives."""
    (tmp_path / "ratings.json").write_text(
        json.dumps({"k": 0.3, "half_life_days": None, "players": {str(i): [1.0, 0] for i in range(12)}})
    )
    save(Model("constant"), tmp_path / "model.json")

    def go(active, pregame=True):
        used = []

        def urlopen(request, timeout):
            if isinstance(active, Exception):
                raise active
            return io.BytesIO(json.dumps(active).encode())

        async def serve_match(events, model, config, settings, port, notes, ratings):
            used.append(ratings)

        monkeypatch.setattr(urllib.request, "urlopen", urlopen)
        monkeypatch.setattr(watch_module, "serve_match", serve_match)
        monkeypatch.setattr(watch_module, "ensure_container", lambda: None)
        monkeypatch.setattr(watch_module, "spectate_logged", lambda *args: "https://broadcast")
        monkeypatch.setattr(watch_module, "RECORDINGS", tmp_path / "recordings")
        monkeypatch.setattr(watch_module, "STOP_WAIT_S", 0)
        monkeypatch.setattr(watch_module, "DEFAULT_RATINGS", tmp_path / "ratings.json", raising=False)
        monkeypatch.setattr(watch_module, "DEFAULT_HISTORY", tmp_path / "none.json", raising=False)
        watch_module.watch(5, tmp_path / "model.json", port=0, open_pages=False, pregame=pregame)
        return used[0]

    return go


def test_pregame_leaves_a_public_match_alone_and_says_so(ratings_used, capsys):
    assert ratings_used([{"match_id": 5, "match_mode_parsed": "Ranked"}]) is None
    assert "in the public list (Ranked), so Night Shift odds stay off" in capsys.readouterr().out


def test_pregame_stays_off_when_the_public_list_cannot_be_read(ratings_used, capsys):
    assert ratings_used(urllib.error.URLError("offline")) is None
    assert "the public match list could not be checked" in capsys.readouterr().out


def test_pregame_stays_off_when_the_ratings_file_is_damaged_and_names_it(ratings_used, tmp_path, capsys):
    (tmp_path / "ratings.json").write_text('{"k": 0.3, "play')

    assert ratings_used([]) is None
    assert f"{tmp_path / 'ratings.json'} cannot be read" in capsys.readouterr().out


def test_pregame_rates_an_unlisted_match_once_enough_of_its_players_are_known(ratings_used):
    listed = [{"match_id": 6, "match_mode_parsed": "Ranked"}]

    assert ratings_used(listed).edge(range(6), range(100, 106), 0) == 1.0
    assert ratings_used(listed).edge(range(5), range(100, 107), 0) == 0.0  # another match: once on, they stay on


def test_the_panel_says_pregame_odds_are_on_only_while_ratings_are_applied():
    def flags(ratings):
        return {
            m.get("pregame", False)
            for m in pipeline(stream(until=20.0), MODEL, LOOSE, ratings=ratings)
            if m["type"] == "tick"
        }

    assert flags(None) == flags(NightShiftRatings()) == {False}  # none of its players is known
    assert flags(Ratings()) == {True}


def test_watch_keeps_the_ratings_of_a_night_shift_game_next_to_its_recording(ratings_used, tmp_path, monkeypatch):
    ratings = ratings_used([])  # and leaves every other part of `watch` faked
    recording = tmp_path / "recordings" / "5.jsonl.gz"
    assert not aired_ratings_file(recording).exists()  # nothing was streamed, so there is no recording

    async def serve_match(events, *args):
        list(events)

    monkeypatch.setattr(watch_module, "serve_match", serve_match)
    monkeypatch.setattr(watch_module, "live_events", lambda url, *more: iter(stream(until=2.0)))
    assert watch_module.watch(5, tmp_path / "model.json", port=0, open_pages=False, pregame=True) == recording
    assert aired_ratings(recording)[0].players == ratings.players


def test_a_second_watch_leaves_the_earlier_recording_as_it_is(ratings_used, tmp_path, monkeypatch):
    ratings_used([])  # and leaves every other part of `watch` faked
    first = tmp_path / "recordings" / "5.jsonl.gz"
    first.parent.mkdir(exist_ok=True)
    first.write_bytes(b"the first hour of the match")

    async def serve_match(events, *args):
        list(events)

    monkeypatch.setattr(watch_module, "serve_match", serve_match)
    monkeypatch.setattr(watch_module, "live_events", lambda url, *more: iter(stream(until=2.0)))
    second = watch_module.watch(5, tmp_path / "model.json", port=0, open_pages=False)

    assert first.read_bytes() == b"the first hour of the match"
    assert second != first and list(read_recording(second)) == stream(until=2.0)


@pytest.mark.parametrize("name", ["load_config", "load_stream_settings"])
def test_a_mistake_in_a_config_file_takes_no_spectate(ratings_used, tmp_path, monkeypatch, name):
    ratings_used([])
    spectates = []
    config = tmp_path / "config.toml"
    config.write_text("dleay_s = 30")
    read = getattr(preflight, name)
    monkeypatch.setattr(preflight, name, lambda: read(config))
    monkeypatch.setattr(watch_module, "spectate_logged", lambda *args: spectates.append(args))

    with pytest.raises(WatchError, match="config/ has a mistake.*dleay_s"):
        watch_module.watch(5, tmp_path / "model.json", port=0, open_pages=False)
    assert spectates == []


def test_watch_opens_the_panel_and_not_the_overlay(ratings_used, tmp_path, monkeypatch):
    """A browser tab with the overlay would count as the stream: cards would be "on air" with OBS closed."""

    class Now:  # a timer that does not wait
        def __init__(self, seconds, run) -> None:
            self.start = run

    ratings_used([])  # and leaves every other part of `watch` faked
    opened = []
    monkeypatch.setattr(watch_module.webbrowser, "open", opened.append)
    monkeypatch.setattr(watch_module.threading, "Timer", Now)
    watch_module.watch(5, tmp_path / "model.json", port=0)

    assert opened == ["http://localhost:0/panel.html"]


def test_without_pregame_there_are_no_ratings_and_the_list_is_not_read(ratings_used, capsys):
    assert ratings_used(AssertionError("not needed"), pregame=False) is None
    assert "ratings" not in capsys.readouterr().out


# Doctor


def test_missing_hero_names_are_a_note_and_not_a_failure(ready, tmp_path):
    docker = run_docker(done(stdout="true\n"), done(stdout=ready["label"]))
    checks = results(ready, docker, heroes=tmp_path / "missing-heroes.json")

    assert all(c.ok for c in checks.values())
    assert "winprob find --top" in checks["heroes"].message
    assert checks["heroes"].line().startswith("NOTE")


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
    elif case == "quota used":
        ready["spectate_log"].write_text(
            "".join(json.dumps({"match_id": 1, "time": 9_000.0 + i}) + "\n" for i in range(6))
        )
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
