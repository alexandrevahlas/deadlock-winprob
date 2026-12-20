"""The text of a swing card. Every word viewers can see is in the TEXT table below.

A building or Mid Boss card names that objective. A card at the end of a fight names what happened
in it, not the biggest model cause: the building kind or the Mid Boss the gaining team took with the
most points, else "Team fight" if it won the kills, else the biggest cause. The panel shows the top
3 causes with their points, with each second's souls credited to that second's kills and buildings.
"""

from typing import Any

from deadlock_winprob.attribution import cause_points, fight_points
from deadlock_winprob.model import Model

DEFAULT_NAMES = ("Amber", "Sapphire")  # Team0 is Hidden King (amber), Team1 Archmother (sapphire)

# Visible wording, in one place. {team}, {before}, {after}, {n}, {mine}, {theirs} are filled in.
TEXT = {
    "change": "{team} {before}% → {after}%",
    "odds": "{team0} {p0}% · {p1}% {team1}",
    "Mid Boss": "Mid Boss",
    "Mid Boss stolen": "Mid Boss stolen",
    "rejuvs": " · Rejuvs {mine}-{theirs}",
    "Shrine": ("Shrine down", "{n} Shrines down"),
    "Walker": ("Walker down", "{n} Walkers down"),
    "Guardian": ("Guardian down", "{n} Guardians down"),
    "Base Guardians": ("Base Guardian down", "{n} Base Guardians down"),
    "Patron": ("Patron down", "{n} Patrons down"),
    "Team fight": "Team fight",
    "Rejuv push": "Rejuv push",
    "End of lanes": "End of lanes",
    "Soul lead": "Soul lead",
    "Time": "Time",
}
BUILDING_FEATURE = {
    "Shrine": "shrines",
    "Walker": "walkers",
    "Guardian": "guardians",
    "Base Guardians": "barrack_bosses",
    "Patron": "patrons",
}
TOP_CAUSES = 3


def percent(p: float) -> int:
    return round(100 * p)


def fight_mid_boss(row: dict[str, Any], start_s: int) -> dict[str, Any] | None:
    """The Mid Boss killed during the fight that ends at row, if module 03 saw it."""
    bosses = [m for m in row.get("mid_bosses", []) if start_s <= m["killed_s"] <= row["t_s"]]
    return bosses[-1] if bosses else None


def is_stolen(mid_boss: dict[str, Any] | None) -> bool:
    """Killed by one team and claimed by the other."""
    if mid_boss is None or None in (mid_boss["killed_by"], mid_boss["claimed_by"]):
        return False
    return mid_boss["killed_by"] != mid_boss["claimed_by"]


def cause_line(cause: str, team: int, before: dict[str, Any], after: dict[str, Any], mid_boss: dict[str, Any] | None) -> str:
    if cause == "Mid Boss":
        line = TEXT["Mid Boss stolen" if is_stolen(mid_boss) else "Mid Boss"]
        if mid_boss is not None and sum(mid_boss["pickups"]):
            line += TEXT["rejuvs"].format(mine=mid_boss["pickups"][team], theirs=mid_boss["pickups"][1 - team])
        return line
    if cause in BUILDING_FEATURE:
        name = f"{BUILDING_FEATURE[cause]}_{team}"
        n = after["features"][name] - before["features"][name]
        one, many = TEXT[cause]
        return many.format(n=n) if n >= 2 else one
    return TEXT[cause]


def named_cause(gained: dict[str, float], team: int, before: dict[str, Any], after: dict[str, Any]) -> str:
    """The cause the card names, from the points each cause gave the gaining team."""
    taken = [cause for cause, feature in BUILDING_FEATURE.items() if after[f"{feature}_{team}"] > before[f"{feature}_{team}"]]
    if after[f"mid_boss_claims_{team}"] > before[f"mid_boss_claims_{team}"]:
        taken.append("Mid Boss")
    taken = [cause for cause in taken if gained[cause] > 0]
    if taken:
        return max(taken, key=lambda cause: (gained[cause], cause))
    kills_won = (after["kill_diff"] - before["kill_diff"]) * (1 if team == 0 else -1) > 0
    if kills_won:
        return "Team fight"
    named = [cause for cause in gained if cause in TEXT and gained[cause] > 0]
    if not named:
        return "Team fight"  # the gain came from heroes coming back or the clock, after a fight
    return max(named, key=lambda cause: (gained[cause], cause))


def make_card(
    model: Model,
    before: dict[str, Any],
    after: dict[str, Any],
    start_s: int,
    names: tuple[str, str] = DEFAULT_NAMES,
    trigger: str | None = None,
    rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """A card for the swing from runner row `before` to runner row `after`, told from the side of
    the team that gained: two lines for the overlay, and the top causes with points for the panel.
    trigger is the building kind or "Mid Boss" that fired the card; rows are every second from
    before to after, to credit souls to their events."""
    team = 0 if after["p_team0"] >= before["p_team0"] else 1
    sign = 1 if team == 0 else -1
    if rows and len(rows) > 1:
        split = fight_points(model, rows)
    else:
        split = cause_points(model, before["features"], after["features"])
    gained = {cause: sign * pts for cause, pts in split.items()}
    ranked = sorted(gained.items(), key=lambda item: (-item[1], item[0]))
    top = [[cause, round(pts, 1)] for cause, pts in ranked if round(pts, 1) > 0][:TOP_CAUSES] or [[ranked[0][0], round(ranked[0][1], 1)]]
    cause = trigger or named_cause(gained, team, before["features"], after["features"])
    mid_boss = (after.get("mid_bosses") or [None])[-1] if trigger == "Mid Boss" else fight_mid_boss(after, start_s)
    p_before = before["p_team0"] if team == 0 else 1 - before["p_team0"]
    p_after = after["p_team0"] if team == 0 else 1 - after["p_team0"]
    mid_boss_card = cause == "Mid Boss" and mid_boss is not None
    return {
        "team": team,
        "lines": [
            TEXT["change"].format(team=names[team], before=percent(p_before), after=percent(p_after)),
            cause_line(cause, team, before, after, mid_boss),
        ],
        "cause": cause,
        "top_causes": top,
        "stolen": mid_boss_card and is_stolen(mid_boss),
        "rejuvs": [mid_boss["pickups"][team], mid_boss["pickups"][1 - team]] if mid_boss_card else None,
    }


def odds_line(p_team0: float, names: tuple[str, str] = DEFAULT_NAMES) -> str:
    """The one-line odds bar."""
    p0 = percent(p_team0)
    return TEXT["odds"].format(team0=names[0], p0=p0, p1=100 - p0, team1=names[1])
