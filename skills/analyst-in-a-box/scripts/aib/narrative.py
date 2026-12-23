"""Single-mean changepoint on a paired daily gap series.

The split that minimises the within-segment sum of squares is the
maximum-likelihood single change point for a shift in mean under normal
errors. Source: D. V. Hinkley (1970), "Inference about the change-point in
a sequence of random variables", Biometrika 57(1); the binary-segmentation
use of it in R. Killick, P. Fearnhead & I. A. Eckley (2012), JASA 107(500).
"""

from __future__ import annotations

import datetime as dt
import math
import statistics

REQUIRED_COLUMNS = ("day", "cur_value", "base_value")


def _header_keys(rows) -> set[str]:
    keys: set[str] = set()
    for row in rows or []:
        if isinstance(row, dict):
            keys.update(row)
    return keys


def _finite_number(value):
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _iso_day(value) -> str | None:
    if value is None:
        return None
    text = str(value)
    try:
        return dt.date.fromisoformat(text).isoformat()
    except ValueError:
        return None


def onset(rows):
    """Least-squares single mean-shift on gap = cur_value - base_value.

    Input rows use the fixed header day / cur_value / base_value. Missing
    required columns return only ``missing_columns``. Otherwise the result
    always carries candidate_day, mean_before, mean_after, shift_in_sd,
    n_days, missing_columns and missing_points. There is no size gate and no
    minimum number of days beyond what the arithmetic needs: a split needs one
    point on each side, so two valid days are enough. The caller chooses the
    rows (the window); nothing here defaults or infers a window length.

    When fewer than two valid days exist, nothing is judged and nothing is
    blocked: missing_points says how many points are missing on each side
    (the earliest valid day counts as the "before" side), and n_days is
    handed back as counted. With only two valid days the fit is exact
    (residual 0), so that candidate day carries no statistical weight: read
    n_days before relying on it.
    """
    missing = [name for name in REQUIRED_COLUMNS if name not in _header_keys(rows)]
    if missing:
        return {"missing_columns": missing}

    points = []
    for row in rows:
        day = _iso_day(row.get("day"))
        cur = _finite_number(row.get("cur_value"))
        base = _finite_number(row.get("base_value"))
        if day is None or cur is None or base is None:
            continue
        points.append((day, cur - base))
    points.sort(key=lambda item: item[0])
    days = [day for day, _ in points]
    gaps = [gap for _, gap in points]
    n = len(gaps)
    blank = {
        "candidate_day": None,
        "mean_before": None,
        "mean_after": None,
        "shift_in_sd": None,
        "n_days": n,
        "missing_columns": [],
        "missing_points": {"before": max(0, 1 - n), "after": max(0, 2 - max(n, 1))},
    }
    if n < 2:
        return blank

    best = None
    for k in range(1, n):
        left, right = gaps[:k], gaps[k:]
        mean_left, mean_right = statistics.fmean(left), statistics.fmean(right)
        sse = math.fsum((x - mean_left) ** 2 for x in left) + math.fsum(
            (x - mean_right) ** 2 for x in right
        )
        if best is None or sse < best[0]:
            best = (sse, k, mean_left, mean_right)
    sse, k, mean_before, mean_after = best
    sd = math.sqrt(sse / max(n - 2, 1))
    shift = (mean_after - mean_before) / sd if sd else None
    return {
        "candidate_day": days[k],
        "mean_before": mean_before,
        "mean_after": mean_after,
        "shift_in_sd": shift,
        "n_days": n,
        "missing_columns": [],
        "missing_points": {"before": 0, "after": 0},
    }

