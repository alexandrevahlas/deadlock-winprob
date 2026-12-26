"""Are the right teams picked, and on the right sides? Each player is compared with the team they last played
for in the Night Shift results.

On the 608 games with team names in the results of 20 December, each judged from the earlier ones: the sides
are right 586 times, wrong 8 times, and 14 times there is no answer. With the names of the game before left
in place, 169 of 176 games with two new teams are noticed. With the right names, 21 of 608 are a false alarm."""

from collections import Counter
from collections.abc import Collection, Iterable

from deadlock_winprob.cards import DEFAULT_NAMES
from deadlock_winprob.pregame import DlnsGame

MARGIN = 3  # players more on the other side than on this one: one or two can have changed teams
SAME_TEAM = 4  # players of one side who last played for one team

Sides = tuple[Collection[int], Collection[int]]


def same_name(name: str) -> str:
    """The results write one team in several ways: "Melee Creeps", "MELEE CREEPS"."""
    return name.strip().casefold()


def last_teams(games: Iterable[DlnsGame]) -> dict[int, str]:
    """Account id -> the team of their last game with team names. Games are oldest first."""
    out = {}
    for game in games:
        if all(game.names):
            for players, name in ((game.team0, game.names[0]), (game.team1, game.names[1])):
                out.update(dict.fromkeys(players, name.strip()))
    return out


def count_teams(last: dict[int, str], players: Sides) -> list[Counter[str]]:
    """How many players of each side last played for each team."""
    return [Counter(same_name(last[account]) for account in side if account in last) for side in players]


def swapped_sides(last: dict[int, str], players: Sides, names: tuple[str, str]) -> str:
    """What to tell the caster when the players say the opposite of the picks, else ""."""
    left, right = map(same_name, names)
    counts = count_teams(last, players)
    here, there = counts[0][left] + counts[1][right], counts[0][right] + counts[1][left]
    if there - here < MARGIN:
        return ""
    if counts[1][left] >= counts[0][right]:
        return f"The sides look swapped. {last_played(counts[1][left], 1, names[0])}"
    return f"The sides look swapped. {last_played(counts[0][right], 0, names[1])}"


def wrong_teams(last: dict[int, str], players: Sides, names: tuple[str, str]) -> str:
    """What to tell the caster when a side is a team that is not picked, and a picked team has no player here,
    as when the names of the last match were left. Else ""."""
    picks = [same_name(name) for name in names]
    counts = count_teams(last, players)
    if all(counts[0][pick] or counts[1][pick] for pick in picks):
        return ""
    others = [
        (count, side, team)
        for side in (0, 1)
        for team, count in counts[side].items()
        if team not in picks and count >= SAME_TEAM
    ]
    if not others:
        return ""
    count, side, team = max(others)
    name = next(last[account] for account in players[side] if same_name(last.get(account, "")) == team)
    return f"Are these the right teams? {last_played(count, side, name)}"


def last_played(count: int, side: int, name: str) -> str:
    return f"{count} of the players on {DEFAULT_NAMES[side]} last played for {name}."
