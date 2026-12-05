#!/usr/bin/env python3
"""Steady Signal — Undervisited Radar: rank the next Roblox breakout.

Reads one Roblox game snapshot (JSON) and writes a ranked shortlist of the
eligible games (visits < 25,000) most likely to reach 100,000 visits within
the 30 days after the snapshot.

Method (plain arithmetic, stdlib only, no network, no clock, no randomness):
  1. Platform drift: median log-trend slope across established games
     (visits >= 25,000) — tells whether the whole platform is rising or
     falling that week.
  2. Per eligible game: despike one-day viral spikes (drop days > 3x the
     median nonzero daily count), fit a log-linear trend to the surviving
     days, ignore slopes from fewer than 5 surviving days (new launches
     look explosive but flatline).
  3. Project 30 days with damped growth (0.65 x slope), rank by predicted
     total visits, keep only predictions >= 110,000, and cap the list size
     by the platform drift (fewer picks in a quiet week).

Interface: reads /input/<id>.in (or MAKEFUN_INPUT_DIR), writes
/output/<id>.out (or MAKEFUN_OUTPUT_DIR). Also accepts two optional
command-line arguments: an input file path and an output file path.
"""

import json
import math
import os
import sys

ELIGIBLE_MAX_VISITS = 25000
BREAKOUT_VISITS = 100000
CUTOFF = 110000.0          # 10% safety margin above the breakout line
DAMPING = 0.65             # observed growth damps to ~0.65 of itself
PROJECTION_DAYS = 30
SPIKE_FACTOR = 3.0         # drop days above 3x the median nonzero count
MIN_DAYS_FOR_SLOPE = 5     # fewer surviving days -> slope forced to 0
MIN_DAYS_FOR_FIT = 3       # fewer surviving days -> level = median, slope 0


def median(values):
    """Median of a non-empty list of numbers."""
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def log_linregress(xs, ys):
    """Least-squares slope and intercept of ys against xs.

    Returns (slope, intercept). With fewer than 2 points, or a degenerate
    x spread, returns (0.0, ys[0] if ys else 0.0).
    """
    n = len(xs)
    if n == 0:
        return 0.0, 0.0
    if n == 1:
        return 0.0, float(ys[0])
    sx = sum(xs)
    sy = sum(ys)
    sxx = sum(x * x for x in xs)
    sxy = sum(x * y for x, y in zip(xs, ys))
    denom = n * sxx - sx * sx
    if denom == 0:
        return 0.0, sy / n
    slope = (n * sxy - sx * sy) / denom
    intercept = (sy - slope * sx) / n
    return slope, intercept


def platform_drift(games):
    """Median log-trend slope across established games (visits >= 25,000)."""
    slopes = []
    for game in games:
        try:
            visits = game.get("visits")
            daily = game.get("daily_visits") or []
            if (isinstance(visits, bool)
                    or not isinstance(visits, (int, float))
                    or (isinstance(visits, float)
                        and not math.isfinite(visits))):
                continue
            if visits < ELIGIBLE_MAX_VISITS:
                continue
            if not isinstance(daily, (list, tuple)):
                continue
            # Sanitize like predicted_total: non-finite or non-numeric
            # counts become 0, negatives clamp to 0, positions preserved.
            clean = []
            for value in daily:
                if (isinstance(value, bool)
                        or not isinstance(value, (int, float))
                        or (isinstance(value, float)
                            and not math.isfinite(value))):
                    clean.append(0)
                else:
                    clean.append(max(0, int(value)))
            points = [(i, math.log(v + 1))
                      for i, v in enumerate(clean) if v > 0]
            if len(points) < 2:
                continue
            xs = [p[0] for p in points]
            ys = [p[1] for p in points]
            slope, _ = log_linregress(xs, ys)
            slopes.append(slope)
        except (TypeError, ValueError, AttributeError):
            continue
    # No established games in this snapshot: no measurable drift, so the
    # median is undefined — fall back to 0.0 instead of failing.
    return median(slopes) if slopes else 0.0


def predicted_total(game):
    """Predicted total visits 30 days after the snapshot, or None.

    Returns None when the game has no usable daily signal.
    """
    visits = game.get("visits")
    if isinstance(visits, bool) or not isinstance(visits, (int, float)):
        return None
    if isinstance(visits, float) and not math.isfinite(visits):
        return None
    raw_daily = game.get("daily_visits") or []
    if not isinstance(raw_daily, (list, tuple)):
        return None
    # Sanitize daily counts: non-finite or non-numeric values become 0
    # (the fit uses nonzero days only, so they are ignored) and negative
    # counts clamp to 0. Positions are preserved so later days keep their
    # day index. A corrupt count can never crash the run or poison a
    # projection.
    daily = []
    for value in raw_daily:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            daily.append(0)
        elif isinstance(value, float) and not math.isfinite(value):
            daily.append(0)
        else:
            daily.append(max(0, int(value)))

    nz = [v for v in daily if v > 0]
    if not nz:
        return None
    m = median(nz)

    # Despike: drop days above 3x the median nonzero count.
    kept = [(i, v) for i, v in enumerate(daily)
            if v > 0 and v <= SPIKE_FACTOR * m]
    if len(kept) < MIN_DAYS_FOR_FIT:
        level = m
        slope = 0.0
    else:
        xs = [i for i, _ in kept]
        ys = [math.log(v + 1) for _, v in kept]
        slope, intercept = log_linregress(xs, ys)
        # Level: fitted daily visits at the last day index of the series.
        last_index = len(daily) - 1
        level = math.exp(intercept + slope * last_index)
        if len(kept) < MIN_DAYS_FOR_SLOPE:
            slope = 0.0

    g = DAMPING * slope
    if abs(g) < 1e-12:
        added = PROJECTION_DAYS * level
    else:
        # level * (exp(g) + exp(2g) + ... + exp(30g)); clamp the exponent
        # so an extreme slope can never overflow.
        total = 0.0
        for k in range(1, PROJECTION_DAYS + 1):
            total += math.exp(min(k * g, 700.0))
        added = level * total
    return float(visits) + added


def pick_cap(drift):
    """Max picks allowed, by platform drift."""
    if drift >= 0.02:
        return 10
    if drift >= -0.005:
        return 8
    if drift >= -0.018:
        return 4
    return 3


def rank_snapshot(data):
    """Return the ranked list of game ids for one snapshot object."""
    games = data.get("games") if isinstance(data, dict) else None
    if not games:
        return []
    drift = platform_drift(games)
    cap = pick_cap(drift)

    scored = []
    for game in games:
        try:
            gid = game.get("id")
            visits = game.get("visits")
            if gid is None or visits is None:
                continue
            if int(visits) >= ELIGIBLE_MAX_VISITS:
                continue
        except (TypeError, ValueError, AttributeError):
            continue
        total = predicted_total(game)
        if total is None:
            continue
        if total >= CUTOFF:
            scored.append((total, str(gid)))

    # Highest predicted total first; id as a deterministic tie-break.
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [gid for _, gid in scored[:cap]]


def process_file(input_path, output_path):
    """Read one snapshot file, write its answer file."""
    ranked = []
    try:
        with open(input_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        ranked = rank_snapshot(data)
    except (OSError, ValueError):
        ranked = []
    payload = json.dumps({"ranked": ranked}, separators=(",", ":")) + "\n"
    out_dir = os.path.dirname(os.path.abspath(output_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(output_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(payload)


def main(argv):
    if len(argv) >= 3:
        process_file(argv[1], argv[2])
        return 0
    if len(argv) == 2:
        src = argv[1]
        base, _ = os.path.splitext(src)
        process_file(src, base + ".out")
        return 0
    input_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    output_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    try:
        names = sorted(os.listdir(input_dir))
    except OSError:
        names = []
    for name in names:
        if not name.endswith(".in"):
            continue
        case_id = name[:-3]
        process_file(os.path.join(input_dir, name),
                     os.path.join(output_dir, case_id + ".out"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
