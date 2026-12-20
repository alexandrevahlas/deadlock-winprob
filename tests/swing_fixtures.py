"""Hand-made runner rows and a small fitted model for the module 04 tests."""

import copy
from collections.abc import Callable

from deadlock_winprob.model import Model, train
from model_fixtures import even_state, synthetic_rows


def fitted_model() -> Model:
    """The logistic fitted on synthetic matches, with a Platt slope like the picked model."""
    logistic = train(synthetic_rows(300, seed=0), "logistic")
    return Model("logistic", logistic.fitted, {"method": "platt", "slope": 1.2})


def rows(p_at: Callable[[int], float], events: tuple[int, ...] = (), start: int = 100, stop: int = 400) -> list[dict]:
    """Runner rows from start to stop with P(Team0 wins) given by p_at. Every second in `events`
    has one more Team0 kill, so it starts or extends a fight."""
    out = []
    for t_s in range(start, stop + 1):
        f = even_state(t_s)
        f["kill_diff"] = sum(1 for e in events if e <= t_s)
        out.append({"t_s": t_s, "joined_at_s": start, "features": f, "p_team0": p_at(t_s)})
    return out


def step(before: float, after: float, at: int) -> Callable[[int], float]:
    return lambda t: before if t < at else after


def with_change(features: dict, **changes: int) -> dict:
    """A copy of a feature row with some values added to."""
    out = copy.deepcopy(features)
    for name, delta in changes.items():
        out[name] = (out[name] or 0) + delta
    return out
