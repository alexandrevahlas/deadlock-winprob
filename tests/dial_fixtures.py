"""Swing messages for the Dial's tests: made-up rows through the real card code, as the server sends them."""

import copy
from typing import Any

from model_fixtures import even_state
from swing_fixtures import with_change

from deadlock_winprob.delivery import StreamSettings, load_stream_settings, swing_message
from deadlock_winprob.live_runner import DEFAULT_MODEL
from deadlock_winprob.model import load
from deadlock_winprob.swings import Swing, load_config

MODEL = load(DEFAULT_MODEL)
CONFIG = load_config()
NAMES = ("Leviathan", "Buff Enjoyers")
START_S, END_S = 1680, 1712


def mid_boss(
    pickups: list[int], killed_by: int = 0, claimed_by: int = 0, killed_s: int = START_S - 1
) -> dict[str, Any]:
    return {
        "killed_s": killed_s,
        "killed_by": killed_by,
        "pickups": pickups,
        "claimed_by": claimed_by,
        "revives_used": 0,
        "window_end_s": killed_s + 180,
    }


def row(
    t_s: int, p_team0: float, souls: list[int] | None, kills: list[int] | None, features: dict, **more: Any
) -> dict[str, Any]:
    out = {"t_s": t_s, "p_team0": p_team0, "features": features, "mid_bosses": [], "rifts": [], **more}
    if souls and kills:
        out["totals"] = {"souls": souls, "kills": kills}
    return out


def message(
    before: float,
    after: float,
    taken: dict[str, int] | None = None,
    trigger: str | None = None,
    team: int | None = None,
    kills: tuple[int, int] = (2, 4),
    souls: tuple[int, int] = (9_600, 10_400),
    totals: bool = True,
    lead: bool = False,
    names: tuple[str, str] = NAMES,
    start_s: int = START_S,
    **more: Any,
) -> dict[str, Any]:
    """The swing message of a fight or a recap: P(Team0 wins) before and after, what each team took
    (walkers_0=1), its kills and souls, and the runner's Mid Boss and rift info at the end."""
    end_s = start_s + END_S - START_S
    start = row(start_s - 1, before, [250_000, 240_000] if totals else None, [30, 35], even_state(start_s - 1))
    changed = with_change(even_state(start_s - 1), **(taken or {}))
    end = row(
        end_s,
        after,
        [250_000 + souls[0], 240_000 + souls[1]] if totals else None,
        [30 + kills[0], 35 + kills[1]],
        changed,
        **more,
    )
    swing = Swing(start_s, end_s, before, after, trigger=trigger, team=team, lead=lead, before_row=start, after_row=end)
    return swing_message(swing, MODEL, CONFIG, names)


def mirrored(p: float) -> float:
    return round(1 - p, 6)


def settings(**changes: Any) -> dict[str, Any]:
    """The shipped stream settings, with the two teams of the mockup, as the server sends them."""
    shipped = load_stream_settings()
    shipped.team_names = list(NAMES)
    shipped.team_logos = ["leviathan.webp", "buff_enjoyers.png"]
    for name, value in changes.items():
        assert name in StreamSettings.__dataclass_fields__, name
        setattr(shipped, name, value)
    return copy.deepcopy(shipped.public())
