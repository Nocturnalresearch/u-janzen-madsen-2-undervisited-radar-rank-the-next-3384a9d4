#!/usr/bin/env python3
"""Steady Signal — Undervisited Radar: Rank the Next Roblox Breakout.

Offline forecaster (Python 3.13 standard library only). Reads one Roblox
game snapshot JSON and writes a ranked shortlist of the eligible games
(visits < 25,000) most likely to reach 100,000 visits within 30 days.

Method (see README.md): despike each game's 14-day daily-visits series,
fit a log-linear trend, damp the growth (0.65), project 30 days forward,
keep games whose predicted total clears 110,000, and cap the pick count
by the platform-wide drift measured on established games.

Interface: reads /input/<id>.in, writes /output/<id>.out
(or MAKEFUN_INPUT_DIR / MAKEFUN_OUTPUT_DIR when set). Also accepts two
optional command-line arguments: an input file path and an output path.
Deterministic: no clock, no randomness, no network.
"""

import json
import math
import os
import sys

ELIGIBLE_MAX = 25000          # a game is eligible only below this visit count
BREAKOUT_LINE = 100000        # breakout threshold (informational)
CUTOFF = 110000               # predicted-total cutoff (10% safety margin)
DAMPING = 0.65                # observed growth damps to ~0.65 of itself
SPIKE_FACTOR = 3.0            # drop days above 3x the median daily count
MIN_DAYS_FOR_SLOPE = 5        # fewer surviving days -> slope forced to 0
HORIZON_DAYS = 30             # projection horizon


def median(values):
    """Median of a list of numbers; 0.0 for an empty list."""
    if not values:
        return 0.0
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def log_trend(pairs):
    """Least-squares fit of log(count + 1) against day index.

    `pairs` is a list of (day_index, count) with count > 0. Day indices are
    the ORIGINAL snapshot indices (a dropped spike day does not shift the
    later days). Returns (slope, intercept) or None when there are no pairs.
    """
    if not pairs:
        return None
    n = len(pairs)
    mean_x = sum(p[0] for p in pairs) / n
    mean_y = sum(math.log(p[1] + 1) for p in pairs) / n
    sxx = sum((p[0] - mean_x) ** 2 for p in pairs)
    if sxx == 0:
        return 0.0, mean_y
    sxy = sum((p[0] - mean_x) * (math.log(p[1] + 1) - mean_y) for p in pairs)
    slope = sxy / sxx
    return slope, mean_y - slope * mean_x


def clean_daily(daily):
    """Sanitize a daily-visits series: non-numeric or non-finite counts
    become 0, and negative counts are clamped to 0."""
    cleaned = []
    for c in daily:
        if isinstance(c, bool) or not isinstance(c, (int, float)):
            cleaned.append(0)
        elif not math.isfinite(c) or c < 0:
            cleaned.append(0)
        else:
            cleaned.append(c)
    return cleaned


def valid_visits(value):
    """True when `value` is a finite number usable as a visit count."""
    return (not isinstance(value, bool)
            and isinstance(value, (int, float))
            and math.isfinite(value))


def platform_drift(games):
    """Median log-trend slope across established games (visits >= 25,000).

    Measures whether the whole platform is rising or falling that week.
    Falls back to 0.0 when the snapshot has no established games.
    """
    slopes = []
    for game in games:
        try:
            visits = game.get("visits")
            if not valid_visits(visits) or visits < ELIGIBLE_MAX:
                continue
            daily = clean_daily(game.get("daily_visits") or [])
            fit = log_trend([(i, c) for i, c in enumerate(daily) if c > 0])
            if fit is not None:
                slopes.append(fit[0])
        except (TypeError, ValueError, AttributeError):
            continue
    return median(slopes) if slopes else 0.0


def predicted_total(game):
    """Predicted total visits 30 days after the snapshot, or None.

    Returns None when the game has no usable daily-visits signal.
    """
    raw = game.get("daily_visits") or []
    if not isinstance(raw, list) or not raw:
        return None
    daily = clean_daily(raw)
    nonzero = [c for c in daily if c > 0]
    if not nonzero:
        return None

    med = median(nonzero)
    # Despike: drop one-day viral spikes above 3x the median, keeping the
    # original day indices for the trend fit.
    surviving = [(i, c) for i, c in enumerate(daily)
                 if 0 < c <= SPIKE_FACTOR * med]
    if len(surviving) < 3:
        level = med
        slope = 0.0
    else:
        fit = log_trend(surviving)
        if fit is None:
            return None
        slope, intercept = fit
        if len(surviving) < MIN_DAYS_FOR_SLOPE:
            # Short histories are not trusted: flat projection from the
            # median level. Never let a 2-point slope drive the ranking.
            slope = 0.0
            level = med
        else:
            last_index = len(daily) - 1
            level = math.exp(intercept + slope * last_index)

    g = DAMPING * slope
    if abs(g) < 1e-12:
        added = HORIZON_DAYS * level
    else:
        added = level * sum(math.exp(g * k) for k in range(1, HORIZON_DAYS + 1))
    return game["visits"] + added


def pick_cap(drift):
    """How many picks to allow, by platform drift."""
    if drift >= 0.02:
        return 10
    if drift >= -0.005:
        return 8
    if drift >= -0.018:
        return 4
    return 3


def rank_snapshot(snapshot):
    """Rank eligible games by predicted total; return the pick list."""
    games = snapshot.get("games") or []
    if not isinstance(games, list):
        return []
    drift = platform_drift(games)
    cap = pick_cap(drift)

    scored = []
    for game in games:
        try:
            if not isinstance(game, dict):
                continue
            game_id = game.get("id")
            visits = game.get("visits")
            if game_id is None or not valid_visits(visits):
                continue
            if visits >= ELIGIBLE_MAX:
                continue
            total = predicted_total(game)
            if total is None:
                continue
            scored.append((total, game_id))
        except (TypeError, ValueError, AttributeError, KeyError):
            continue

    scored.sort(key=lambda item: (-item[0], item[1]))
    ranked = [game_id for total, game_id in scored if total >= CUTOFF]
    return ranked[:cap]


def process_file(input_path, output_path):
    """Process one snapshot file; never crash, write an empty list on failure."""
    ranked = []
    try:
        with open(input_path, "r", encoding="utf-8") as handle:
            snapshot = json.load(handle)
        if isinstance(snapshot, dict):
            ranked = rank_snapshot(snapshot)
    except (OSError, ValueError):
        ranked = []
    with open(output_path, "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"ranked": ranked}, separators=(",", ":")) + "\n")


def main(argv):
    if len(argv) >= 3:
        process_file(argv[1], argv[2])
        return 0
    input_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    output_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(output_dir, exist_ok=True)
    try:
        names = sorted(os.listdir(input_dir))
    except OSError:
        return 0
    for name in names:
        if not name.endswith(".in"):
            continue
        case_id = name[:-3]
        process_file(os.path.join(input_dir, name),
                     os.path.join(output_dir, case_id + ".out"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
