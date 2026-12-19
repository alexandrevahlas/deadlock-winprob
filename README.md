# deadlock-winprob

A live win probability engine for Deadlock esports broadcasts. A model trained on match data from the deadlock-api Parquet dumps estimates, at any moment of a match, the probability that each team wins. It is evaluated on calibration as well as accuracy, so that a displayed 70% means the team wins about 70% of the time. During a broadcast the same feature code that was used for training reads the live event stream from the deadlock-api live-events server and updates the estimate as the match unfolds.

## Setup

Install [uv](https://docs.astral.sh/uv/). On macOS, LightGBM also needs the OpenMP runtime: `brew install libomp`.

```
uv run python -m deadlock_winprob.build_training_data   # data/ from the deadlock-api dump
uv run python -m deadlock_winprob.train_model           # models/ and docs/model-report.md
uv run pytest -q
```

## Data sources

- Match data: the [deadlock-api](https://deadlock-api.com) Parquet dumps and patch list.
- Deadlock Night Shift match ids (docs/dlns-match-ids.csv): [edl.gg](https://edl.gg) event pages, cross-checked with [dlns-stats.co.uk](https://dlns-stats.co.uk).
