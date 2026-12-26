"""The text of a swing card. Every word viewers can see is in the TEXT table below.

A card at the end of a fight names what happened in it, not the biggest model cause: the Patron if the
gaining team took it, else the building kind or the Mid Boss it took with the most points, else "Team
fight" if it won the kills, else the biggest cause. Lane Guardians are named only when they are the
biggest cause. A fight with no objective, or a comeback, airs under the name of its team (see
swings.takes_lead and big_moments.py). The panel shows the top 3 causes with their points, with each second's souls
credited to that second's kills and buildings.
"""

from typing import Any

from deadlock_winprob.attribution import cause_points, fight_points, team_worth
from deadlock_winprob.model import Model
from deadlock_winprob.swings import Swing, percent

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
    "Takes the lead": "{team} takes the lead in win probability",
    "Wins the fight": "{team} wins the fight",
    "Holds the base": "{team} holds the base",
    "Comeback": "{team} comeback",
    "had the buff": "had the buff",
    "took the rift": "took the rift",
    "split buff": "Rejuvenators",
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
    # These follow the team's name, and their picture is its logo.
    "Takes the lead": "Takes the Lead",
    "Wins the fight": "Wins the Fight",
    "Holds the base": "Holds the Base",
    "Comeback": "Comeback",
}
TEAM_CAUSES = ("Takes the lead", "Wins the fight", "Holds the base", "Comeback")
# The pictures of a fallen Patron and Shrine, by the team that lost it.
LOST_ICONS = {
    "Patron": ("Hidden King Down", "Archmother Down"),
    "Shrine": ("Hidden King Shrine Down", "Archmother Shrine Down"),
}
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


def card_stats(
    cause: str, before: dict[str, Any], after: dict[str, Any], mid_boss: dict[str, Any] | None
) -> list[dict[str, Any]]:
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
    taken = [
        sum(after["features"][f"{b}_{team}"] - before["features"][f"{b}_{team}"] for b in BUILDINGS) for team in (0, 1)
    ]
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


def card_rows(cause: str, before: dict[str, Any], after: dict[str, Any]) -> list[dict[str, Any]]:
    """The two rows of the overlay's card, Team0 first: each team's kills and souls in the swing, or since
    0:00 at the end of lanes. No row at zero on both sides, and none whose numbers are not known."""
    stats = {s["label"]: s for s in card_stats(cause, before, after, None)}
    kills, gained = stats.get(TEXT["kills"]), stats.get(TEXT["souls gained"]) or stats.get(TEXT["souls"])
    rows = [
        ("kills", kills if kills and any(kills["values"]) else None),
        ("souls", gained if gained and set(gained["text"]) != {"+0"} else None),
    ]
    return [{"label": TEXT[label], "text": found["text"]} for label, found in rows if found]


def buff_credit(cause: str, team: int, owner: int | None, after: dict[str, Any], start_s: int) -> dict[str, Any] | None:
    """Who had the buff or took the rift, for the line under the header. When both teams picked up
    Rejuvenators both had the buff, so it gives the count instead of a team. A team that came back or
    takes the lead with a rift keeps the line of its rift."""
    if cause == "Rejuv push":
        bosses = [m for m in after.get("mid_bosses") or [] if m["killed_s"] <= start_s]  # start_s is the first pickup
        pickups = bosses[-1]["pickups"] if bosses else [0, 0]
        if all(pickups):
            return {"team": None, "text": TEXT["split buff"], "pickups": pickups}
    if cause in ("Takes the lead", "Comeback"):
        rift = any(
            r["secured_by"] == team and start_s <= r["secured_s"] <= after["t_s"] for r in after.get("rifts") or []
        )
        return {"team": team, "text": TEXT["took the rift"], "pickups": None} if rift else None
    if owner is None or cause not in ("Rejuv push", "Rift"):
        return None
    return {"team": owner, "text": TEXT["had the buff" if cause == "Rejuv push" else "took the rift"], "pickups": None}


def fight_mid_boss(row: dict[str, Any], start_s: int) -> dict[str, Any] | None:
    """The Mid Boss killed during the fight that ends at row, if the feed showed it."""
    bosses = [m for m in row.get("mid_bosses", []) if start_s <= m["killed_s"] <= row["t_s"]]
    return bosses[-1] if bosses else None


def is_stolen(mid_boss: dict[str, Any] | None) -> bool:
    """Killed by one team, with more of its Rejuvenators picked up by the other."""
    if mid_boss is None or mid_boss["killed_by"] is None:
        return False
    return mid_boss["pickups"][1 - mid_boss["killed_by"]] > mid_boss["pickups"][mid_boss["killed_by"]]


def cause_line(
    cause: str,
    team: int,
    before: dict[str, Any],
    after: dict[str, Any],
    mid_boss: dict[str, Any] | None,
    table: dict[str, Any] = TEXT,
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
    that "2 Walkers Down" shows the "Walker Down" icon. A Patron or Shrine taken by `team` is the other team's."""
    if cause in LOST_ICONS:
        return LOST_ICONS[cause][1 - team]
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
    if "Patron" in taken:
        return "Patron"
    won = [cause for cause in taken if gained[cause] > 0]
    if won:
        return max(won, key=lambda cause: (gained[cause], cause))
    for cause in ("Shrine", "Walker"):
        if cause in taken:
            return cause  # both teams lost one, so their points cancel out
    if after[f"guardians_{team}"] > before[f"guardians_{team}"] and gained["Guardian"] == max(
        pts for cause, pts in gained.items() if cause != PREGAME_CAUSE
    ):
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


def printed_cause(
    split: dict[str, float], before: dict[str, Any], after: dict[str, Any], trigger: str | None, lead: bool
) -> str:
    """The cause a card prints: its trigger, or what the fight is named after."""
    if trigger is not None:
        return trigger
    if lead:
        return "Takes the lead"
    team = 0 if after["p_team0"] >= before["p_team0"] else 1
    gained = {cause: pts if team == 0 else -pts for cause, pts in split.items()}
    return named_cause(gained, team, before["features"], after["features"])


def swing_cause(model: Model, swing: Swing) -> str:
    """The cause the swing's card prints. It decides what airs (see swings.SwingDetector)."""
    split = card_causes(model, swing.before_row, swing.after_row, swing.rows)
    return printed_cause(split, swing.before_row, swing.after_row, swing.trigger, swing.lead)


def make_card(
    model: Model,
    before: dict[str, Any],
    after: dict[str, Any],
    start_s: int,
    names: tuple[str, str] = DEFAULT_NAMES,
    trigger: str | None = None,
    rows: list[dict[str, Any]] | None = None,
    owner: int | None = None,
    lead: bool = False,
) -> dict[str, Any]:
    """A card for the swing from runner row `before` to runner row `after`, told from the side of
    the team that gained: two lines for the overlay, and the top causes with points for the panel.
    trigger is what fired the card, None for a fight (see Swing); rows are every second
    from before to after, to credit souls to their events; owner is the team the trigger belongs to
    (the team with the Rejuvenator buff, or that took the rift); lead is a fight named after the team
    that takes the lead. A Patron card is told from the side of the team that took it."""
    team = owner if trigger == "Patron" and owner is not None else 0 if after["p_team0"] >= before["p_team0"] else 1
    sign = 1 if team == 0 else -1
    split = card_causes(model, before, after, rows)
    gained = {cause: sign * pts for cause, pts in split.items()}
    ranked = sorted(gained.items(), key=lambda item: (-item[1], item[0]))
    top = [[cause, round(pts, 1)] for cause, pts in ranked if round(pts, 1) > 0][:TOP_CAUSES] or [
        [ranked[0][0], round(ranked[0][1], 1)]
    ]
    cause = printed_cause(split, before, after, trigger, lead)
    mid_boss = (after.get("mid_bosses") or [None])[-1] if trigger == "Mid Boss" else fight_mid_boss(after, start_s)
    shown_before, shown_after = before.get("p_shown", before["p_team0"]), after.get("p_shown", after["p_team0"])
    p_before = shown_before if team == 0 else 1 - shown_before
    p_after = shown_after if team == 0 else 1 - shown_after
    mid_boss_card = cause == "Mid Boss" and mid_boss is not None
    return {
        "team": team,
        "lines": [
            TEXT["change"].format(team=names[team], before=percent(p_before), after=percent(p_after)),
            cause_line(cause, team, before, after, mid_boss).format(team=names[team]),
        ],
        "header": cause_line(cause, team, before, after, mid_boss, HEADERS),
        "icon": icon_name(cause, team, mid_boss),
        "header_team": team if cause in TEAM_CAUSES else owner if cause in ("Rejuv push", "Rift") else None,
        "credit": buff_credit(cause, team, owner, after, start_s),
        "rows": card_rows(cause, before, after),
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
