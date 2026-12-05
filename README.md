# Steady Signal — Undervisited Radar

Ranks undervisited Roblox games by how likely they are to break out
(reach 100,000 visits within 30 days of the snapshot).

## Approach

A game breaks out by compounding, not by staying flat — so the forecaster
is a damped log-linear trend projection, with two traps removed:

1. **Despike.** Days above 3× the median nonzero daily count are dropped
   before fitting. One huge viral day that fades within days must not drive
   the ranking.
2. **Short histories are not trusted.** Games with fewer than 5 surviving
   days get a flat projection (slope 0). Two or three days of a new launch
   look explosive but almost always flatline.

On top of that:

- **Platform drift.** The median log-trend slope across established games
  (visits ≥ 25,000) measures whether the whole platform is rising or
  falling that week. It caps how many picks are made: up to 10 in a viral
  week, 8 in a normal week, 4 in a quiet week, 3 when the platform is
  falling. Extra wrong picks in a quiet week only dilute the score.
- **Projection.** Effective daily growth is 0.65 × the fitted log slope
  (growth damps in the following month). Predicted total = current visits
  + level × (exp(g) + … + exp(30g)). Only games predicted at ≥ 110,000
  (a 10% margin above the 100,000 breakout line) are picked — that margin
  is what keeps no-breakout weeks empty, and an empty list is the right
  answer there.
- Favorites ratio and session length were checked on the practice data
  and add no reliable signal on top of the trend, so they are not used.
  Names, creators, ids and dates carry no signal either.

## Usage

```sh
python3 main.py                       # reads /input/*.in, writes /output/*.out
python3 main.py snapshot.in answer.out  # single file
MAKEFUN_INPUT_DIR=/in MAKEFUN_OUTPUT_DIR=/out python3 main.py
```

Input: one JSON object `{"snapshot_date": "YYYY-MM-DD", "games": [...]}`,
each game with `id`, `name`, `creator`, `visits`, `favorites`,
`avg_session_min`, `days_since_release`, `daily_visits` (14 integers,
oldest first). Output: compact JSON `{"ranked": ["g123", ...]}` with at
most 10 eligible ids (visits < 25,000), likeliest first.

Deterministic (byte-identical outputs across runs), standard library only,
no network, no clock, no randomness. Runs in milliseconds on a few
hundred games — far inside the 2-second limit.
