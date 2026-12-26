"""Is the model too cautious on Night Shift games? The measurement behind pregame.NIGHT_SHIFT_SLOPES.

The slope is that of the match results on the model's logit, without an intercept: 1 is right, above 1
means the % should be further from 50. Every Night Shift game the dump holds on the three-lane map is
compared with high-rank public matches of the same dump files. The Ranked mode only exists since
August 2026; before it, the control is Unranked matches whose teams both average Ascendant or higher.

The rules were fixed on 2026-12-21, before any slope was seen:
- the slope at 10-30 min is higher on Night Shift, with a 95% interval above 0 for the difference;
- the control's slope moves by less than half of that difference where it goes from Unranked to Ranked;
- slopes fitted on the months before Ranked, as Night Shift over control, lower the log loss of the
  Ranked months without the KNOWN games, which had been looked at before, with an interval above 0.

Usage: uv run python -m deadlock_winprob.night_shift_report

It needs data/pregame/dlns_games.json (`pregame fetch`) and data/private_lobby.parquet, fetches the
matches from the dump on the first run (a few minutes) and writes docs/night-shift-calibration.md.
"""

import argparse
import csv
import json
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
from scipy.sparse import csr_matrix
from scipy.special import expit

from deadlock_winprob import dump
from deadlock_winprob.build_training_data import RANK_LEVELS, training_rows, write_parquet
from deadlock_winprob.metrics import expected_calibration_error
from deadlock_winprob.model import KNOTS_S, Model, TrainingRow, load, read_rows, time_basis
from deadlock_winprob.pregame import DEFAULT_HISTORY, NIGHT_SHIFT_SLOPES, logit, prior_logit, read_history, walk_forward
from deadlock_winprob.training_data import select_matches

CONTROL_PER_GAME = 20  # public matches kept per Night Shift game of a dump file
THREE_LANES = datetime(2025, 2, 25)
DRAWS = 2000  # bootstrap draws: Night Shift by series, the control by match
BINS = 1000
BUCKETS = {
    "0-10 min": (0, 600),
    "10-20 min": (600, 1200),
    "20-30 min": (1200, 1800),
    "30+ min": (1800, 10**6),
    "10-30 min": (600, 1800),
}
DECIDES = "10-30 min"
FITTED = [i for i, knot in enumerate(KNOTS_S) if knot < 2400]  # the slope is 1 from 40 min

# A player's rank: as in training where the Ranked mode exists, else the team's average_badge.
RANK = """CASE WHEN match_mode = 'Ranked' THEN player_rank_initial_display_rank
               WHEN team = 'Team0' THEN average_badge_team0 ELSE average_badge_team1 END"""

Slopes = dict[str, np.ndarray]  # bucket -> the slope on all rows, then on each bootstrap draw


# Fetch


def night_shift_series(history: Path, listed: Path) -> dict[int, str]:
    """Series of every known Night Shift game: dlns-stats, then the games only edl.gg lists."""
    series = {g.match_id: g.series for g in read_history(history)}
    with listed.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            series.setdefault(int(row["match_id"]), row["series"])
    return series


def files_with(manifest: dict[str, Any], match_ids: list[int]) -> list[tuple[str, str, list[int]]]:
    """(kind, URL, match ids) of each dump file that can hold rows of the matches."""
    out = []
    for f in manifest["tables"]["match_player"]["files"]:
        if f["kind"] == "base":
            inside = [m for m in match_ids if f["min_match_id"] <= m <= f["max_match_id"]]
        else:
            inside = [m for m in match_ids if str(m // dump.PARTITION_SIZE) in f.get("rows_by_partition", {})]
        if inside:
            out.append((f["kind"], f"{manifest['public_url']}/{f['key']}", inside))
    return out


def control_matches(con: duckdb.DuckDBPyConnection, url: str, count: int) -> list[int]:
    """High-rank matches of a dump file, picked by a hash of the id: Ranked ones where the file has that
    mode, else Unranked ones."""
    kept = ", ".join(c for c in dump.FILTER_COLUMNS if c not in ("match_mode", "player_rank_initial_display_rank"))
    con.execute(
        f"""CREATE TABLE public_rows AS
            SELECT {kept}, match_mode::VARCHAR AS real_mode, 'Ranked' AS match_mode, {RANK} AS player_rank_initial_display_rank
            FROM '{url}' WHERE game_mode = 'Normal' AND match_mode IN ('Ranked', 'Unranked')"""
    )
    (ranked,) = con.execute(
        "SELECT count(DISTINCT match_id) FROM public_rows WHERE real_mode = 'Ranked' AND player_rank_initial_display_rank > 0"
    ).fetchone()
    con.execute("DELETE FROM public_rows WHERE real_mode <> ?", ["Ranked" if ranked >= 100 else "Unranked"])
    high = select_matches(con, "public_rows", min_badge=RANK_LEVELS["Ascendant"], patch_start=datetime(2020, 1, 1)).main
    picked = con.execute(
        f"SELECT m FROM unnest({sorted(high) or [0]}) t(m) WHERE m > 0 ORDER BY hash(m) LIMIT {count}"
    ).fetchall()
    return [m for (m,) in picked]


def fetch_file(path: Path, kind: str, url: str, match_ids: list[int]) -> None:
    """Save the Night Shift rows of a dump file, and those of its control matches."""
    if path.exists():
        return
    con = duckdb.connect()
    con.execute("SET TimeZone = 'UTC'; SET threads = 2; SET memory_limit = '2GB'; SET enable_progress_bar = false")
    dump.load_extensions(con)
    wanted = match_ids + (control_matches(con, url, CONTROL_PER_GAME * len(match_ids)) if kind == "base" else [])
    columns = dict.fromkeys(
        (
            *dump.FILTER_COLUMNS,
            *dump.PLAYER_COLUMNS,
            "account_id",
            "average_badge_team0",
            "average_badge_team1",
            "created_at",
        )
    )
    names = ", ".join(f'"{c}"' for c in columns)
    tmp = path.with_suffix(".tmp")
    con.execute(
        f"COPY (SELECT {names} FROM '{url}' WHERE match_id IN ({','.join(map(str, wanted))})) TO '{tmp}' (FORMAT parquet)"
    )
    tmp.rename(path)


def fetch(out: Path, match_ids: list[int]) -> None:
    """Every dump file that can hold a Night Shift game. The list is kept, so a later run does not
    move with the dump; delete the folder to start over."""
    out.mkdir(parents=True, exist_ok=True)
    plan = out / "files.json"
    if not plan.exists():
        plan.write_text(json.dumps(files_with(dump.fetch_manifest(), match_ids)), encoding="utf-8")
    files = json.loads(plan.read_text(encoding="utf-8"))
    with ProcessPoolExecutor(6) as pool:
        for job in [pool.submit(fetch_file, out / f"{i:03d}.parquet", *f) for i, f in enumerate(files)]:
            job.result()


# Build


def build(out: Path, match_ids: list[int]) -> dict[str, dict[str, int]]:
    """Rows of the Night Shift games and of the control, with the training code. Returns the drops."""
    con = duckdb.connect()
    con.execute("SET TimeZone = 'UTC'; SET enable_progress_bar = false")
    replaced = ("start_time", "match_mode", "player_rank_initial_display_rank")
    kept = ", ".join(f'"{c}"' for c in dict.fromkeys((*dump.PLAYER_COLUMNS, *dump.FILTER_COLUMNS)) if c not in replaced)
    con.execute(
        f"""CREATE TABLE all_players AS
            SELECT {kept}, account_id, timezone('UTC', start_time) AS start_time, match_mode::VARCHAR AS real_mode,
                   match_id IN (SELECT unnest({sorted(match_ids)})) AS night_shift,
                   {RANK} AS player_rank_initial_display_rank
            FROM read_parquet('{out}/[0-9]*.parquet')
            QUALIFY row_number() OVER (PARTITION BY match_id, account_id ORDER BY created_at DESC) = 1"""
    )
    big_days, drops = dump.big_patch_days(), {}
    for name, rows_are, mode in (
        ("night_shift", "night_shift", "PrivateLobby"),
        ("control", "NOT night_shift", "Ranked"),
    ):
        con.execute(
            f"CREATE OR REPLACE TEMP TABLE players AS SELECT *, '{mode}' AS match_mode FROM all_players WHERE {rows_are}"
        )
        chosen = select_matches(con, "players", min_badge=RANK_LEVELS["Ascendant"], patch_start=THREE_LANES)
        four_lanes = """SELECT match_id FROM players GROUP BY match_id
            HAVING any_value(len(list_distinct(list_filter("objectives.team_objective"::VARCHAR[], lambda x: x LIKE 'Tier1%')))) <> 3"""
        kept_ids = (chosen.private_lobby | chosen.main) - (old := {m for (m,) in con.execute(four_lanes).fetchall()})
        drops[name] = {**chosen.drops, "four lanes": len(old & (chosen.private_lobby | chosen.main))}
        write_parquet(con, training_rows(con, kept_ids, big_days, []), out / f"{name}_rows.parquet")
    return drops


def periods(out: Path) -> dict[int, str]:
    """For each match whose dump file has a control: the mode of that control, Unranked or Ranked."""
    con = duckdb.connect()
    con.execute(
        f"CREATE TABLE f AS SELECT DISTINCT match_id, match_mode::VARCHAR AS real_mode, filename FROM read_parquet('{out}/[0-9]*.parquet', filename = true)"
    )
    con.execute(f"CREATE TABLE c AS SELECT DISTINCT match_id FROM read_parquet('{out}/control_rows.parquet')")
    con.execute(
        "CREATE TABLE modes AS SELECT filename, any_value(real_mode) AS mode FROM f JOIN c USING (match_id) GROUP BY filename"
    )
    return dict(
        con.execute("SELECT match_id, any_value(mode) FROM f JOIN modes USING (filename) GROUP BY match_id").fetchall()
    )


# Measure


class Sample:
    """Rows with the model's logit z, and bootstrap draws of whole groups (series or matches)."""

    def __init__(
        self, rows: list[TrainingRow], model: Model, group: Callable[[int], str], edges: dict[int, float], seed: int = 0
    ) -> None:
        self.rows = rows
        self.t = np.array([r["t_s"] for r in rows])
        self.y = np.array([float(r["team0_won"]) for r in rows])
        self.z = np.array([logit(min(max(p, 1e-9), 1 - 1e-9)) for p in model.predict_rows(rows)])
        self.z += np.array([prior_logit(edges.get(r["match_id"], 0.0), r["t_s"]) for r in rows])
        self.groups, self.group = np.unique([group(r["match_id"]) for r in rows], return_inverse=True)
        self.matches = len({r["match_id"] for r in rows})
        n = len(self.groups)
        self.draws = np.random.default_rng(seed).multinomial(n, np.full(n, 1 / n), DRAWS).astype(float)

    def slopes(self) -> Slopes:
        return {name: self.slope((self.t >= start) & (self.t < stop)) for name, (start, stop) in BUCKETS.items()}

    def slope(self, mask: np.ndarray) -> np.ndarray:
        """The slope on all rows, then on each draw. A favourite of |z| counts the same on either
        side, so the rows are put in BINS bins of |z|, and all draws are fitted at once."""
        size, won = np.abs(self.z[mask]), np.where(self.z >= 0, self.y, 1 - self.y)[mask]
        edges = np.quantile(size, np.linspace(0, 1, BINS + 1))
        at = np.clip(np.searchsorted(edges, size, side="right") - 1, 0, BINS - 1)
        center = np.bincount(at, size, BINS) / np.maximum(np.bincount(at, minlength=BINS), 1)

        def per_draw(values: np.ndarray) -> np.ndarray:
            by_group = csr_matrix((values, (self.group[mask], at)), (len(self.groups), BINS))
            return np.vstack([np.bincount(at, values, BINS), self.draws @ by_group])

        rows, wins = per_draw(np.ones(len(size))), per_draw(won)
        slope = np.ones(len(rows))
        for _ in range(40):  # Newton steps
            p = expit(slope[:, None] * center)
            step = ((wins - rows * p) @ center) / ((rows * p * (1 - p)) @ center**2)
            slope += np.clip(step, -0.5, 0.5)
            if np.abs(step).max() < 1e-8:
                break
        return slope

    def knot_slopes(self) -> np.ndarray:
        """One slope at each knot before 40 min, linear in between, 1 from there on."""
        basis = time_basis(self.t)
        x = basis[:, FITTED] * self.z[:, None]
        rest = np.delete(basis, FITTED, axis=1).sum(axis=1) * self.z
        slopes = np.ones(len(FITTED))
        for _ in range(50):
            p = expit(x @ slopes + rest)
            step = np.linalg.solve((x * (p * (1 - p))[:, None]).T @ x, x.T @ (self.y - p))
            slopes += np.clip(step, -1, 1)
            if np.abs(step).max() < 1e-8:
                break
        return slopes

    def corrected(self) -> np.ndarray:
        """The logit with the correction in use."""
        return self.z * (time_basis(self.t) @ np.array(NIGHT_SHIFT_SLOPES))

    def log_loss(self, z: np.ndarray) -> np.ndarray:
        """Log loss of each row for the logit z."""
        return np.logaddexp(0, z) - self.y * z

    def log_loss_gain(self) -> tuple[float, float, float]:
        """Log loss the correction saves per row, with its 95% interval over groups."""
        saved = self.log_loss(self.z) - self.log_loss(self.corrected())
        n = len(self.groups)
        total, count = np.bincount(self.group, saved, n), np.bincount(self.group, minlength=n)
        draws = (self.draws @ total) / (self.draws @ count)
        return (float(saved.mean()), *np.quantile(draws, (0.025, 0.975)))


def with_interval(values: np.ndarray, sign: str = "") -> str:
    low, high = np.quantile(values[1:], (0.025, 0.975))
    return f"{values[0]:{sign}.2f} [{low:{sign}.2f}, {high:{sign}.2f}]"


def reliability(sample: Sample, z: np.ndarray) -> list[tuple[int, float, float]]:
    """Per 10 points of the favourite's shown %: rows, mean %, share won."""
    p = expit(np.abs(z))
    won = np.where(z >= 0, sample.y, 1 - sample.y)
    bins = np.minimum((10 * p).astype(int), 9)
    return [
        (int((bins == b).sum()), float(p[bins == b].mean()), float(won[bins == b].mean()))
        if (bins == b).any()
        else (0, 0.0, 0.0)
        for b in range(5, 10)
    ]


def favourites(sample: Sample) -> str:
    """How often favourites above 60% in the deciding bucket win, against what they are shown."""
    p, (start, stop) = expit(np.abs(sample.z)), BUCKETS[DECIDES]
    keep = (sample.t >= start) & (sample.t < stop) & (p > 0.6)
    won = np.where(sample.z >= 0, sample.y, 1 - sample.y)
    return f"shown at {p[keep].mean():.1%} on average and won {won[keep].mean():.1%}"


def report(
    out: Path, series: dict[int, str], known: set[int], model: Model, history: Path, drops: dict[str, dict[str, int]]
) -> str:
    games = read_history(history)
    edges = dict(zip((g.match_id for g in games), walk_forward(games)))
    period = periods(out)
    ns_rows, control_rows = (read_rows(out / f"{name}_rows.parquet") for name in ("night_shift", "control"))

    def night_shift(rows: list[TrainingRow]) -> Sample:
        return Sample(rows, model, lambda match_id: series[match_id], edges)

    def public(rows: list[TrainingRow]) -> Sample:
        return Sample(rows, model, str, {}, seed=1)

    def month(row: TrainingRow) -> str:
        return f"{row['start_time']:%Y-%m}"

    samples = {}
    for name, modes in (
        ("all months (decides)", ("Unranked", "Ranked")),
        ("before Ranked", ("Unranked",)),
        ("Ranked", ("Ranked",)),
    ):
        samples[name] = (
            night_shift([r for r in ns_rows if period.get(r["match_id"]) in modes]),
            public([r for r in control_rows if period[r["match_id"]] in modes]),
        )
    slopes = {name: (ns.slopes(), control.slopes()) for name, (ns, control) in samples.items()}
    ns_all, control_all = slopes["all months (decides)"]
    effect = ns_all[DECIDES] - control_all[DECIDES]

    months = {
        mode: sorted({month(r) for r in control_rows if period[r["match_id"]] == mode})
        for mode in ("Unranked", "Ranked")
    }
    sides = {"Unranked": months["Unranked"][-3:], "Ranked": months["Ranked"][:3]}
    switch = {
        mode: public([r for r in control_rows if period[r["match_id"]] == mode and month(r) in sides[mode]]).slopes()[
            DECIDES
        ]
        for mode in sides
    }
    moved = abs(switch["Ranked"][0] - switch["Unranked"][0])

    before_ns, before_control = samples["before Ranked"]
    fitted = before_ns.knot_slopes() / before_control.knot_slopes()
    ranked_from = min(r["start_time"] for r in control_rows if period[r["match_id"]] == "Ranked")
    ranked_months = [r for r in ns_rows if r["start_time"] >= ranked_from]
    test, seen = (
        night_shift([r for r in ranked_months if (r["match_id"] in known) == is_known]) for is_known in (False, True)
    )

    dropped = "; ".join(
        f"{name.replace('_', ' ')}: " + ", ".join(f"{n:,} {step}" for step, n in steps.items() if n)
        for name, steps in drops.items()
    )
    lines = [
        "# Night Shift calibration",
        "",
        "Built by `uv run python -m deadlock_winprob.night_shift_report`, which also states the rules, fixed before any",
        "slope was seen. A slope of 1 is right; above 1 means the % should be further from 50.",
        "",
        f"- Night Shift: {len({r['match_id'] for r in ns_rows})} games on the three-lane map, "
        f"{len({r['match_id'] for r in ns_rows if r['match_id'] not in period})} of them without a control in their dump file and left out of the comparison.",
        f"- Control: {len({r['match_id'] for r in control_rows}):,} public matches, both teams Ascendant or higher, Unranked until "
        f"{max(r['start_time'] for r in control_rows if period[r['match_id']] == 'Unranked'):%Y-%m-%d} and Ranked from {ranked_from:%Y-%m-%d}.",
        f"- Dropped, {dropped}.",
        "",
        f"## Slope at {DECIDES}",
        "",
        "| months | games | Night Shift | control | difference |",
        "|---|---|---|---|---|",
    ]
    for name, (ns, control) in slopes.items():
        lines.append(
            f"| {name} | {samples[name][0].matches} | {with_interval(ns[DECIDES])} | {with_interval(control[DECIDES])} | {with_interval(ns[DECIDES] - control[DECIDES], '+')} |"
        )
    ns, control = samples["all months (decides)"]
    lines += [
        "",
        f"In those minutes, favourites above 60% were {favourites(ns)} on Night Shift. In the control they were {favourites(control)}.",
        "",
        "All months, by game time, with the player ratings that a Night Shift game shows until 10:00:",
        "",
        "| game time | Night Shift | control | difference |",
        "|---|---|---|---|",
        *(
            f"| {b} | {with_interval(ns_all[b])} | {with_interval(control_all[b])} | {with_interval(ns_all[b] - control_all[b], '+')} |"
            for b in BUCKETS
            if b != DECIDES
        ),
        "",
        f"Where the control goes from Unranked to Ranked, its slope goes from {switch['Unranked'][0]:.2f} ({sides['Unranked'][0]} to {sides['Unranked'][-1]}) "
        f"to {switch['Ranked'][0]:.2f} ({sides['Ranked'][0]} to {sides['Ranked'][-1]}). The gap, {moved:.2f}, is {'under' if moved < effect[0] / 2 else 'NOT under'} half of the difference ({effect[0] / 2:.2f}).",
        "",
        "## Test of the correction",
        "",
        f"Fitted on the {before_ns.matches} games before Ranked, as Night Shift over control: "
        + ", ".join(f"{x:.2f} at {KNOTS_S[i] // 60} min" for i, x in zip(FITTED, fitted))
        + ", and 1 from 40 min. In use: "
        + ", ".join(f"{x:.2f}" for x in NIGHT_SHIFT_SLOPES[: len(FITTED)])
        + ".",
        "",
        "| games | series | log loss before | gain [95% interval] | ECE before | ECE after |",
        "|---|---|---|---|---|---|",
    ]
    for name, sample in (
        (f"{test.matches} newer games (decides)", test),
        (f"{seen.matches} known games, looked at before", seen),
    ):
        loss = sample.log_loss(sample.z).mean()
        gain, low, high = sample.log_loss_gain()
        ece = [expected_calibration_error(sample.y, expit(z)) for z in (sample.z, sample.corrected())]
        lines.append(
            f"| {name} | {len(sample.groups)} | {loss:.4f} | {gain:+.4f} [{low:+.3f}, {high:+.3f}] | {ece[0]:.3f} | {ece[1]:.3f} |"
        )
    lines += [
        "",
        f"The favourite on the {test.matches} newer games:",
        "",
        "| shown | before: mean %, won (rows) | corrected: mean %, won (rows) |",
        "|---|---|---|",
    ]
    for i, (a, b) in enumerate(zip(reliability(test, test.z), reliability(test, test.corrected()))):
        cells = [f"{shown:.1%}, {won:.1%} ({n})" for n, shown, won in (a, b)]
        lines.append(f"| {50 + 10 * i} to {60 + 10 * i}% | {cells[0]} | {cells[1]} |")
    lines += [
        "",
        "## Limits",
        "",
        "- The size comes from games on older patches and has a wide interval. A gain on the newer games says that it helps, not that it is the best size.",
        "- Slopes go back to 1 at 40 min because very few games last that long; the odds stay somewhat cautious there.",
        "- The values are frozen. The next check is on the first events of January 2027.",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure the model's calibration on Night Shift games.")
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--history", type=Path, default=DEFAULT_HISTORY)
    parser.add_argument("--listed", type=Path, default=Path("docs/dlns-match-ids.csv"))
    parser.add_argument("--model", type=Path, default=Path("models/model.json"))
    parser.add_argument("--out", type=Path, default=Path("docs/night-shift-calibration.md"))
    args = parser.parse_args()
    series = night_shift_series(args.history, args.listed)
    folder = args.data_dir / "night-shift"
    fetch(folder, sorted(series))
    drops = build(folder, sorted(series))
    known = {r["match_id"] for r in read_rows(args.data_dir / "private_lobby.parquet")} & set(series)
    args.out.write_text(report(folder, series, known, load(args.model), args.history, drops), encoding="utf-8")
    print(args.out.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
