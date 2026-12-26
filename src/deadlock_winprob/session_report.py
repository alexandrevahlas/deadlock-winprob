"""A short markdown summary of a watch session: cards, notes, the measured stream offset, and the
official result from /v1/matches/{id}/metadata (minutes after the game, long before the dump)."""

import json
import sys
import urllib.error
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from deadlock_winprob.cards import DEFAULT_NAMES
from deadlock_winprob.delivery import pipeline
from deadlock_winprob.live_events import read_recording
from deadlock_winprob.live_parity import metadata_players
from deadlock_winprob.model import Model
from deadlock_winprob.pregame import aired_ratings
from deadlock_winprob.stream_server import describe_offset
from deadlock_winprob.swings import SwingConfig
from deadlock_winprob.swings_report import cause_matches, clock, fight_facts
from deadlock_winprob.web import fetch

METADATA_URL = "https://api.deadlock-api.com/v1/matches/{match_id}/metadata"


def official(match_id: int, saved: Path, get: Callable[[str], bytes] = fetch) -> dict[str, Any] | None:
    """The match metadata, saved next to the recording once fetched; None while it is not out yet."""
    if not saved.exists():
        try:
            body = get(METADATA_URL.format(match_id=match_id))
        except (urllib.error.URLError, OSError):
            return None
        saved.write_bytes(body)
    return json.loads(saved.read_text(encoding="utf-8"))["match_info"]


def later_parts(recording: Path) -> list[Path]:
    """The other recordings of a match that was opened more than once, oldest first."""
    name = recording.name.removesuffix(".jsonl.gz")
    return sorted(recording.parent.glob(f"{name}-*.jsonl.gz"))  # the time it was opened is in the name


def shown(recording: Path, model: Model, config: SwingConfig) -> list[dict[str, Any]]:
    """The messages of one recording, with the ratings it was shown with."""
    ratings, problem = aired_ratings(recording)
    if problem:
        print(f"The cards are listed without the Night Shift odds: {problem}.", file=sys.stderr)
    return list(pipeline(read_recording(recording), model, config, ratings=ratings))


def report(
    match_id: int,
    recording: Path,
    notes: Path,
    model: Model,
    config: SwingConfig,
    info: dict[str, Any] | None,
    later: Iterable[Path] = (),
) -> str:
    """later: more recordings of the same match, from the times it was opened again."""
    parts = [shown(path, model, config) for path in (recording, *later)]
    messages = [m for part in parts for m in part]
    swings = [m for m in messages if m["type"] == "swing"]
    end = next((m for m in messages if m["type"] == "end" and m.get("winner") is not None), {})
    saved_notes = (
        [json.loads(line) for line in notes.read_text(encoding="utf-8").splitlines()] if notes.exists() else []
    )
    syncs = [n for n in saved_notes if n["kind"] == "sync"]
    players = metadata_players(info) if info else None
    lines = [f"# Session {match_id}", ""]
    for part in parts:
        ticks = [m for m in part if m["type"] == "tick"]
        if not ticks:
            continue
        lines.append(
            f"Recorded {clock(ticks[0]['t_s'])} to {clock(ticks[-1]['t_s'])}, last probability Team0 {ticks[-1]['p_team0']:.2f}."
        )
    if end.get("winner") is not None:
        lines.append(f"Winner from the feed: {DEFAULT_NAMES[end['winner']]}.")
    if info:
        lines.append(f"Official winner: {DEFAULT_NAMES[info['winning_team']]}, duration {clock(info['duration_s'])}.")
    else:
        lines.append("Official result: not out yet; run the report again later.")
    lines.append(
        f"Stream offset (last sync): {describe_offset(syncs[-1]['offset_s'])}."
        if syncs
        else "Stream offset: not measured."
    )
    lines += ["", "## Cards", "", "| at | card | on air | causes | matches the match data |", "|---|---|---|---|---|"]
    for s in swings:
        card = s["card"]
        causes = ", ".join(f"{c} {p:+.1f}" for c, p in card["top_causes"])
        check = ""
        if players:
            matched = cause_matches(card, fight_facts(players, s["start_s"], s["t_s"]))
            check = "not checked" if matched is None else ("yes" if matched else "**no**")
        on_air = "yes" if s["on_air"] else f"held ({s['held']})"
        lines.append(f"| {clock(s['t_s'])} | {card['lines'][0]} / {card['lines'][1]} | {on_air} | {causes} | {check} |")
    lines += ["", "## Notes", "", "| game time | note | text | Team0 % | last card |", "|---|---|---|---|---|"]
    for n in saved_notes:
        last = " / ".join(n["last_card"]["lines"]) if n.get("last_card") else ""
        game = clock(n["game_s"]) if n.get("game_s") is not None else ""
        p = f"{100 * n['p_team0']:.0f}" if n.get("p_team0") is not None else ""
        lines.append(f"| {game} | {n['kind']} | {n.get('text', '')} | {p} | {last} |")
    counts = {
        kind: sum(n["kind"] == kind for n in saved_notes)
        for kind in ("card right", "card wrong", "missed swing", "% looks off")
    }
    lines += ["", "Notes: " + ", ".join(f"{k} {v}" for k, v in counts.items()) + "."]
    return "\n".join(lines) + "\n"
