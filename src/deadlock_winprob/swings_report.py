"""Swing cards on recorded matches, checked against the official match data.

For every card it lists the fight, the change, the named cause and the top 3 causes, and what the
match data says happened from the second before the fight to the card: kills each team got, buildings
each team destroyed and the Mid Bosses. The named cause matches when:
- Mid Boss: a Mid Boss was claimed by the gaining team in the fight, after the other team killed it if the card says "stolen";
- a building: the gaining team destroyed one of that kind in the fight;
- Team fight: the gaining team got more kills than it gave;
- Soul lead: the gaining team got more kills than it gave, or took a building or a Mid Boss
  (souls come from those; trooper and camp farm is not in the match data by second);
- Takes the lead, Wins the fight, Holds the base, Comeback and Time: not checked.

Usage: uv run python -m deadlock_winprob.swings_report recordings/*.jsonl.gz --metadata-dir DIR [--out docs/swings-report.md]
"""

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from deadlock_winprob.big_moments import detect_cards
from deadlock_winprob.cards import DEFAULT_NAMES, make_card, swing_cause
from deadlock_winprob.live_events import read_recording
from deadlock_winprob.live_parity import PlayerRow, metadata_players
from deadlock_winprob.live_runner import DEFAULT_MODEL, run
from deadlock_winprob.model import Model, load
from deadlock_winprob.swings import SwingConfig, load_config
from deadlock_winprob.training_data import objective_tier

TEAM_INDEX = {"Team0": 0, "Team1": 1}
CAUSE_BUILDING = {
    "Guardian": "guardians",
    "Walker": "walkers",
    "Base Guardians": "barrack_bosses",
    "Shrine": "shrines",
    "Patron": "patrons",
}


def clock(t_s: int) -> str:
    return f"{t_s // 60}:{t_s % 60:02d}"


OFFICIAL_LAG_S = 2  # live sees a building or a death up to 1 s before the official time


def fight_facts(players: list[PlayerRow], start_s: int, end_s: int) -> dict[str, Any]:
    """What the match data says happened in [start_s - 1, end_s + OFFICIAL_LAG_S]."""
    end_s += OFFICIAL_LAG_S
    team_of_slot = {p["player_slot"]: TEAM_INDEX[p["team"]] for p in players}
    kills = [0, 0]
    for p in players:
        for t, killer in zip(p["death_details.game_time_s"], p["death_details.killer_player_slot"]):
            killer_team = team_of_slot.get(killer)
            if start_s - 1 <= t <= end_s and killer_team is not None and killer_team != TEAM_INDEX[p["team"]]:
                kills[killer_team] += 1
    match = players[0]
    buildings: list[Counter[str]] = [Counter(), Counter()]
    for name, owner, t in zip(
        match["objectives.team_objective"], match["objectives.team"], match["objectives.destroyed_time_s"]
    ):
        tier = objective_tier(name)
        if tier and start_s - 1 <= t <= end_s:
            buildings[1 - TEAM_INDEX[owner]][tier] += 1
    mid_bosses = [
        {"killed_by": TEAM_INDEX[k], "claimed_by": TEAM_INDEX[c], "t_s": t}
        for k, c, t in zip(
            match["mid_boss.team_killed"], match["mid_boss.team_claimed"], match["mid_boss.destroyed_time_s"]
        )
        if start_s - 1 <= t <= end_s
    ]
    return {"kills": kills, "buildings": buildings, "mid_bosses": mid_bosses}


def cause_matches(card: dict[str, Any], facts: dict[str, Any]) -> bool | None:
    team, cause = card["team"], card["cause"]
    kills_won = facts["kills"][team] > facts["kills"][1 - team]
    claimed = [m for m in facts["mid_bosses"] if m["claimed_by"] == team]
    if cause == "Mid Boss":
        return any(m["killed_by"] != team or not card["stolen"] for m in claimed)
    if cause in CAUSE_BUILDING:
        return facts["buildings"][team][CAUSE_BUILDING[cause]] > 0
    if cause == "Team fight":
        return kills_won
    if cause == "Soul lead":
        return kills_won or bool(claimed) or sum(facts["buildings"][team].values()) > 0
    return None


def describe(facts: dict[str, Any], names: tuple[str, str]) -> str:
    parts = [f"kills {facts['kills'][0]}-{facts['kills'][1]}"]
    for team in (0, 1):
        for tier, n in sorted(facts["buildings"][team].items()):
            parts.append(f"{names[team]} {n} {tier}")
    for m in facts["mid_bosses"]:
        steal = " (stolen)" if m["killed_by"] != m["claimed_by"] else ""
        parts.append(f"Mid Boss to {names[m['claimed_by']]}{steal}")
    return ", ".join(parts)


def match_cards(recording: Path, players: list[PlayerRow], model: Model, config: SwingConfig) -> dict[str, Any]:
    rows = list(run(read_recording(recording), model))
    seconds = [r for r in rows if "t_s" in r]
    cards = []
    for swing in detect_cards(rows, config, lambda swing: swing_cause(model, swing)):
        card = make_card(
            model,
            swing.before_row,
            swing.after_row,
            swing.start_s,
            DEFAULT_NAMES,
            swing.trigger,
            swing.rows,
            swing.team,
            swing.lead,
        )
        facts = fight_facts(players, swing.start_s, swing.end_s)
        cards.append({"swing": swing, "card": card, "facts": facts, "matches": cause_matches(card, facts)})
    return {"from_s": seconds[0]["t_s"], "to_s": seconds[-1]["t_s"], "cards": cards}


def report(results: dict[int, dict[str, Any]], config: SwingConfig) -> str:
    on_air = [sum(c["swing"].on_air for c in r["cards"]) for r in results.values()]
    checked = [c["matches"] for r in results.values() for c in r["cards"] if c["matches"] is not None]
    lines = [
        "# Swing cards on recorded matches",
        "",
        f"Defaults: threshold {config.threshold_pts} points, hold {config.hold_s} s, quiet {config.quiet_s} s, "
        f"longest fight {config.max_fight_s} s, cooldown {config.cooldown_s} s, no card on air before End of lanes.",
        "",
        "Generated by `python -m deadlock_winprob.swings_report`. A named cause matches when the official",
        "match data shows that event for the gaining team during the fight (rules in the module docstring).",
        "End of lanes, Rejuv push and Rift cards, and those named after a team, do not claim one event, so they are not checked.",
        "",
        "## Summary",
        "",
        "| match | recorded | minutes | cards on air | held | per 10 min |",
        "|---|---|---|---|---|---|",
    ]
    for (match_id, r), n in zip(results.items(), on_air):
        minutes = (r["to_s"] - r["from_s"]) / 60
        held = len(r["cards"]) - n
        lines.append(
            f"| {match_id} | {clock(r['from_s'])} to {clock(r['to_s'])} | {minutes:.0f} | {n} | {held} | {10 * n / minutes:.1f} |"
        )
    lines += ["", f"Named causes that match the match data: {sum(checked)} of {len(checked)}.", ""]
    for match_id, r in results.items():
        lines += [
            f"## {match_id}",
            "",
            "| card at | fight from | card | causes (points) | match data in the fight | matches |",
            "|---|---|---|---|---|---|",
        ]
        for c in r["cards"]:
            s, card = c["swing"], c["card"]
            status = "yes" if c["matches"] else ("not checked" if c["matches"] is None else "**no**")
            if not s.on_air:
                status += f", held ({s.held})"
            causes = ", ".join(f"{name} {pts:+.1f}" for name, pts in card["top_causes"])
            lines.append(
                f"| {clock(s.end_s)} | {clock(s.start_s)} | {card['lines'][0]} / {card['lines'][1]} | {causes} | "
                f"{describe(c['facts'], DEFAULT_NAMES)} | {status} |"
            )
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("recordings", type=Path, nargs="+")
    parser.add_argument("--metadata-dir", type=Path, required=True, help="saved /v1/matches/{id}/metadata responses")
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--out", type=Path, default=Path("docs/swings-report.md"))
    args = parser.parse_args()
    model, config = load(args.model), load_config()
    results = {}
    for recording in sorted(args.recordings):
        match_id = int(recording.name.split(".")[0])
        players = metadata_players(json.loads((args.metadata_dir / f"{match_id}.json").read_text())["match_info"])
        results[match_id] = match_cards(recording, players, model, config)
    args.out.write_text(report(results, config))
    print(args.out.read_text())


if __name__ == "__main__":
    main()
