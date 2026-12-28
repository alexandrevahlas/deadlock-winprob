"""Hand-made runner rows and a small fitted model for the swing and card tests."""

import copy
from collections.abc import Callable

from model_fixtures import even_state, synthetic_rows

from deadlock_winprob.model import Model, train


def fitted_model() -> Model:
    """The logistic fitted on synthetic matches, with a Platt slope like the picked model."""
    logistic = train(synthetic_rows(300, seed=0), "logistic")
    return Model("logistic", logistic.fitted, {"method": "platt", "slope": 1.2})


def rows(
    p_at: Callable[[int], float],
    events: tuple[int, ...] = (),
    start: int = 100,
    stop: int = 400,
    changes: dict[int, dict[str, int]] | None = None,
    mid_bosses: Callable[[int], list[dict]] | None = None,
    rifts: Callable[[int], list[dict]] | None = None,
    urns: Callable[[int], list[dict]] | None = None,
    totals: Callable[[int], dict] | None = None,
) -> list[dict]:
    """Runner rows from start to stop with P(Team0 wins) given by p_at. Every second in `events`
    has one more Team0 kill, so it starts or extends a fight. changes[t] adds to features from second
    t on (a building, a Mid Boss claim); mid_bosses(t), rifts(t), urns(t) and totals(t) give what
    the runner says of them."""
    out = []
    for t_s in range(start, stop + 1):
        f = even_state(t_s)
        f["kill_diff"] = sum(1 for e in events if e <= t_s)
        for at_s, change in (changes or {}).items():
            if at_s <= t_s:
                for name, delta in change.items():
                    f[name] += delta
        row = {"t_s": t_s, "joined_at_s": start, "features": f, "p_team0": p_at(t_s)}
        row["mid_bosses"] = mid_bosses(t_s) if mid_bosses else []
        row["rifts"] = rifts(t_s) if rifts else []
        row["urns"] = urns(t_s) if urns else []
        if totals:
            row["totals"] = totals(t_s)
        out.append(row)
    return out


def step(before: float, after: float, at: int) -> Callable[[int], float]:
    return lambda t: before if t < at else after


def with_change(features: dict, **changes: int) -> dict:
    """A copy of a feature row with some values added to."""
    out = copy.deepcopy(features)
    for name, delta in changes.items():
        out[name] = (out[name] or 0) + delta
    return out
