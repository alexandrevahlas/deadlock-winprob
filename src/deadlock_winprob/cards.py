"""The text of a swing card. Every word viewers can see is in the TEXT table below.

A card at the end of a fight names what happened in it, not the biggest model cause: the building
kind or the Mid Boss the gaining team took with the most points, else "Team fight" if it won the
kills, else the biggest cause. Lane Guardians are named only when they are the biggest cause. The
panel shows the top 3 causes with their points, with each second's souls credited to that second's
kills and buildings.
"""

from typing import Any

from deadlock_winprob.attribution import cause_points, fight_points, team_worth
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
    "Rift": "Unstable Rift",
    "souls": "Souls",
    "souls gained": "Souls gained",
    "kills": "Kills",
    "guardians": "Guardians",
    "buildings": "Objectives",
    "rejuvenators": "Rejuvs",
    "rift souls": "Rift souls",
}

PREGAME_CAUSE = "Pre-game edge"  # panel only: the rating edge fading out (pregame.py)

# The overlay card's header, by cause. The overlay shows it in capitals.
HEADERS = {
    "Mid Boss": "Mid Boss Down",
    "Mid Boss stolen": "Mid Boss Stolen",
    "Shrine": ("Shrine Down", "{n} Shrines Down"),
    "Walker": ("Walker Down", "{n} Walkers Down"),
    "Guardian": ("Guardian Down", "{n} Guardians Down"),
    "Base Guardians": ("Base Guardian Down", "{n} Base Guardians Down"),
    "Patron": ("Patron Down", "{n} Patrons Down"),
    "Team fight": "Team Fight",
    "Soul lead": "Soul Lead",
    "Respawns": "Team Fight",
    "Time": "Team Fight",
    "End of lanes": "End of Lanes",
    "Rejuv push": "Rejuvenator Buff Recap",
    "Rift": "Unstable Rift",
}
PATRON_ICONS = ("Hidden King Down", "Archmother Down")  # the icon of a fallen Patron, by the team that lost it
BUILDING_FEATURE = {
    "Shrine": "shrines",
    "Walker": "walkers",
    "Guardian": "guardians",
    "Base Guardians": "barrack_bosses",
    "Patron": "patrons",
}
TOP_CAUSES = 3
NOT_NAMED = {"Guardian"}  # lane Guardians barely move a game: named only as the biggest cause
BUILDINGS = ("guardians", "walkers", "barrack_bosses", "shrines", "patrons")


def stat(label: str, values: list[float], text: list[str]) -> dict[str, Any]:
    return {"label": TEXT[label], "values": values, "text": text}


def souls(row: dict[str, Any]) -> list[float] | None:
    worth = team_worth(row)
    return list(worth) if worth else None


def thousands(n: float, sign: bool = False) -> str:
    plus = "+" if sign and n >= 0 else ""
    return f"{plus}0" if abs(n) < 50 else f"{plus}{n / 1000:.1f}k"


def card_stats(cause: str, before: dict[str, Any], after: dict[str, Any], mid_boss: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The stat rows under a card, Team0 first: totals at the end of lanes, else what each team did
    from before to after."""
    out = []
    s0, s1 = souls(before), souls(after)
    kills = after.get("totals", {}).get("kills")
    if cause == "End of lanes":
        if s1:
            out.append(stat("souls", s1, [thousands(v) for v in s1]))
        if kills:
            out.append(stat("kills", kills, [str(k) for k in kills]))
        guardians = [after["features"][f"guardians_{team}"] for team in (0, 1)]
        out.append(stat("guardians", guardians, [str(g) for g in guardians]))
        return out
    if kills and "totals" in before:
        gained = [kills[team] - before["totals"]["kills"][team] for team in (0, 1)]
        out.append(stat("kills", gained, [str(k) for k in gained]))
    if s0 and s1:
        gained = [max(0.0, s1[team] - s0[team]) for team in (0, 1)]
        out.append(stat("souls gained", gained, [thousands(v, sign=True) for v in gained]))
    taken = [sum(after["features"][f"{b}_{team}"] - before["features"][f"{b}_{team}"] for b in BUILDINGS) for team in (0, 1)]
    if cause == "Rift":
        rift_souls = [0, 0]
        for rift in after.get("rifts") or []:
            if rift["secured_s"] is not None and before["t_s"] < rift["secured_s"] <= after["t_s"]:
                rift_souls = [rift_souls[team] + rift["souls"][team] for team in (0, 1)]
        out.append(stat("rift souls", rift_souls, [thousands(v, sign=True) for v in rift_souls]))
    fight = cause not in ("Rejuv push", "Rift", "Mid Boss")
    if cause == "Rejuv push" or (cause == "Rift" and sum(taken) > 0) or (fight and sum(taken) >= 2):
        out.append(stat("buildings", taken, [str(t) for t in taken]))
    if cause == "Mid Boss" and mid_boss is not None and sum(mid_boss["pickups"]):
        out.append(stat("rejuvenators", mid_boss["pickups"], [str(n) for n in mid_boss["pickups"]]))
    return out


def percent(p: float) -> int:
    """The whole % shown for p: never 0 or 100, which would call a game that is still on."""
    return min(99, max(1, round(100 * p)))


def fight_mid_boss(row: dict[str, Any], start_s: int) -> dict[str, Any] | None:
    """The Mid Boss killed during the fight that ends at row, if module 03 saw it."""
    bosses = [m for m in row.get("mid_bosses", []) if start_s <= m["killed_s"] <= row["t_s"]]
    return bosses[-1] if bosses else None


def is_stolen(mid_boss: dict[str, Any] | None) -> bool:
    """Killed by one team and claimed by the other."""
    if mid_boss is None or None in (mid_boss["killed_by"], mid_boss["claimed_by"]):
        return False
    return mid_boss["killed_by"] != mid_boss["claimed_by"]


def cause_line(
    cause: str, team: int, before: dict[str, Any], after: dict[str, Any], mid_boss: dict[str, Any] | None, table: dict[str, Any] = TEXT
) -> str:
    """The cause as the panel's second line (TEXT) or as the overlay's header (HEADERS, no Rejuvs)."""
    if cause == "Mid Boss":
        line = table["Mid Boss stolen" if is_stolen(mid_boss) else "Mid Boss"]
        if table is TEXT and mid_boss is not None and sum(mid_boss["pickups"]):
            line += TEXT["rejuvs"].format(mine=mid_boss["pickups"][team], theirs=mid_boss["pickups"][1 - team])
        return line
    if cause in BUILDING_FEATURE:
        name = f"{BUILDING_FEATURE[cause]}_{team}"
        n = after["features"][name] - before["features"][name]
        one, many = table[cause]
        return many.format(n=n) if n >= 2 else one
    return table[cause]


def icon_name(cause: str, team: int, mid_boss: dict[str, Any] | None = None) -> str:
    """The name an icon is set under in config/stream.toml: the header in its one-building form, so
    that "2 Walkers Down" shows the "Walker Down" icon. A Patron taken by `team` is the other team's."""
    if cause == "Patron":
        return PATRON_ICONS[1 - team]
    if cause == "Mid Boss":
        return HEADERS["Mid Boss stolen" if is_stolen(mid_boss) else "Mid Boss"]
    header = HEADERS[cause]
    return header[0] if isinstance(header, tuple) else header


def named_cause(gained: dict[str, float], team: int, before: dict[str, Any], after: dict[str, Any]) -> str:
    """The cause the card names, from the points each cause gave the gaining team."""
    taken = [
        cause
        for cause, feature in BUILDING_FEATURE.items()
        if cause not in NOT_NAMED and after[f"{feature}_{team}"] > before[f"{feature}_{team}"]
    ]
    if after[f"mid_boss_claims_{team}"] > before[f"mid_boss_claims_{team}"]:
        taken.append("Mid Boss")
    taken = [cause for cause in taken if gained[cause] > 0]
    if taken:
        return max(taken, key=lambda cause: (gained[cause], cause))
    if after[f"guardians_{team}"] > before[f"guardians_{team}"] and gained["Guardian"] == max(pts for cause, pts in gained.items() if cause != PREGAME_CAUSE):
        return "Guardian"
    kills_won = (after["kill_diff"] - before["kill_diff"]) * (1 if team == 0 else -1) > 0
    if kills_won:
        return "Team fight"
    named = [cause for cause in gained if cause in TEXT and cause not in NOT_NAMED and gained[cause] > 0]
    if not named:
        return "Team fight"  # the gain came from heroes coming back or the clock, after a fight
    return max(named, key=lambda cause: (gained[cause], cause))


def card_causes(
    model: Model, before: dict[str, Any], after: dict[str, Any], rows: list[dict[str, Any]] | None = None
) -> dict[str, float]:
    """Points of Team0's change by cause, from runner row `before` to `after`. Rows that carry the
    shown probability (p_shown, with the pre-game edge) get its change as a cause of its own, so the
    causes add up to the change the card prints."""
    if rows and len(rows) > 1:
        split = fight_points(model, rows)
    else:
        split = cause_points(model, before["features"], after["features"])
    if "p_shown" in after:
        split[PREGAME_CAUSE] = 100 * (after["p_shown"] - before["p_shown"]) - sum(split.values())
    return split


def make_card(
    model: Model,
    before: dict[str, Any],
    after: dict[str, Any],
    start_s: int,
    names: tuple[str, str] = DEFAULT_NAMES,
    trigger: str | None = None,
    rows: list[dict[str, Any]] | None = None,
    owner: int | None = None,
) -> dict[str, Any]:
    """A card for the swing from runner row `before` to runner row `after`, told from the side of
    the team that gained: two lines for the overlay, and the top causes with points for the panel.
    trigger is "Mid Boss" or the recap that fired the card, None for a fight; rows are every second
    from before to after, to credit souls to their events; owner is the team the trigger belongs to
    (the team with the Rejuvenator buff, or that took the rift), named in the header."""
    team = 0 if after["p_team0"] >= before["p_team0"] else 1
    sign = 1 if team == 0 else -1
    split = card_causes(model, before, after, rows)
    gained = {cause: sign * pts for cause, pts in split.items()}
    ranked = sorted(gained.items(), key=lambda item: (-item[1], item[0]))
    top = [[cause, round(pts, 1)] for cause, pts in ranked if round(pts, 1) > 0][:TOP_CAUSES] or [[ranked[0][0], round(ranked[0][1], 1)]]
    cause = trigger or named_cause(gained, team, before["features"], after["features"])
    mid_boss = (after.get("mid_bosses") or [None])[-1] if trigger == "Mid Boss" else fight_mid_boss(after, start_s)
    shown_before, shown_after = before.get("p_shown", before["p_team0"]), after.get("p_shown", after["p_team0"])
    p_before = shown_before if team == 0 else 1 - shown_before
    p_after = shown_after if team == 0 else 1 - shown_after
    mid_boss_card = cause == "Mid Boss" and mid_boss is not None
    return {
        "team": team,
        "lines": [
            TEXT["change"].format(team=names[team], before=percent(p_before), after=percent(p_after)),
            cause_line(cause, team, before, after, mid_boss),
        ],
        "header": cause_line(cause, team, before, after, mid_boss, HEADERS),
        "icon": icon_name(cause, team, mid_boss),
        "header_team": owner if cause in ("Rejuv push", "Rift") else None,
        "stats": card_stats(cause, before, after, mid_boss),
        "cause": cause,
        "top_causes": top,
        "stolen": mid_boss_card and is_stolen(mid_boss),
        "rejuvs": [mid_boss["pickups"][team], mid_boss["pickups"][1 - team]] if mid_boss_card else None,
    }


def odds_line(p_team0: float, names: tuple[str, str] = DEFAULT_NAMES) -> str:
    """The one-line odds bar."""
    p0 = percent(p_team0)
    return TEXT["odds"].format(team0=names[0], p0=p0, p1=100 - p0, team1=names[1])
