"""Pure statistics for grouping: residuals, JS divergence, scan, historical z.

Dimension scoring, empirical-Bayes re-ranking, and drill/stop gates were removed in card 2.
"""

from __future__ import annotations

import math

from . import qualify, windows
from .ops import additive, divisive


def excess(share, n):
    """How far the top group's share is above an even split: 0 = even, 1 = it carries everything."""
    if share is None or not n or n < 2:
        return None
    return (share - 1 / n) / (1 - 1 / n)


def excess_over(share, expected):
    """excess() with the expected share given."""
    if share is None or expected is None or expected >= 1:
        return None
    return (share - expected) / (1 - expected)


def js(p, q) -> float:
    """Jensen-Shannon divergence with log base 2 (0 = same distribution, 1 = no overlap)."""
    sp, sq = math.fsum(p), math.fsum(q)
    if sp <= 0 or sq <= 0:
        return 0.0
    p = [x / sp for x in p]
    q = [x / sq for x in q]
    out = 0.0
    for a, b in zip(p, q):
        m = (a + b) / 2
        if a > 0:
            out += 0.5 * a * math.log2(a / m)
        if b > 0:
            out += 0.5 * b * math.log2(b / m)
    return max(out, 0.0)


def is_ratio(ws, metric):
    return ws.metrics[metric].get("kind") == "ratio"


def op_for(ws, metric):
    return divisive if is_ratio(ws, metric) else additive


def value_field(ws, metric):
    return "total" if is_ratio(ws, metric) else "delta"


def surprise(ws, metric, seg: dict) -> float:
    keys = list(seg)
    if is_ratio(ws, metric):
        return js([abs(seg[k][0]) for k in keys], [abs(seg[k][2]) for k in keys]) + \
            js([abs(seg[k][1]) for k in keys], [abs(seg[k][3]) for k in keys])
    return js([abs(seg[k][0]) for k in keys], [abs(seg[k][1]) for k in keys])


def decompose(ws, metric, dim, base, cur, filters):
    seg = ws.segments(metric, dim, base, cur, filters)
    return seg, op_for(ws, metric).decompose(seg, label=dim)


def public(c: dict) -> dict:
    return {k: v for k, v in c.items() if not k.startswith("_")}


def sizes(ws, metric, dim, cur, filters, res) -> tuple:
    """({group: size}, unit) in the current period."""
    m = ws.metrics[metric]
    if is_ratio(ws, metric):
        den = ws.metrics[m["denominator"]]
        if "measure" not in den:
            return {x["key"]: x["den_cur"] for x in res["segments"]}, "denominator"
        name = den["measure"]
    else:
        name = m["measure"]
    s, unit = ws.group_size(name, cur, [dim], filters)
    return {str(k): float(v) for k, v in s.items()}, unit


def residuals(r: dict) -> dict:
    """An additive group's change beyond growing like all the other groups together."""
    tb, td = r.get("total_base") or 0.0, r.get("total_delta") or 0.0
    out = {}
    for x in r["segments"]:
        rb, rd = tb - x["base"], td - x["delta"]
        g = rd / rb if rb else (td / tb if tb else 0.0)
        out[x["key"]] = x["delta"] - x["base"] * g
    return out


def segment_history(ws, metric, dim, filters, pairs) -> dict:
    """Past residual (amount) or contribution (ratio) values per group."""
    out: dict = {}
    for w, b in pairs:
        try:
            _, r = decompose(ws, metric, dim, b, w, filters)
        except ValueError:
            continue
        vals = residuals(r) if not is_ratio(ws, metric) else {x["key"]: x["total"] for x in r["segments"]}
        for k, v in vals.items():
            out.setdefault(k, []).append(v)
    return out


SCAN_RUNS = (2, 3, 4)


def _daily_groups(ws, metric, dim, w, filters):
    """Day-by-day group values of an additive metric over a window, oldest first."""
    import pandas as pd
    name = ws.metrics[metric]["measure"]
    if not ws._additive_by_day(name):
        return None
    cols = [ws.column(name, dim)]
    fcols = {ws.column(name, k): v for k, v in (filters or {}).items()}
    f = ws._daily_frame(name, cols, fcols)
    out = []
    for i in range((w[1] - w[0]).days + 1):
        day = pd.Timestamp(w[0]) + pd.Timedelta(days=i)
        row = f.loc[day] if day in f.index else None
        out.append({str(k): (0.0 if row is None or pd.isna(row[k]) else float(row[k])) for k in f.columns})
    return out


def p_for_z(z: float) -> float:
    """Two-sided normal tail probability of a z score."""
    return math.erfc(abs(z) / math.sqrt(2))


def z_for_p(p: float, sign: float) -> float:
    """Inverse of p_for_z, with the sign of `sign`."""
    lo, hi = 0.0, 40.0
    for _ in range(100):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if p_for_z(mid) > p else (lo, mid)
    return math.copysign((lo + hi) / 2, sign)


def scan(ws, metric, dim, w, b, filters) -> dict | None:
    """Strongest run of consecutive days in each group's residual change."""
    cd, bd = _daily_groups(ws, metric, dim, w, filters), _daily_groups(ws, metric, dim, b, filters)
    if cd is None or bd is None or len(cd) != len(bd) or len(cd) < max(SCAN_RUNS) + 1:
        return None
    keys = sorted(set().union(*cd, *bd))
    tb = {k: math.fsum(x.get(k, 0.0) for x in bd) for k in keys}
    td = {k: math.fsum(x.get(k, 0.0) for x in cd) - tb[k] for k in keys}
    B, Dt = math.fsum(tb.values()), math.fsum(td.values())
    keep = [i for i, day in enumerate(windows.days(w)) if day not in ws.exclude_days]
    out = {}
    for k in keys:
        rb, rd = B - tb[k], Dt - td[k]
        g = rd / rb if rb else 0.0
        r = [cd[i].get(k, 0.0) - bd[i].get(k, 0.0) - bd[i].get(k, 0.0) * g for i in keep]
        best = 0.0
        for n in SCAN_RUNS:
            for i in range(len(r) - n + 1):
                v = math.fsum(r[i:i + n])
                if abs(v) > abs(best):
                    best = v
        out[k] = best
    return out


def annotate(ws, metric, dim, base, cur, filters, res, pairs) -> None:
    """Add z (against the group's own history), n and residual change to every row, in place."""
    vf = value_field(ws, metric)
    hist = segment_history(ws, metric, dim, filters, pairs) if pairs else {}
    n, unit = sizes(ws, metric, dim, cur, filters, res)
    res_now = residuals(res) if not is_ratio(ws, metric) else None
    if res_now is not None:
        tb = res.get("total_base")
        for x in res["segments"]:
            x["residual"] = res_now[x["key"]]
            x["base_share"] = x["base"] / tb if tb else None
    now_scan = scan(ws, metric, dim, cur, base, filters) if res_now is not None else None
    hist_scan: dict = {}
    if now_scan is not None:
        for w, b in pairs:
            sc = scan(ws, metric, dim, w, b, filters)
            for k, v in (sc or {}).items():
                hist_scan.setdefault(k, []).append(v)
    for x in res["segments"]:
        q = qualify.unusualness(hist.get(x["key"], []), x["residual"] if res_now is not None else x[vf])
        x["z_week"], x["z_method"], x["history_n"] = q["robust_z"], q["z_method"], q["history_n"]
        x["z"] = x["z_week"]
        x["n"], x["n_unit"] = n.get(x["key"], 0.0), unit
        if now_scan is not None and x["key"] in now_scan:
            qs = qualify.unusualness(hist_scan.get(x["key"], []), now_scan[x["key"]])
            x["z_run"], x["run_change"] = qs["robust_z"], now_scan[x["key"]]
            if qs["robust_z"] is not None:
                zr = z_for_p(min(1.0, 2 * p_for_z(qs["robust_z"])), qs["robust_z"])
                x["z_run_corrected"] = zr
                if x["z"] is None or abs(zr) > abs(x["z"]):
                    x["z"], x["z_from"] = zr, "run_of_days"
