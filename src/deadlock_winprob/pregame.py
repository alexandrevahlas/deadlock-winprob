"""Pre-game odds: player ratings from DLNS history, and their edge fading into the live model.

The live model already knows the heroes at 0:00, but not who plays them. Each player gets a
rating in logit units, learned game by game from the DLNS history, so a game is only ever rated
from the games before it. A side's strength is the mean of its six players' ratings, a player
not known counting as 0. Recent form counts through a high K; a decay toward 0 with a half-life
in days was measured and is off (HALF_LIFE_DAYS).
The rating difference is added to the model's logit at 0:00 and fades linearly to 0 at FADE_S,
as the game state takes over.

On Night Shift games the whole logit is also multiplied by NIGHT_SHIFT_SLOPES, since the model
learned from ranked matches and is too cautious there (docs/night-shift-calibration.md).

Usage:
  uv run python -m deadlock_winprob.pregame fetch    # DLNS history from dlns-stats.co.uk
  uv run python -m deadlock_winprob.pregame ratings  # ratings file the live runner reads
"""

import argparse
import json
import math
import re
import time
import urllib.request
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from http.client import HTTPException
from pathlib import Path
from typing import Any

from deadlock_winprob.features import TEAM_SIZE
from deadlock_winprob.find_match import public_modes
from deadlock_winprob.model import Model

# RATING_K and HALF_LIFE_DAYS: chosen by pregame_report on DLNS games before CUTOFF (walk-forward log
# loss), scored on games after it; see docs/pregame-report.md.
RATING_K = 0.3  # logit change per player for a fully unexpected result; high, so recent results weigh a lot
HALF_LIFE_DAYS = math.inf  # no decay: every half-life on the grid scored worse
# FADE_S is a judgment call, not a held-out choice: on the 45 DLNS games with game-state rows the
# older half prefers 1200 s and the newer half 300 s; 600 s is best on all 45 together, and its
# in-game gain there is not significant. Refit when more games exist.
FADE_S = 600  # the rating edge falls linearly from full at 0:00 to nothing at 10:00
CUTOFF = "2026-10-01"  # games before it choose RATING_K and HALF_LIFE_DAYS; games after score them

DLNS_STATS_PAGE = "https://dlns-stats.co.uk/db/matches/latest/paged?page={page}&per_page=20&include_players=1"
PREGAME = Path(__file__).resolve().parents[2] / "data" / "pregame"
DEFAULT_HISTORY = PREGAME / "dlns_games.json"
DEFAULT_RATINGS = PREGAME / "ratings.json"
# 148 of the last 150 Night Shift games had at least 7 rated players of 12. No number tells the two
# apart for certain: of 3,362 high-rank public matches since August 2026, 52 had 6 or more, and one 10.
# So a live match must also be missing from the public list and be a private lobby in the feed, and a
# recording must be known to be Night Shift.
MIN_RATED = 6
# ECitadelMatchMode in the feed: Night Shift games are private lobbies; 1 is unranked, 4 ranked, 0 not set.
PRIVATE_LOBBY = 2
MODE_UNKNOWN = (None, 0)
LIST_UNREADABLE = "Night Shift odds stay off: the public match list could not be checked."
UNKNOWN_RECORDING = (
    "Night Shift odds stay off: this recording was not watched with them and is not in the Night Shift history."
)
# The model is too cautious on Night Shift games: its logit is multiplied by these at 3, 10, 20, 30,
# 40 and 50 min (model.KNOTS_S), linear in between. Tested in docs/night-shift-calibration.md and
# frozen since; the first events of January 2027 are the next check.
NIGHT_SHIFT_SLOPES = (1.20, 1.42, 1.29, 1.32, 1.0, 1.0)
DAY_S = 86400


@dataclass(frozen=True)
class DlnsGame:
    """One DLNS game. Team0 is Amber, as in the dump and the live feed (stream team 2)."""

    match_id: int
    start_time: int  # unix seconds
    team0: tuple[int, ...]  # account ids
    team1: tuple[int, ...]
    team0_won: bool
    heroes0: tuple[int, ...] = ()
    heroes1: tuple[int, ...] = ()
    names: tuple[str | None, str | None] = (None, None)  # display only, never used for ratings
    series: str = ""  # games of one series share it (for the bootstrap)


def parse_page(page: dict[str, Any]) -> list[DlnsGame]:
    """Games of one dlns-stats page. A game without 6 players a side is left out."""
    games = []
    for m in page["matches"]:
        sides = {team: [p for p in m["players"] if p["team"] == team] for team in (0, 1)}
        if len(sides[0]) != 6 or len(sides[1]) != 6:
            continue
        a_side = m.get("event_team_a_ingame_side")
        team_a, team_b = m.get("event_team_a"), m.get("event_team_b")
        names = (team_a, team_b) if a_side == 0 else (team_b, team_a) if a_side == 1 else (None, None)
        teams = "/".join(sorted(str(n) for n in (team_a, team_b)))
        games.append(
            DlnsGame(
                match_id=int(m["match_id"]),
                start_time=int(datetime.fromisoformat(m["start_time"]).timestamp()),
                team0=tuple(int(p["account_id"]) for p in sides[0]),
                team1=tuple(int(p["account_id"]) for p in sides[1]),
                team0_won=m["winning_team"] == 0,
                heroes0=tuple(sorted(int(p["hero_id"]) for p in sides[0])),
                heroes1=tuple(sorted(int(p["hero_id"]) for p in sides[1])),
                names=names,
                series=f"{m.get('event_title')}|{m.get('event_week')}|{teams}"
                if team_a and team_b
                else str(m["match_id"]),
            )
        )
    return games


def read_history(path: Path = DEFAULT_HISTORY) -> list[DlnsGame]:
    """Games of a saved history, oldest first, one per match id."""
    games = {g.match_id: g for page in json.loads(path.read_text()) for g in parse_page(page)}
    return sorted(games.values(), key=lambda g: (g.start_time, g.match_id))


def fetch_history(path: Path = DEFAULT_HISTORY, pause_s: float = 1.0) -> int:
    """Download every dlns-stats page, one a second, and save them as they are. Returns the game count."""
    pages: list[dict[str, Any]] = []
    page, total_pages = 1, 1
    while page <= total_pages:
        request = urllib.request.Request(DLNS_STATS_PAGE.format(page=page), headers={"User-Agent": "deadlock-winprob"})
        with urllib.request.urlopen(request, timeout=30) as response:
            body = json.load(response)
        pages.append(body)
        total_pages = int(body["total_pages"])
        page += 1
        if page <= total_pages:
            time.sleep(pause_s)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(pages))
    return sum(len(p["matches"]) for p in pages)


def logit(p: float) -> float:
    return math.log(p / (1 - p))


def sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-z))


class Ratings:
    """Player ratings in logit units, updated one game at a time."""

    applied = True  # NightShiftRatings: False while they leave the match alone

    def __init__(self, k: float = RATING_K, half_life_days: float = HALF_LIFE_DAYS) -> None:
        self.k = k
        self.half_life_days = half_life_days
        self.players: dict[int, tuple[float, int]] = {}  # account id -> (rating, time of its last game)

    def rating(self, account_id: int, at: int) -> float:
        """The player's rating at unix time `at`, decayed toward 0 since their last game. Unknown players are 0."""
        if account_id not in self.players:
            return 0.0
        rating, last = self.players[account_id]
        days = max(0, at - last) / DAY_S
        return rating * 0.5 ** (days / self.half_life_days) if math.isfinite(self.half_life_days) else rating

    def edge(self, team0: Iterable[int], team1: Iterable[int], at: int) -> float:
        """Team0's strength minus Team1's, in logits: each side's ratings summed over TEAM_SIZE, so a
        player not known yet (a stream before every controller arrived) counts as 0."""
        return (sum(self.rating(a, at) for a in team0) - sum(self.rating(a, at) for a in team1)) / TEAM_SIZE

    def update(self, game: DlnsGame) -> None:
        surprise = (1.0 if game.team0_won else 0.0) - sigmoid(self.edge(game.team0, game.team1, game.start_time))
        for sign, side in ((1, game.team0), (-1, game.team1)):
            for a in side:
                self.players[a] = (self.rating(a, game.start_time) + sign * self.k * surprise, game.start_time)

    def to_json(self) -> dict[str, Any]:
        return {
            "k": self.k,
            "half_life_days": self.half_life_days if math.isfinite(self.half_life_days) else None,
            "players": {str(a): [round(r, 6), t] for a, (r, t) in self.players.items()},
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "Ratings":
        half_life = data["half_life_days"]
        ratings = cls(float(data["k"]), math.inf if half_life is None else float(half_life))
        ratings.players = {int(a): (float(r), int(t)) for a, (r, t) in data["players"].items()}
        return ratings


def walk_forward(games: list[DlnsGame], k: float = RATING_K, half_life_days: float = HALF_LIFE_DAYS) -> list[float]:
    """Each game's edge from the games strictly before it (games must be oldest first)."""
    ratings = Ratings(k, half_life_days)
    edges = []
    for game in games:
        edges.append(ratings.edge(game.team0, game.team1, game.start_time))
        ratings.update(game)
    return edges


def fade(t_s: float, fade_s: float = FADE_S) -> float:
    """Share of the pre-game edge that still counts at game time t_s: 1 at 0:00, 0 from fade_s on."""
    if fade_s <= 0:
        return 0.0
    return max(0.0, 1.0 - max(0.0, t_s) / fade_s)


def prior_logit(edge: float, t_s: float, fade_s: float = FADE_S) -> float:
    """What the rating edge still adds to the model's logit at game time t_s."""
    return edge * fade(t_s, fade_s)


def add_prior(p_model: float, prior: float) -> float:
    """The model's probability with `prior` added to its logit."""
    if prior == 0.0:
        return p_model
    p = min(max(p_model, 1e-9), 1 - 1e-9)
    return sigmoid(logit(p) + prior)


def combine(p_model: float, edge: float, t_s: float, fade_s: float = FADE_S) -> float:
    """P(Team0 wins): the live model's probability with the faded rating edge added to its logit.
    Without the Night Shift correction: the fade was chosen before it."""
    return add_prior(p_model, prior_logit(edge, t_s, fade_s))


def build_ratings(games: list[DlnsGame], before: int | None = None) -> Ratings:
    """Ratings from the games (oldest first), only those that started before unix time `before` if given."""
    ratings = Ratings()
    for game in games:
        if before is not None and game.start_time >= before:
            break
        ratings.update(game)
    return ratings


def ratings_before(match_id: int, history: Path = DEFAULT_HISTORY) -> Ratings | None:
    """Ratings from the games before a game of the DLNS history, so a replay never knows its own result
    or later ones; None for a match that is not in it."""
    games = read_history(history) if history.exists() else []
    start = next((g.start_time for g in games if g.match_id == match_id), None)
    return None if start is None else build_ratings(games, before=start)


def aired_ratings_file(recording: Path) -> Path:
    """Where `watch` keeps the ratings a match was shown with, next to its recording."""
    return recording.with_name(recording.name.removesuffix(".jsonl.gz") + ".night-shift.json")


def aired_ratings(recording: Path) -> tuple["NightShiftRatings | None", str]:
    """The ratings a watched match was shown with, None if it was shown without Night Shift odds, and
    what is wrong with the file if it cannot be read."""
    path = aired_ratings_file(recording)
    try:
        saved = load_ratings(path)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return None, f"{path} cannot be read"
    return None if saved is None else NightShiftRatings.of(saved), ""


def ratings_for_recording(recording: Path, history: Path = DEFAULT_HISTORY) -> tuple["NightShiftRatings | None", str]:
    """Night Shift ratings for a recording named <match_id>.jsonl.gz or <match_id>-<time>.jsonl.gz, and
    what to say about them: those it was shown with, else those of the games before it if it is in the
    DLNS history. None for any other: nothing says that it was a Night Shift game."""
    aired, problem = aired_ratings(recording)
    if aired is not None:
        return aired, ""
    match = re.match(r"\d+", recording.name)
    earlier = ratings_before(int(match.group()), history) if match else None
    if earlier is not None:
        return NightShiftRatings.of(
            earlier
        ), f"{problem}: the ratings come from the games before this match." if problem else ""
    return None, f"Night Shift odds stay off: {problem}." if problem else UNKNOWN_RECORDING


class NightShiftRatings(Ratings):
    """Ratings of one match, whose edge is 0 until MIN_RATED of its players are known from Night Shift.
    Neither the ratings nor the Night Shift correction may touch a public match. Once applied, they stay
    until the feed says that the match is not a private lobby: after a reconnect, the last edge holds
    until as many players are back as before."""

    applied = False
    public = False  # the feed says that the match is not a private lobby
    most_players = 0
    last_edge = 0.0

    def see_mode(self, match_mode: int | None) -> None:
        """Rule the match out for good once the feed gives a mode other than a private lobby."""
        if match_mode not in (*MODE_UNKNOWN, PRIVATE_LOBBY):
            self.public, self.applied = True, False

    @classmethod
    def of(cls, ratings: Ratings) -> "NightShiftRatings":
        out = cls(ratings.k, ratings.half_life_days)
        out.players = ratings.players
        return out

    def edge(self, team0: Iterable[int], team1: Iterable[int], at: int) -> float:
        team0, team1 = list(team0), list(team1)
        if self.public:
            return 0.0
        if len(team0) + len(team1) >= self.most_players:
            self.most_players = len(team0) + len(team1)
            self.applied = self.applied or sum(a in self.players for a in team0 + team1) >= MIN_RATED
            self.last_edge = super().edge(team0, team1, at) if self.applied else 0.0
        return self.last_edge


def night_shift_model(model: Model) -> Model:
    """The model with the Night Shift correction."""
    return replace(model, slopes=NIGHT_SHIFT_SLOPES)


def night_shift_ratings(
    match_id: int, mode: str | None, history: Path = DEFAULT_HISTORY, ratings: Path = DEFAULT_RATINGS
) -> tuple[NightShiftRatings | None, str]:
    """Ratings for a match, or None and why not. mode is its mode in the public list, None if unlisted."""
    if mode not in (None, "PrivateLobby"):
        return None, f"This match is in the public list ({mode}), so Night Shift odds stay off."
    loaded = ratings_before(match_id, history) or load_ratings(ratings)
    if loaded is None:
        return None, "Night Shift odds stay off: no ratings file yet (docs/developing.md, Pre-game ratings)."
    return NightShiftRatings.of(loaded), ""


def live_night_shift_ratings(
    match_id: int, history: Path = DEFAULT_HISTORY, ratings: Path = DEFAULT_RATINGS
) -> tuple[NightShiftRatings | None, str]:
    """Ratings for a live match, or None and why not: only a match that is not in the public list can
    be a Night Shift game, and a list that cannot be read rules nothing out."""
    try:
        mode = public_modes().get(match_id)
    except (OSError, HTTPException, ValueError, KeyError, TypeError):
        return None, LIST_UNREADABLE
    try:
        return night_shift_ratings(match_id, mode, history, ratings)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return (
            None,
            f"Night Shift odds stay off: {ratings} cannot be read, "
            "make it again (docs/developing.md, Pre-game ratings).",
        )


def save_ratings(ratings: Ratings, path: Path = DEFAULT_RATINGS) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ratings.to_json()))


def load_ratings(path: Path = DEFAULT_RATINGS) -> Ratings | None:
    """The saved ratings, or None when there is no ratings file (the prior then adds nothing)."""
    return Ratings.from_json(json.loads(path.read_text())) if path.exists() else None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("fetch", "ratings"))
    parser.add_argument("--history", type=Path, default=DEFAULT_HISTORY)
    parser.add_argument("--ratings", type=Path, default=DEFAULT_RATINGS)
    args = parser.parse_args()
    if args.command == "fetch":
        print(f"{fetch_history(args.history)} games saved to {args.history}")
    elif not args.history.exists():
        raise SystemExit(
            f"error: no history at {args.history}: run `uv run python -m deadlock_winprob.pregame fetch` first"
        )
    else:
        games = read_history(args.history)
        save_ratings(build_ratings(games), args.ratings)
        print(f"{len(games)} games rated, {args.ratings} written")


if __name__ == "__main__":
    main()
