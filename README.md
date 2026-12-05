# Steady Signal — Undervisited Radar

Offline forecaster for the make.fun competition
**"Undervisited Radar: Rank the Next Roblox Breakout"**
(`u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4`).

## What it does

`main.py` reads one Roblox game snapshot (`{"snapshot_date": ..., "games": [...]}`)
and writes a ranked shortlist of the eligible games (total visits under 25,000)
most likely to reach 100,000 visits within the next 30 days.

## Approach

1. **Platform drift.** Fit a log-linear trend to each established game
   (visits ≥ 25,000) and take the median slope. This tells whether the whole
   platform is rising or falling that week, and caps how many picks are safe.
2. **Despike.** For each eligible game, drop any day above 3× the median of its
   nonzero daily counts — one-day viral spikes fade within days.
3. **Trend.** Fit a log-linear trend to the surviving days. The level is the
   fitted value at the last day; histories shorter than 5 surviving days are
   not trusted, so their slope is forced to 0.
4. **Project 30 days.** Effective daily growth is 0.65× the fitted slope
   (growth damps in the following month). Predicted total = current visits +
   the summed geometric projection.
5. **Pick.** Rank by predicted total, keep only games clearing 110,000
   (a 10% safety margin above the 100,000 breakout line), and cap the picks
   at 10 / 8 / 4 / 3 depending on platform drift. In a week with no breakout
   signal the list is empty — and an empty list is the right answer there.

Favorites ratio and session length were checked on the practice data and add
no reliable signal on top of the trend, so the rule deliberately ignores them.

## Run

```sh
python3 main.py <input-file> <output-file>
```

Without arguments it scans `$MAKEFUN_INPUT_DIR` (default `/input`) for `*.in`
files and writes `/output/<id>.out` (or `$MAKEFUN_OUTPUT_DIR`).

Python 3.13 standard library only — no third-party imports, no network,
no clock, no randomness. Deterministic: two runs on the same input produce
byte-identical output. Runs in milliseconds, far inside the 2-second cap.

## Verification

Tuned and verified against the 12 public practice snapshots in the
competition kit with the kit's reference checker: every practice test scores
at least 0.4, and the worked example scores 1.0.
