"""The analysis as a state machine. Each step reads the state, adds to it, and names the next step.

frame -> quality -> qualify -> (horizontal -> vertical | second_sides | second_time) -> explain -> actions -> checks -> record

The model frames the question and talks to the user; every number below is computed here.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
from pathlib import Path

from . import judge, narrative, qualify, quality, search, windows
from .defaults import param
from .explain import World, dominant_term, external_checks, fit
from .ops import additive, divisive, growth_accounting, multiplicative, pvm, second_order
from .route import (
    based_on_inferred, combination_dimensions, explored_tail, has_families, is_drillable, reach_of, route_drill,
    route_preference,
)
from .validate import all_problems, data_problems
from .workspace import AuxiliarySourceSkipped, Workspace, label, shift_window, window

TRANSITIONS = [
    ("frame", "quality", "always"),
    ("quality", "qualify", "always; failed checks mark the data in doubt"),
    ("qualify", "second_sides", "the question compares two sides of a dimension"),
    ("qualify", "second_time", "the question compares this window's change with the previous window's"),
    ("qualify", "horizontal", "otherwise (first order)"),
    ("horizontal", "vertical", "always"),
    ("vertical", "explain", "always"),
    ("second_sides", "explain", "always"),
    ("second_time", "explain", "always"),
    ("explain", "actions", "always"),
    ("actions", "checks", "always"),
    ("checks", "record", "always; failed checks block the report"),
]


class RatioNotACount(ValueError):
    """A ratio that would print as zero in both periods although its top and bottom are above zero."""


def _ratio_not_a_count(ws, s):
    """Raise RatioNotACount, a plain sentence and no number, when the headline ratio would print as 0.00% in both periods
    while its numerator and denominator are above zero: the denominator is then a sum of identifiers, not a count."""
    m = ws.metrics[s["metric"]]
    if m.get("kind") != "ratio" or m.get("unit") != "ratio":
        return
    limit = param(ws, "ratio_shows_zero_below")
    for w in (s["current"], s["base"]):
        n, d = (ws.total(m[x], w, s["filters"]) for x in ("numerator", "denominator"))
        if not (n > 0 and d > 0) or n / d >= limit:
            return
    name = label(ws.metrics[m["denominator"]].get("label", m["denominator"]), ws.lang)
    head = label(m.get("label", s["metric"]), ws.lang)
    raise RatioNotACount(
        f"「{head}」没有算出来：两个时期的分子和分母都大于零，但比值小到显示成零。分母「{name}」看起来是把编号加起来的和，不是个数。"
        "请把它改成按行数或不重复编号来数（角色选「记录」），再重新运行。" if ws.lang == "zh" else
        f"No number for \"{head}\": in both periods the top and the bottom are above zero, but the ratio is too small to print as "
        f"anything but zero. The denominator \"{name}\" looks like a sum of ids, not a count. "
        "Make it count rows or distinct keys (choose the role \"records\" for it) and run again.")


def _change(ws, metric, w, b, filters=None):
    cur, base = ws.total(metric, w, filters), ws.total(metric, b, filters)
    if ws.metrics[metric].get("kind") == "ratio":
        return cur - base
    return cur / base - 1 if base else None


def _base_window_empty(ws, s, w: tuple) -> tuple:
    """Whether a comparison window is empty for this metric under the run's filters.

    Returns (is_empty, reason) with reason in {"row_count_zero", "denominator_zero", ""}.
    Uses Workspace.total / group_size only (no separate read path).
    - Ratio: empty when the denominator totals to 0 (or is NaN).
    - Otherwise: empty when group_size on the measure is 0 (no rows in the window).
    """
    metric = s["metric"]
    filters = s.get("filters") or {}
    m = ws.metrics[metric]
    if m.get("kind") == "ratio":
        den_total = ws.total(m["denominator"], w, filters)
        if den_total == 0 or (isinstance(den_total, float) and math.isnan(den_total)):
            return True, "denominator_zero"
        return False, ""
    measure = m["measure"]
    size, _unit = ws.group_size(measure, w, filters=filters)
    if float(size) == 0:
        return True, "row_count_zero"
    return False, ""


class PreviousWindowError(ValueError):
    """Caller-set previous_window is invalid (malformed, inverted, overlaps current, outside range, or empty).

    Message is bilingual: Chinese sentence, then ' / ', then English. cli._plain_error returns str(exc)
    so `aib run` prints that sentence and exits 2 (same clean path as NoSlotError).
    """


def _second_time_windows(ws, s) -> tuple:
    """(previous window w1, previous base b1) for second_time.

    When config.previous_window is absent, the product picks w1 = pop(current) and derives b1
    the same way as before (byte-identical). When present as START END, that window is used;
    invalid values raise PreviousWindowError (no silent fallback): overlap with current, outside
    the metric's data range, or empty of rows/denominator.
    """
    how = s["config"].get("base", "yoy")
    w2, b2 = s["current"], s["base"]
    raw = s["config"].get("previous_window")
    if raw is None:
        w1 = shift_window(w2, "pop")
        b1 = shift_window(w1, how) if isinstance(how, str) else shift_window(b2, "pop")
        return w1, b1

    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        raise PreviousWindowError(
            "previous_window 必须是起止两个日期（START END）；请改成两个日期再跑。"
            " / previous_window must be START END (two dates); pass two dates and run again.")
    w1 = window(*raw)
    if w1[0] > w1[1]:
        raise PreviousWindowError(
            f"previous_window 为空：开始日 {w1[0]} 晚于结束日 {w1[1]}；请改成开始日不晚于结束日。"
            f" / previous_window is empty: start {w1[0]} is after end {w1[1]}; "
            "pick a start on or before the end.")
    # Overlap with the comparison (current) window.
    if not (w1[1] < w2[0] or w2[1] < w1[0]):
        raise PreviousWindowError(
            f"previous_window {w1[0]}..{w1[1]} 与对比窗口 {w2[0]}..{w2[1]} 重叠；"
            f"请选一个在 {w2[0]} 之前结束的更早窗口。"
            f" / previous_window {w1[0]}..{w1[1]} overlaps comparison window {w2[0]}..{w2[1]}; "
            f"pick an earlier window that ends before {w2[0]}.")
    # Entirely after current: not an overlap, but not a previous period either.
    if w1[0] > w2[1]:
        raise PreviousWindowError(
            f"previous_window {w1[0]}..{w1[1]} 晚于对比窗口 {w2[0]}..{w2[1]}；"
            f"请选一个在 {w2[0]} 之前结束的更早窗口。"
            f" / previous_window {w1[0]}..{w1[1]} is later than comparison window {w2[0]}..{w2[1]}; "
            f"pick an earlier window that ends before {w2[0]}.")
    lo, hi = ws.data_range(s["metric"])
    if w1[0] < lo or w1[1] > hi:
        raise PreviousWindowError(
            f"previous_window {w1[0]}..{w1[1]} 超出数据范围 {lo}..{hi}；请选落在 {lo}..{hi} 内的日期。"
            f" / previous_window {w1[0]}..{w1[1]} is outside data range {lo}..{hi}; "
            f"pick dates inside {lo}..{hi}.")
    empty, reason = _base_window_empty(ws, s, w1)
    if empty:
        raise PreviousWindowError(
            f"previous_window {w1[0]}..{w1[1]} 没有数据（{reason}）；请另选有数据的窗口，或先补数据再跑。"
            f" / previous_window {w1[0]}..{w1[1]} is empty ({reason}); "
            "pick a window that has data, or fill the data and run again.")
    # User-specified previous must have a row on every calendar day in the window.
    # (Product-picked previous still uses the soft quality calendar_complete path.)
    cal = windows.days(w1)
    src_name, date_col = ws.source_of(s["metric"])
    import pandas as pd
    frame = ws.sources.frame(src_name)
    seen = set(pd.to_datetime(frame[date_col]).dt.date.unique())
    missing = [d for d in cal if d not in seen]
    if missing:
        n_miss = len(missing)
        dates = ", ".join(d.isoformat() for d in missing)
        raise PreviousWindowError(
            f"previous_window {w1[0]}..{w1[1]} 缺 {n_miss} 天数据（{dates}）；"
            f"请另选每天都有数据的窗口，或先补齐这些日期再跑。"
            f" / previous_window {w1[0]}..{w1[1]} is missing {n_miss} day(s) of data ({dates}); "
            "pick a window with data on every calendar day, or fill those dates and run again.")

    if isinstance(how, str):
        b1 = shift_window(w1, how)
    else:
        # Same calendar offset as current vs its explicit base (not pop of b2, which only
        # matches when w1 itself is pop of current).
        b1 = (w1[0] - (w2[0] - b2[0]), w1[1] - (w2[1] - b2[1]))
    return w1, b1


def _all_comparison_windows_check(ws, s) -> tuple:
    """Every comparison window the run needs.

    Always checks current and base. When previous=true (second_time), also checks the previous
    period itself and that period's base. Any empty window fails base_has_data.

    Returns (all_ok, failed_windows). Entries: window, start, end, reason.
    window in {"current", "base", "previous", "previous_base"}.
    """
    failed = []
    for name, win in (("current", s["current"]), ("base", s["base"])):
        empty, reason = _base_window_empty(ws, s, win)
        if empty:
            failed.append({"window": name, "start": str(win[0]), "end": str(win[1]),
                           "reason": reason})
    if s.get("order") == "second_time":
        w1, b1 = _second_time_windows(ws, s)
        for name, win in (("previous", w1), ("previous_base", b1)):
            empty, reason = _base_window_empty(ws, s, win)
            if empty:
                failed.append({"window": name, "start": str(win[0]), "end": str(win[1]),
                               "reason": reason})
    return len(failed) == 0, failed


def _op(ws, metric):
    return divisive if ws.metrics[metric].get("kind") == "ratio" else additive


def _table(ws, tid):
    return ws.tables().get(tid)


def _decide(ws, tid, results, state):
    t = _table(ws, tid)
    if t is None:
        return None
    hit = judge.evaluate(t, results, ws.params)
    state["decisions"].append(hit)
    return hit


def step_frame(ws, s):
    c = s["config"]
    if c["metric"] not in ws.metrics:
        raise KeyError(f"unknown metric {c['metric']}")
    from .metric_def import require_confirmed_metric, unconfirmed_formula_notes
    # First use of an unconfirmed metric: stop and ask before any main decomposition.
    require_confirmed_metric(ws, c["metric"])
    cur = window(*c["current"])
    how = c.get("base", "yoy")
    if isinstance(how, (list, tuple)):
        base, rule = window(*how), None
    else:
        base, rule = windows.base(cur, how)
    from .workspace import resolve_run_slice
    incl, excl = resolve_run_slice(ws, c)
    ws.run_exclude = dict(excl)
    # Question-stated conditions (include and exclude) define the analysis scope: those
    # dimensions are not cut again or reported as findings.
    question_scope = {**{k: incl[k] for k in incl}, **{k: excl[k] for k in excl}}
    if c.get("previous_window") is not None:
        if c.get("compare"):
            raise PreviousWindowError(
                "previous_window 不能与 compare 一起用；二阶比两侧请去掉 previous_window，"
                "比两段时间请改用 previous: true。"
                " / previous_window cannot be used with compare; for two sides drop previous_window, "
                "for two time windows set previous: true instead.")
        if not c.get("previous"):
            raise PreviousWindowError(
                "配置里写了 previous_window 但没有 previous: true，这个参数会被忽略；"
                "请加上 previous: true，或删掉 previous_window。"
                " / config has previous_window but not previous: true, so it would be ignored; "
                "set previous: true, or remove previous_window.")
    s.update(metric=c["metric"], current=cur, base=base, filters=incl, exclude_filters=dict(excl),
             scope=c.get("scope"), question_scope=question_scope,
             unconfirmed_formulas=unconfirmed_formula_notes(ws, c["metric"]),
             order="second_sides" if c.get("compare") else "second_time" if c.get("previous") else "first")
    if rule:
        s["notes"].append({"window": rule})
    s["problems"] = all_problems(ws, cur)
    if s["problems"]:
        mon = quality.monthly_mismatch(ws, s["metric"], cur, base)
        if mon:
            s["problems"].insert(0, mon)
    # Holidays in one period only: the run can leave those days out (with their paired days) or move the base.
    cal = _calendar(ws)
    plan = c.get("holiday")
    if cal and plan in ("exclude", "shift_base"):
        plans = {p["kind"]: p for p in qualify.holiday_plans(cal, base, cur)}
        if plan == "exclude" and "exclude" in plans:
            s["excluded_days"] = plans["exclude"]["days"]
            ws.exclude_days = frozenset(dt.date.fromisoformat(x) for x in s["excluded_days"])
        elif plan == "shift_base" and (plans.get("shift_base") or {}).get("base"):
            base = window(*plans["shift_base"]["base"])
            s["base"] = base
            s["notes"].append({"holiday": "base moved", "weeks": plans["shift_base"]["weeks"]})
    s["window_days"] = [(cur[1] - cur[0]).days + 1, (base[1] - base[0]).days + 1]
    s["days_compared"] = [ws.days_in(cur), ws.days_in(base)]
    n_cur, n_base = s["window_days"]
    # Unequal lengths: compare daily averages. Automatic when windows differ in length; a note is added to the report.
    auto_unequal = n_cur != n_base
    auto_calendar = rule in ("calendar_month", "calendar_month_last_year") and s["days_compared"][0] != s["days_compared"][1]
    s["per_day"] = bool(c.get("per_day") or auto_unequal or auto_calendar)
    ws.per_day = s["per_day"]
    if auto_unequal and not c.get("per_day"):
        s["notes"].append({"per_day": f"automatic: current has {n_cur} days, base has {n_base} days; comparing daily averages"})
    if not s["problems"]:
        _ratio_not_a_count(ws, s)
    return "quality"


def _calendar(ws):
    for spec_name, spec in ws.external.specs.items():
        if spec.get("role") == "calendar":
            return ws.external.frame(spec_name).to_dict("records")
    return []


def step_quality(ws, s):
    if s["problems"]:
        s["quality"] = {"status": "not_checked", "suspect": False, "checks": [], "failed": [], "warned": [],
                        "note": "the workspace has problems; data quality was not checked"}
        return "qualify"
    hol = qualify.holiday_days(_calendar(ws))
    metrics = [s["metric"]] + [f for i in ws.model.get("identities", []) if i.get("left") == s["metric"] for f in i["factors"]]
    metrics = [x for x in dict.fromkeys(metrics) if ws.metrics.get(x, {}).get("kind") != "ratio" or x == s["metric"]]
    s["history_pairs"], s["history_kind"] = _history_pairs(ws, s)
    s["quality"] = quality.assess(ws, s["metric"], s["base"], s["current"], s["filters"], holidays=hol, metrics=metrics,
                                  pairs=s["history_pairs"])
    return "qualify"


def _history_pairs(ws, s):
    """Past (window, base) pairs of the same kind as this question, inside the data's range."""
    c, cur, base = s["config"], s["current"], s["base"]
    how = c.get("base", "yoy")
    if isinstance(how, (list, tuple)):
        how, rule = windows.explicit_kind(cur, base)
    else:
        rule = windows.base(cur, how)[1]
    try:
        lo, hi = ws.data_range(s["metric"])
    except Exception:  # an empty or unreadable source has no history; the quality step reports why
        return [], rule
    pairs = [(w, b) for w, b in windows.history(cur, base, how, c.get("history_windows", 26)) if b[0] >= lo and w[1] <= hi]
    # A past pair whose two windows hold different holidays is distorted by the calendar, not by the business:
    # it is left out of the history and named, so the z-score is not judged against it.
    cal = _calendar(ws)
    if cal and c.get("history_skip_holidays", param(ws, "history_skip_misaligned_holidays")):
        keep, out = [], []
        for w, b in pairs:
            al = qualify.calendar_alignment(cal, b, w)
            if al["holiday_misaligned"]:
                out.append({"window": [str(w[0]), str(w[1])], "base": [str(b[0]), str(b[1])],
                            "holidays": [h["name"] for h in al["holidays"] if h["difference"]]})
            else:
                keep.append((w, b))
        pairs = keep
        s["history_left_out"] = out
    return pairs, rule


def step_qualify(ws, s):
    m, cur, base, f = s["metric"], s["current"], s["base"], s["filters"]
    if "history_pairs" not in s:
        s["history_pairs"], s["history_kind"] = _history_pairs(ws, s)
    pairs, kind = s["history_pairs"], s["history_kind"]
    history, used = [], []
    for w, b in pairs:
        try:
            history.append(_change(ws, m, w, b, f))
            used.append((w, b))
        except Exception:  # a past window with no base is not history
            continue
    q = qualify.unusualness(history, _change(ws, m, cur, base, f))
    q["history_basis"] = {"kind": kind, "pairs": len(pairs),
                          "newest": [[str(x) for x in pairs[0][0]], [str(x) for x in pairs[0][1]]] if pairs else None,
                          "left_out_for_holidays": s.get("history_left_out", [])}
    q["history"] = [{"window": [str(w[0]), str(w[1])], "base": [str(b[0]), str(b[1])], "change": v}
                    for (w, b), v in zip(used, history)]
    q.update(qualify.ranges(history, q, (ws.params.get("unusual_z") or {}).get("value"),
                            (ws.params.get("unusual_z_low") or {}).get("value"),
                            floor=None if ws.metrics[m].get("kind") == "ratio" else -1.0))
    q["total_base"], q["total_cur"] = ws.total(m, base, f), ws.total(m, cur, f)
    for name, spec in ws.external.specs.items():
        if spec.get("role") == "market" and spec.get("compares_with") == m and not f:
            df = ws.external.frame(name)
            from .sources import aggregate
            dcol = spec.get("date", "date")

            def mk(w):
                return aggregate(df, "sum", spec["value"], dcol, w)
            mb, mc = mk(base), mk(cur)
            q.update(qualify.versus_market(q["total_base"], q["total_cur"], mb, mc), market_source=name)
            past = []
            for w, b in used:
                ob, oc, xb, xc = ws.total(m, b), ws.total(m, w), mk(b), mk(w)
                past.append((oc / ob - 1 if ob else None, xc / xb - 1 if xb else None))
            q.update(qualify.versus_market_usual(q["total_base"], q["total_cur"], q.get("market_growth"), past))
        if spec.get("role") == "calendar":
            df = ws.external.frame(name)
            q["calendar"] = qualify.calendar_alignment(df.to_dict("records"), base, cur)
            q["holiday_misaligned"] = q["calendar"]["holiday_misaligned"]
            q["holiday_plans"] = qualify.holiday_plans(df.to_dict("records"), base, cur)
    s["qualify"] = q
    s["verdict_unusual"] = _decide(ws, "qualify.unusual", {"qualify": q}, s)
    s["verdict_market"] = _decide(ws, "qualify.market", {"qualify": q}, s)
    return {"first": "horizontal", "second_sides": "second_sides", "second_time": "second_time"}[s["order"]]


def _expand(ws, metric, f, seen, used):
    """Leaves of the metric tree under `metric`: follow multiply identities down while every factor can be filtered."""
    for ident in ws.model.get("identities", []):
        if ident["left"] != metric or ident.get("operator") != "multiply" or ident["id"] in seen:
            continue
        if not all(set(f) <= ws.metric_dimensions(x) for x in ident["factors"]):
            return [metric], f"{ident['id']}: a factor cannot be filtered by {', '.join(sorted(f))}"
        seen.add(ident["id"])
        used.append(ident)
        leaves, stops = [], []
        for x in ident["factors"]:
            got, why = _expand(ws, x, f, seen, used)
            leaves += got
            if why:
                stops.append(why)
        return leaves, "; ".join(stops) or None
    return [metric], None


def _remember_skipped_source(s, exc, metric=None, identity=None) -> None:
    """Record one auxiliary table that could not be read under the current filter."""
    entry = {
        "source": exc.source,
        "metric": metric if metric is not None else getattr(exc, "metric", None),
        "identity": identity,
        "missing_columns": list(exc.missing_columns),
        "missing_dimensions": list(exc.missing_dimensions),
        "reason": "missing_filter_column",
    }
    bucket = s.setdefault("skipped_sources", [])
    key = (entry["source"], entry["metric"], entry["identity"])
    if not any((row.get("source"), row.get("metric"), row.get("identity")) == key for row in bucket):
        bucket.append(entry)


def _factor_totals(ws, s, names):
    """Window totals for identity factors. A skipped auxiliary factor raises, it is not zero."""
    base, cur = {}, {}
    for name in names:
        try:
            base[name] = ws.total(name, s["base"], s["filters"])
            cur[name] = ws.total(name, s["current"], s["filters"])
        except AuxiliarySourceSkipped as exc:
            exc.factor = name
            raise
    return base, cur


def step_horizontal(ws, s):
    """Break the metric down by its formulas, to the leaves (gross profit = revenue x margin; revenue = orders x AOV; ...).

    Each identity is decomposed on its own (LMDI), and the whole tree once more over its leaves. LMDI-I is
    consistent in aggregation: a leaf's contribution is the same whether the tree is taken in one step or level by
    level (Ang 2004), so the leaves add up to the change at the top. Ratio leaves are then split by their first
    dimension into mix and rate (Kitagawa)."""
    m, f = s["metric"], s["filters"]
    _extras(ws, s)
    used, stops = [], []
    leaves, why = _expand(ws, m, f, set(), used)
    if why:
        s["notes"].append({"tree_stops": why})
    skipped_factors = set()
    for ident in used:
        try:
            b, c = _factor_totals(ws, s, ident["factors"])
        except AuxiliarySourceSkipped as exc:
            factor = getattr(exc, "factor", None)
            if factor:
                skipped_factors.add(factor)
            _remember_skipped_source(s, exc, metric=factor, identity=ident["id"])
            s["notes"].append({
                "skipped_identity": ident["id"],
                "source": exc.source,
                "missing_columns": list(exc.missing_columns),
                "reason": "auxiliary_source_missing_filter_column",
            })
            continue
        try:
            res = multiplicative.decompose(b, c, label=ident["id"])
        except ValueError as exc:
            s["notes"].append({"skipped_identity": ident["id"], "reason": str(exc)})
            continue
        res["identity"] = ident["id"]
        res["parent"] = ident["left"]
        s["horizontal"].append(res)
    leaves = [x for x in leaves if x not in skipped_factors]
    if len(leaves) < 2:
        return "vertical"
    try:
        b, c = _factor_totals(ws, s, leaves)
    except AuxiliarySourceSkipped as exc:
        factor = getattr(exc, "factor", None)
        _remember_skipped_source(s, exc, metric=factor, identity=None)
        s["notes"].append({"tree": "auxiliary_source_missing_filter_column", "source": exc.source,
                           "missing_columns": list(exc.missing_columns)})
        return "vertical"
    try:
        tree = multiplicative.decompose(b, c, label=f"{m}_tree")
    except ValueError as exc:
        s["notes"].append({"tree": str(exc)})
        return "vertical"
    tree["metric"] = m
    tree["leaves"] = tree.pop("factors")
    tree["identities"] = [i["id"] for i in used]
    tree["stopped_at"] = why
    splits = {}
    pr = ws.model.get("priorities") or {}
    for x in leaves:
        if ws.metrics[x].get("kind") != "ratio":
            continue
        prx = pr.get(x) or {}
        stated_x = bool(s["config"].get("dimensions") or (prx.get("order") and prx.get("status") == "confirmed"))
        if has_families(ws) and not stated_x:
            seq = route_preference(ws, x)
        else:
            seq = prx.get("order") or sorted(ws.metric_dimensions(x))
        dims = [d for d in seq if d in ws.metric_dimensions(x) and d not in f]
        if not dims:
            continue
        try:
            r = divisive.decompose(ws.segments(x, dims[0], s["base"], s["current"], f), label=dims[0])
        except ValueError:
            continue
        splits[x] = {"dimension": dims[0], "rate_delta": r["rate_delta"], "structure_total": r["structure_total"],
                     "rate_total": r["rate_total"], "interaction_total": r["interaction_total"],
                     "larger_effect": r["larger_effect"], "closed": r["closed"], "top1_key": r["top1_key"]}
    tree["ratio_splits"] = splits
    s["tree"] = tree
    return "vertical"


def _extras(ws, s):
    """Optional breakdowns that answer a different shape of question: who (growth accounting) and how (price-volume-mix)."""
    m, f = s["metric"], s["filters"]
    ga = s["config"].get("growth_accounting")
    if ga and s["order"] == "first" and ws.metrics[m].get("kind") != "ratio":
        spec = ws.measures[ws.metrics[m]["measure"]]
        if spec["agg"] != "sum":
            s["notes"].append({"growth_accounting": "needs a summed metric"})
        else:
            import pandas as pd
            df = ws.sources.frame(spec["source"])
            for k, v in f.items():
                df = df[df[ws.column(spec_name(ws, m), k)].isin(v if isinstance(v, (list, tuple)) else [v])]
            col, dcol = ga["customer_column"], spec["date"]

            def per(w):
                d = df[(df[dcol] >= pd.Timestamp(w[0])) & (df[dcol] <= pd.Timestamp(w[1])) & df[col].notna()]
                return d.groupby(col)[spec["column"]].sum().to_dict()
            earlier = set(df[(df[dcol] < pd.Timestamp(s["base"][0])) & df[col].notna()][col].unique())
            r = growth_accounting.decompose(per(s["base"]), per(s["current"]), earlier, label=col)
            whole = ws.total(m, s["current"], f) - ws.total(m, s["base"], f)
            r["no_customer_delta"] = whole - r["total_delta"]
            r["customer_column"] = col
            s["growth_accounting"] = r
    for p in ws.model.get("pvm", []) or []:
        if p.get("metric") != m or s["order"] != "first" or p["dimension"] in f:
            continue
        qs = ws.segments(p["quantity"], p["dimension"], s["base"], s["current"], f)
        vs = ws.segments(m, p["dimension"], s["base"], s["current"], f)
        seg = {k: (qs.get(k, (0, 0))[0], vs.get(k, (0, 0))[0], qs.get(k, (0, 0))[1], vs.get(k, (0, 0))[1]) for k in set(qs) | set(vs)}
        r = pvm.decompose(seg, label=p["dimension"])
        r.update(dimension=p["dimension"], quantity=p["quantity"])
        s["pvm"] = r


def spec_name(ws, metric):
    return ws.metrics[metric]["measure"]


def _slot(ws, s, dim, value, path, filters, cut_index, extra=()):
    return {"id": "/".join(f"{d}={v}" for d, v in [*path, (dim, value)]), "dimension": dim, "value": value,
            "path": [list(p) for p in path], "filters": dict(filters), "cut": cut_index, "extra": list(extra)}


def _analysis_errors(errors) -> list:
    """Cut failures. Outside-network scan and residual failures are recorded, and do not fail delivery checks."""
    return [e for e in errors or [] if not e.get("outside_network") and not e.get("residual")]


def _stamp_cut(ws, cut, rule):
    """Record rule, reach and whether the definition is still inferred. Legacy cuts stay unchanged."""
    if not has_families(ws) or cut is None:
        return cut
    dim = cut.get("dimension")
    cut["rule"] = rule
    if isinstance(dim, str):
        cut["reach"] = reach_of(ws, dim)
        cut["based_on_inferred"] = based_on_inferred(ws, dim)
    else:
        cut["reach"] = "unsupported"
        cut["based_on_inferred"] = False
    return cut


def _cut(ws, s, dim, scope, path, role, cand=None, candidates=None, rule=None):
    """Cut once: exact decomposition, small-group ranking for ratios, each group's z and size, then the gate."""
    from .workspace import FilterColumnMissing
    m = s["metric"]
    try:
        res = (cand or {}).get("_res") or search.decompose(ws, m, dim, s["base"], s["current"], scope)[1]
    except FilterColumnMissing:
        raise
    except ValueError as exc:
        err = {"dimension": dim, "filters": dict(scope), "error": str(exc)}
        if has_families(ws):
            err["rule"] = rule
            err["reach"] = "unsupported"
            err["based_on_inferred"] = based_on_inferred(ws, dim) if isinstance(dim, str) else False
        s["errors"].append(err)
        return None
    if search.is_ratio(ws, m) and s["config"].get("shrink", param(ws, "shrink_ratio_segments")):
        search.shrink_ranking(ws, m, dim, s["base"], s["current"], scope, res)
    search.annotate(ws, m, dim, s["base"], s["current"], scope, res, s.get("history_pairs") or [])
    g = search.gate(ws, s, res, "first", layer=len(path))
    hit = _decide(ws, "stop.cut", {"result": res, "cut": g}, s) or {"then": {"action": "stop", "reason": "no_table"}}
    cut = {"dimension": dim, "path": [list(p) for p in path], "filters": dict(scope), "result": res, "decision": hit,
           "gate": g, "role": role}
    if candidates is not None:
        cut["candidates"] = [search.public(c) for c in candidates]
    _stamp_cut(ws, cut, rule)
    s["cuts"].append(cut)
    return cut


def _order(ws, s):
    m = s["metric"]
    pr = (ws.model.get("priorities") or {}).get(m, {})
    allowed = ws.metric_dimensions(m)
    order = s["config"].get("dimensions") or pr.get("order") or sorted(allowed)
    scope_dims = set((s.get("question_scope") or s.get("filters") or {}))
    for d in order:
        if d not in allowed:
            s["notes"].append({"skipped_dimension": d, "reason": "this metric cannot be cut by it"})
        elif d in scope_dims:
            # Already used to set the data range: never cut by it again or report it as a finding.
            s["notes"].append({"skipped_dimension": d, "reason": "question_scope_filter"})
    # Only an order the user gave (in this run, or confirmed in model.yaml) fixes the first cut;
    # a proposed order is just the list of candidates.
    stated = bool(s["config"].get("dimensions") or (pr.get("order") and pr.get("status") == "confirmed"))
    order = [d for d in order if d in allowed and d not in scope_dims]
    # No stated order, but the workspace has families: fixed/each walk the route. Drill mode
    # re-scores each layer (see step_vertical) so a weak family can be skipped.
    if has_families(ws) and not stated:
        order = [d for d in route_preference(ws, m) if d in allowed and d not in scope_dims]
    return order, stated, pr


def _finish_cuts(ws, s, nxt):
    """Explored runs always record the outside-network scan, the residual, and coverage."""
    if explored_workspace(ws):
        explored_tail(ws, s)
    return nxt


def explored_workspace(ws) -> bool:
    from .card import workspace_explored
    return workspace_explored(ws)


def _two_line_key(ws, result):
    """The one value whose contribution and share change clear the existing lines.

    Counted inside this result only. More than one such value is not concentrated:
    the largest is not promoted. Excess multiple and the base-mix rule stay on the
    single-dimension explanation cell; they do not veto a block.
    """
    from .explanation_cells import cell_numbers

    min_c = float(param(ws, "finding_min_contribution"))
    min_s = float(param(ws, "finding_min_share_change"))
    hits = []
    for seg in result.get("segments") or []:
        nums = cell_numbers(seg, result)
        contribution, change = nums.get("contribution"), nums.get("share_change")
        if contribution is None or change is None:
            continue
        if contribution >= min_c and abs(change) >= min_s:
            hits.append(seg.get("key"))
    if len(hits) == 1:
        return hits[0]
    return None


def _movement(seg, result):
    if result.get("operator") == "divisive":
        return seg.get("total") or 0.0
    return seg.get("delta") or 0.0


def _total_movement(result):
    if result.get("operator") == "divisive":
        return result.get("rate_delta")
    return result.get("total_delta")


def _contribution_of(ws, result, key):
    from .explanation_cells import cell_numbers

    seg = next((x for x in result.get("segments") or [] if x.get("key") == key), None)
    if seg is None:
        return None
    return cell_numbers(seg, result).get("contribution")


def _append_findings(judged, sign, blocks, seen) -> None:
    """Main, then same-direction secondaries. ``sign`` is the whole cut's direction."""
    if judged.get("kind") != "findings":
        return
    main_key = ((judged.get("main") or {}).get("cell") or {}).get("key")
    if main_key is not None and main_key not in seen:
        blocks.append((main_key, "main"))
        seen.add(main_key)
    for finding in judged.get("findings") or []:
        cell = finding.get("cell") or {}
        key = cell.get("key")
        if key is None or key in seen:
            continue
        if (cell.get("value") or 0) * sign > 0:
            blocks.append((key, "secondary"))
            seen.add(key)


def _ongoing_findings(ws, result, dimension):
    """Re-judge ongoing values when exits or entrants dominate the denominator.

    Same rule the narrative uses. ``judge_cut`` on the full cut is unchanged.
    """
    from .explanation_cells import ongoing_findings

    return ongoing_findings(ws, result, dimension)


def _confirmed_blocks(ws, result, dimension) -> list[tuple]:
    """Main, same-direction secondary, and offset blocks a single dimension already found.

    The largest value is not a block unless the single-dimension judgment names it
    as the main finding. A general change has no main and no secondary, unless
    exits or entrants were large enough to hide an ongoing value: those ongoing
    values are judged again on their own. Offsets keep the rule already used for
    the narrative. An exit stays an exit: its current total is 0, so it is not
    rewritten as a combination.
    """
    from . import explanation_cells

    op = result.get("operator")
    if op == "additive":
        value_field, total = "delta", result.get("total_delta")
    elif op == "divisive":
        value_field, total = "total", result.get("rate_delta")
    else:
        return []
    sign = 1 if (total or 0) >= 0 else -1
    judged = explanation_cells.judge_cut(result, ws, dimension=dimension)
    blocks = []
    seen = set()
    if judged.get("kind") == "findings":
        _append_findings(judged, sign, blocks, seen)
    elif op == "additive":
        ongoing = _ongoing_findings(ws, result, dimension)
        if ongoing is not None:
            _append_findings(ongoing, sign, blocks, seen)
    ranked = sorted(result.get("segments") or [], key=lambda x: abs(x.get(value_field) or 0.0), reverse=True)
    kept = 0
    for seg in ranked:
        if kept >= 3:
            break
        value = seg.get(value_field) or 0.0
        if value * sign < 0 and abs(value) > 0.05 * abs(total or 1):
            kept += 1
            key = seg.get("key")
            if key not in seen:
                blocks.append((key, "offset"))
                seen.add(key)
    return blocks


def _block_share_undefined(result, key) -> bool:
    """True when this block's current total is 0, so a current share cannot be formed."""
    seg = next((x for x in result.get("segments") or [] if x.get("key") == key), None)
    if seg is None:
        return True
    if result.get("operator") == "divisive":
        return (result.get("total_cur") or 0) == 0
    cur = seg.get("cur")
    return cur is not None and float(cur) == 0.0


def _combination_blocks(ws, result, dimension) -> list[tuple]:
    """Main (the drill's first place), same-direction three-line cells, and offsets.

    Offsets use the rule already written for the narrative: opposite the total,
    absolute value above 5% of the total change, the first three by absolute value.
    The main place is not also listed as a secondary or an offset.
    """
    from . import explanation_cells

    op = result.get("operator")
    if op == "additive":
        value_field, total = "delta", result.get("total_delta")
    elif op == "divisive":
        value_field, total = "total", result.get("rate_delta")
    else:
        return []
    main = result.get("top1_key")
    blocks = [(main, "main")] if main is not None else []
    sign = 1 if (total or 0) >= 0 else -1
    judged = explanation_cells.judge_cut(result, ws, dimension=dimension)
    for finding in judged.get("findings") or []:
        cell = finding.get("cell") or {}
        key = cell.get("key")
        if key is None or key == main:
            continue
        if (cell.get("value") or 0) * sign > 0:
            blocks.append((key, "secondary"))
    ranked = sorted(result.get("segments") or [], key=lambda x: abs(x.get(value_field) or 0.0), reverse=True)
    kept = 0
    for seg in ranked:
        if kept >= 3:
            break
        value = seg.get(value_field) or 0.0
        if value * sign < 0 and abs(value) > 0.05 * abs(total or 1):
            kept += 1
            if seg.get("key") != main:
                blocks.append((seg.get("key"), "offset"))
    return blocks


def _single_pass_key(ws, result, dimension):
    """The one value that passes the three lines, or None.

    A general-change cut is not concentrated. More than one passing value is not
    concentrated either: the largest one is not promoted.
    """
    from . import explanation_cells

    judged = explanation_cells.judge_cut(result, ws, dimension=dimension)
    if judged.get("kind") == "general_change":
        return None
    findings = judged.get("findings") or []
    if len(findings) != 1:
        return None
    return findings[0]["cell"].get("key")


def _cell_key(landing) -> frozenset:
    """One cross cell, whichever dimension is written first."""
    dims = landing.get("dimensions") or []
    vals = landing.get("values") or []
    return frozenset(zip(dims, vals))


def _known_cells(s) -> set:
    found = set()
    for cut in s.get("cuts") or []:
        if cut.get("role") == "combination" and isinstance(cut.get("landing"), dict):
            found.add(_cell_key(cut["landing"]))
        nested = cut.get("combination")
        if isinstance(nested, dict) and isinstance(nested.get("landing"), dict):
            found.add(_cell_key(nested["landing"]))
        for extra in cut.get("combinations") or []:
            if isinstance(extra, dict) and isinstance(extra.get("landing"), dict):
                found.add(_cell_key(extra["landing"]))
    return found


def _record_legacy_combination(ws, s, dim_a, key, other, origin, scope, marginal):
    """Append or nest one combination the way the previous recorder did.

    ``shares["cross"]`` stays the absolute share of every cross cell. The signed
    share of the question's total change is ``shares["of_total"]``. A block whose
    change is spread across more than one value is not recorded.
    """
    from . import explanation_cells
    from .ops.common import share as signed_share

    try:
        _seg, forward = search.decompose(ws, s["metric"], other, s["base"], s["current"], {**scope, dim_a: key})
    except ValueError:
        return
    other_key = _single_pass_key(ws, forward, other)
    if other_key is None or _two_line_key(ws, forward) is None:
        return
    try:
        _seg, reverse = search.decompose(ws, s["metric"], dim_a, s["base"], s["current"], {**scope, other: other_key})
    except ValueError:
        return
    if _single_pass_key(ws, reverse, dim_a) != key:
        return
    try:
        joint_seg = ws.segments(s["metric"], [dim_a, other], s["base"], s["current"], scope)
        joint = search.op_for(ws, s["metric"]).decompose(joint_seg)
    except ValueError:
        return
    cell = next((x for x in joint.get("segments") or [] if x.get("key") == f"{key} / {other_key}"), None)
    if cell is None:
        return
    verdict = explanation_cells.passes_as_finding(explanation_cells.cell_numbers(cell, joint), ws)
    if not verdict["pass"]:
        return
    try:
        _seg, marginal_other = search.decompose(ws, s["metric"], other, s["base"], s["current"], scope)
    except ValueError:
        return
    landing = {
        "dimensions": [dim_a, other],
        "values": [key, other_key],
        "from": origin,
    }
    shares = {
        "cross": explanation_cells.cell_numbers(cell, joint).get("contribution"),
        "of_total": signed_share(_movement(cell, joint), _total_movement(marginal)),
        "sides": [
            {"dimension": dim_a, "value": key, "share": _contribution_of(ws, marginal, key)},
            {"dimension": other, "value": other_key, "share": _contribution_of(ws, marginal_other, other_key)},
        ],
    }
    block_filters = {**scope, dim_a: key}
    held = next((c for c in s["cuts"]
                 if c.get("dimension") == other and dict(c.get("filters") or {}) == block_filters
                 and c.get("role") != "combination" and c.get("result")), None)
    if held is not None:
        held["combination"] = {
            "role": "combination", "landing": landing, "shares": shares, "filters": block_filters,
        }
        return
    cut = _cut(ws, s, other, block_filters, [(dim_a, key)], "combination", rule="combination")
    if cut is None:
        return
    cut["landing"] = landing
    cut["shares"] = shares
    cut["filters"] = dict(block_filters)


def _record_legacy_combinations(ws, s) -> None:
    """The first-cut recorder. It is what already appended combination cuts."""
    scope = dict(s.get("filters") or {})
    limited = set(scope) | set(s.get("question_scope") or {})
    first = next((c for c in s["cuts"]
                  if c.get("role") in ("layer", None) and c.get("dimension") not in limited
                  and (c.get("result") or {}).get("operator") in ("additive", "divisive")), None)
    if first is None:
        return
    marginal = first["result"]
    dim_a = first["dimension"]
    others = combination_dimensions(ws, s["metric"], dim_a, limited)
    for key, origin in _combination_blocks(ws, marginal, dim_a):
        for other in others:
            _record_legacy_combination(ws, s, dim_a, key, other, origin, scope, marginal)


def _park_combination(s, record, seen, other, block_filters, source_cut):
    """Store one new combination on a cut that already exists. Never append a cut."""
    key = _cell_key(record["landing"])
    if not key or key in seen:
        return
    held = next((c for c in s["cuts"]
                 if c.get("dimension") == other and dict(c.get("filters") or {}) == block_filters
                 and c.get("role") != "combination" and c.get("result")), None)
    host = held or source_cut
    if host is None:
        host = next((c for c in s["cuts"] if c.get("role") != "combination"), None)
    if host is None:
        return
    # A different combination already on this cut stays. This one is added beside it.
    host.setdefault("combinations", []).append(record)
    seen.add(key)


def _block_candidate(ws, s, dim_a, key, other, origin, parent, block_result, question_total):
    """One concentrated value inside a block, or None.

    Concentration is this block's own contribution and share change. The other
    dimension does not have to point back: across the whole question its values
    can offset each other. The caller keeps at most one dimension per block.
    """
    from .explanation_cells import cell_numbers
    from .ops.common import share as signed_share

    scope = dict(parent)
    try:
        _seg, forward = search.decompose(ws, s["metric"], other, s["base"], s["current"], {**scope, dim_a: key})
    except ValueError:
        return None
    if (forward.get("total_cur") or 0) == 0:
        return None
    other_key = _two_line_key(ws, forward)
    if other_key is None:
        return None
    cell = next((x for x in forward.get("segments") or [] if x.get("key") == other_key), None)
    if cell is None:
        return None
    inside = cell_numbers(cell, forward)
    contribution = inside.get("contribution")
    if contribution is None:
        return None
    of_total = signed_share(_movement(cell, forward), question_total)
    if of_total is None:
        return None
    cross = None
    try:
        joint_seg = ws.segments(s["metric"], [dim_a, other], s["base"], s["current"], scope)
        joint = search.op_for(ws, s["metric"]).decompose(joint_seg)
        joint_cell = next((x for x in joint.get("segments") or [] if x.get("key") == f"{key} / {other_key}"), None)
        if joint_cell is not None:
            cross = cell_numbers(joint_cell, joint).get("contribution")
    except ValueError:
        cross = None
    try:
        _seg, marginal_other = search.decompose(ws, s["metric"], other, s["base"], s["current"], scope)
    except ValueError:
        return None
    block_filters = {**scope, dim_a: key}
    record = {
        "role": "combination",
        "landing": {"dimensions": [dim_a, other], "values": [key, other_key], "from": origin},
        "shares": {
            "cross": cross,
            "of_total": of_total,
            "sides": [
                {"dimension": dim_a, "value": key, "share": _contribution_of(ws, block_result, key)},
                {"dimension": other, "value": other_key, "share": _contribution_of(ws, marginal_other, other_key)},
            ],
        },
        "filters": block_filters,
    }
    return {"other": other, "contribution": contribution, "record": record, "block_filters": block_filters}


def _combination_sources(ws, s, question, limited):
    """Blocks from every dimension that can still be cut, plus blocks already cut deeper.

    The first cut's dimension is not the only place a main, secondary, or offset can sit.
    A layer the drill already opened is included with that layer's own filters.
    """
    metric = s["metric"]
    sources = []
    question_total = None
    opened = []
    # Stated dimensions first, so a block written that way round is the one kept
    # when the other direction is the same cell.
    rank = {}
    for dim in (s.get("config") or {}).get("dimensions") or []:
        if dim not in rank:
            rank[dim] = len(rank)
    scan = sorted(ws.metric_dimensions(metric), key=lambda dim: (rank.get(dim, len(rank)), dim))
    for dim in scan:
        if dim in limited or not is_drillable(ws, dim, 1):
            continue
        try:
            _seg, result = search.decompose(ws, metric, dim, s["base"], s["current"], question)
        except ValueError:
            continue
        if result.get("operator") not in ("additive", "divisive"):
            continue
        if question_total is None:
            question_total = _total_movement(result)
        sources.append((dim, dict(question), result))
        opened.append(dim)
    for cut in list(s["cuts"]):
        if cut.get("role") not in ("layer", None):
            continue
        parent = dict(cut.get("filters") or {})
        result = cut.get("result") or {}
        dim = cut.get("dimension")
        if not isinstance(dim, str) or dim in limited:
            continue
        if result.get("operator") not in ("additive", "divisive"):
            continue
        # The question-scope scan already opened this dimension. A deeper layer
        # still has its own blocks. A first cut that cannot be drilled again is
        # not in that scan, so its own result is the block list.
        if parent == question and dim in opened:
            continue
        if question_total is None:
            question_total = _total_movement(result)
        sources.append((dim, parent, result))
    return sources, question_total


def _block_was_drilled(s, dim_a, key, parent) -> bool:
    """True when a non-combination cut already opened this block.

    Its filters hold every key of the block's own parent and this block's value.
    The child cut is where combination blocks are read from.
    """
    needed = dict(parent)
    needed[dim_a] = key
    for cut in s.get("cuts") or []:
        if cut.get("role") == "combination":
            continue
        filters = dict(cut.get("filters") or {})
        if all(filters.get(name) == value for name, value in needed.items()):
            return True
    return False


def _record_block_combinations(ws, s) -> None:
    """Block-inner cells that the first-cut recorder did not already keep.

    Nothing is appended. A new cell is parked on a cut that is already in the
    list, and a cell already recorded (either dimension order) is skipped.
    """
    question = dict(s.get("filters") or {})
    limited = set(question) | set(s.get("question_scope") or {})
    sources, question_total = _combination_sources(ws, s, question, limited)
    if question_total is None:
        return
    seen = _known_cells(s)
    opened = set()

    def on_a_cut(dim_a, parent) -> bool:
        return any(c.get("dimension") == dim_a and dict(c.get("filters") or {}) == parent
                   and c.get("role") != "combination" for c in s["cuts"])

    on_cut = [(dim_a, parent, result) for dim_a, parent, result in sources if on_a_cut(dim_a, parent)]
    # A cut that already found a main or a same-direction secondary is where blocks
    # come from. An offset on a general change is not that confirmation, so other
    # dimensions are still judged. Their top value is still not a block unless
    # that dimension's own judgment names it.
    confirmed_on_cut = any(
        origin in ("main", "secondary")
        for dim_a, _parent, result in on_cut
        for _key, origin in _confirmed_blocks(ws, result, dim_a)
    )
    chosen = on_cut if confirmed_on_cut else sources
    for dim_a, parent, result in chosen:
        source_cut = next((c for c in s["cuts"]
                           if c.get("dimension") == dim_a and dict(c.get("filters") or {}) == parent
                           and c.get("role") != "combination"), None)
        others = combination_dimensions(ws, s["metric"], dim_a, set(parent) | limited)
        for key, origin in _confirmed_blocks(ws, result, dim_a):
            if key is None or _block_share_undefined(result, key):
                continue
            # A child cut already opened this block. Its own blocks are the ones
            # that can still be crossed; the parent is not crossed again.
            if _block_was_drilled(s, dim_a, key, parent):
                continue
            candidates = []
            for other in others:
                token = (tuple(sorted(parent.items())), dim_a, key, origin, other)
                if token in opened:
                    continue
                opened.add(token)
                cand = _block_candidate(
                    ws, s, dim_a, key, other, origin, parent, result, question_total)
                if cand is not None:
                    candidates.append(cand)
            if not candidates:
                continue
            # One block keeps the dimension whose concentrated value carries the
            # most of that block's movement. An exact tie follows dimension name.
            best = min(candidates, key=lambda c: (-c["contribution"], c["other"]))
            _park_combination(
                s, best["record"], seen, best["other"], best["block_filters"], source_cut)


_ROW_OVERLAP = 0.9


def _combination_row_ids(ws, s, record) -> frozenset:
    """Base-window and current-window row ids of one combination under its full filters."""
    import pandas as pd

    metric = s.get("metric")
    base, cur = s.get("base"), s.get("current")
    if not metric or not base or not cur:
        return frozenset()
    try:
        measure = ws.metric_measures(metric)[0]
        spec = ws.measures[measure]
        frame = ws.sources.frame(spec["source"])
    except (KeyError, IndexError, ValueError):
        return frozenset()
    date_col = spec.get("date")
    if not date_col or date_col not in frame.columns:
        return frozenset()
    stamp = pd.to_datetime(frame[date_col])
    b0, b1 = pd.Timestamp(base[0]), pd.Timestamp(base[1])
    c0, c1 = pd.Timestamp(cur[0]), pd.Timestamp(cur[1])
    mask = ((stamp >= b0) & (stamp <= b1)) | ((stamp >= c0) & (stamp <= c1))
    part = frame.loc[mask]
    landing = record.get("landing") or {}
    constraints = dict(record.get("filters") or {})
    for dim, val in zip(landing.get("dimensions") or [], landing.get("values") or []):
        constraints[dim] = val
    for dim, val in constraints.items():
        try:
            col = ws.column(measure, dim)
        except (KeyError, ValueError):
            return frozenset()
        if col not in part.columns:
            return frozenset()
        part = part.loc[part[col].astype(str) == str(val)]
    return frozenset(part.index.tolist())


def _combination_rank(record) -> tuple:
    """Prefer a larger move, then a higher block share, then a stable dimension name."""
    landing = record.get("landing") or {}
    shares = record.get("shares") or {}
    impact = abs(shares.get("of_total") or 0.0)
    concentration = 0.0
    sides = shares.get("sides") or []
    if sides and isinstance(sides[0].get("share"), (int, float)):
        concentration = abs(sides[0]["share"])
    dims = tuple(str(d) for d in (landing.get("dimensions") or []))
    vals = tuple(str(v) for v in (landing.get("values") or []))
    return (-impact, -concentration, dims, vals)


def _combination_slots(s) -> list[tuple]:
    """Every stored combination, with the place it was written."""
    slots = []
    for cut in s.get("cuts") or []:
        if cut.get("role") == "combination" and isinstance(cut.get("landing"), dict):
            slots.append(("cut", cut, cut))
        nested = cut.get("combination")
        if isinstance(nested, dict) and isinstance(nested.get("landing"), dict):
            slots.append(("nested", cut, nested))
        for extra in list(cut.get("combinations") or []):
            if isinstance(extra, dict) and isinstance(extra.get("landing"), dict):
                slots.append(("parked", cut, extra))
    return slots


def _drop_combination_slot(s, kind, host, record) -> None:
    if kind == "cut":
        s["cuts"] = [cut for cut in s["cuts"] if cut is not host]
        return
    if kind == "nested" and host.get("combination") is record:
        host.pop("combination", None)
        return
    if kind == "parked":
        host["combinations"] = [item for item in (host.get("combinations") or []) if item is not record]


def _dedupe_written_combinations(ws, s) -> None:
    """Drop a coarser combination, and keep one of two near-copies.

    Row sets are the base window plus the current window, under the combination's
    own filters. A strict subset keeps the finer cell. A Jaccard overlap of at
    least 0.9 keeps one: larger impact, then higher block share, then dimension name.
    Combinations under different filters stay when their row sets differ.
    """
    slots = _combination_slots(s)
    if len(slots) < 2:
        return
    rows = [_combination_row_ids(ws, s, record) for _kind, _host, record in slots]
    drop = set()
    for j, outer in enumerate(rows):
        if not outer:
            continue
        for i, inner in enumerate(rows):
            if i != j and inner and inner < outer:
                drop.add(j)
                break
    kept = [i for i in range(len(slots)) if i not in drop]
    parent = {i: i for i in kept}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for n, i in enumerate(kept):
        for j in kept[n + 1:]:
            left, right = rows[i], rows[j]
            if not left or not right:
                continue
            union = len(left | right)
            if union and len(left & right) / union >= _ROW_OVERLAP:
                parent[find(j)] = find(i)
    clusters: dict[int, list[int]] = {}
    for i in kept:
        clusters.setdefault(find(i), []).append(i)
    chosen = {min(members, key=lambda i: _combination_rank(slots[i][2])) for members in clusters.values()}
    for i, (kind, host, record) in enumerate(slots):
        if i not in chosen:
            _drop_combination_slot(s, kind, host, record)


def _record_combinations(ws, s) -> None:
    """Record combinations without changing the cuts the first-cut recorder already made.

    That recorder still appends the combination cuts it appended before, with the
    same cross share. Cells it did not keep are stored inside cuts that already
    exist, so the cut list does not grow.
    """
    if s.get("vertical_mode") != "drill":
        return
    _record_legacy_combinations(ws, s)
    _record_block_combinations(ws, s)
    _dedupe_written_combinations(ws, s)


def step_vertical(ws, s):
    """Modes: drill (default) scores the candidates at every layer, except that a stated first dimension is
    cut first, and so is the first of a proposed order when the whole number is quiet; each cuts every dimension from the top and then merges slots that are one cause; fixed cuts the
    given order without scoring (the 0.1 behaviour)."""
    m = s["metric"]
    order, stated, pr = _order(ws, s)
    has_order = bool(pr.get("order")) and pr.get("status") in ("proposed", "confirmed")
    mode = s["config"].get("mode") or pr.get("mode", "drill")
    mode = "drill" if mode == "auto" else mode
    depth = int(s["config"].get("max_depth", param(ws, "search_max_depth")))
    top_k = int(param(ws, "search_top_k"))
    s["vertical_mode"] = mode
    s["config_used"] = {"mode": mode, "max_depth": depth, "top_k": top_k}
    if mode == "each":
        _each(ws, s, order)
        return _finish_cuts(ws, s, "explain")
    if has_families(ws) and not stated and mode == "drill":
        path = route_drill(ws, s, depth, top_k, lambda dim, filters, path, cand, cands, rule: _cut(
            ws, s, dim, filters, path, "layer", cand, cands, rule=rule))
        for x in s["slots"]:
            x["leaf"] = False
        if s["slots"]:
            s["slots"][-1]["leaf"] = True
        if len(path) >= 2:
            _cross_check(ws, s, path)
        _record_combinations(ws, s)
        return _finish_cuts(ws, s, "explain")
    filters, path = dict(s["filters"]), []
    for layer in range(depth):
        left = [d for d in order if d not in filters]
        if not left:
            break
        rule = "highest_score"
        if mode == "fixed" or (layer == 0 and stated):
            dim, cands = left[0], None
            rule = "fixed_order" if mode == "fixed" and not (layer == 0 and stated) else "stated_order"
        else:
            cands = sorted((search.candidate(ws, m, d, s["base"], s["current"], filters) for d in left),
                           key=lambda c: c["score"], reverse=True)
            cands = [c for c in cands if "error" not in c] or cands
            dim = cands[0]["dimension"]
            # When nothing moved, the scores say nothing (every candidate is near zero), so the order the person
            # gave decides what to show first. The scores stay in the record.
            if layer == 0 and has_order and search.overall_quiet(ws, s, "first", 0):
                first = next((c for c in cands if c["dimension"] == left[0]), None)
                if first is not None:
                    dim, rule = first["dimension"], "quiet_user_order"
                    cands = [first] + [c for c in cands if c is not first]
        if layer == 0:
            s["notes"].append({"first_cut": {"dimension": dim, "rule": rule}})
        cand = next((c for c in cands or [] if c["dimension"] == dim), None)
        cut = _cut(ws, s, dim, filters, path, "layer", cand, (cands or [])[:top_k] if cands else None, rule=rule)
        if cut is None or cut["decision"]["then"].get("action") != "drill":
            break
        key = cut["result"]["top1_key"]
        s["slots"].append(_slot(ws, s, dim, key, path, filters, len(s["cuts"]) - 1))
        filters[dim] = key
        path.append((dim, key))
    for x in s["slots"]:
        x["leaf"] = False
    if s["slots"]:
        s["slots"][-1]["leaf"] = True
    if len(path) >= 2:
        _cross_check(ws, s, path)
    if mode == "drill":
        _record_combinations(ws, s)
    return _finish_cuts(ws, s, "explain")


def _cross_check(ws, s, path):
    """Cut the second-to-last dimension inside the last value: if it points back to the same value, the two
    layers describe one cell, and the report can say so from both sides."""
    (d1, v1), (d2, v2) = path[-2], path[-1]
    scope = {**s["filters"], **{d: v for d, v in path[:-2]}, d2: v2}
    cut = _cut(ws, s, d1, scope, path[-1:], "cross_check", rule="cross_check")
    if cut is not None:
        cut["confirms"] = cut["result"]["top1_key"] == v1
        s["slots"][-1]["cross_check"] = {"cut": len(s["cuts"]) - 1, "confirms": cut["confirms"]}


def _cell_share(ws, s, a, b):
    """How much of each slot's contribution sits in their shared cell (a, b slots cut from the top)."""
    m = s["metric"]
    try:
        seg = ws.segments(m, [a["dimension"], b["dimension"]], s["base"], s["current"], s["filters"])
        r = search.op_for(ws, m).decompose(seg)
    except ValueError:
        return None, None
    vf = search.value_field(ws, m)
    cell = next((x[vf] for x in r["segments"] if x["key"] == f"{a['value']} / {b['value']}"), 0.0)
    va = next(x[vf] for x in s["cuts"][a["cut"]]["result"]["segments"] if x["key"] == a["value"])
    vb = next(x[vf] for x in s["cuts"][b["cut"]]["result"]["segments"] if x["key"] == b["value"])
    return (cell / va if va else None), (cell / vb if vb else None)


def _each(ws, s, order):
    for dim in order:
        if dim in s["filters"]:
            continue
        cut = _cut(ws, s, dim, s["filters"], [], "each", rule="each")
        if cut and cut["decision"]["then"].get("action") == "drill":
            s["slots"].append(_slot(ws, s, dim, cut["result"]["top1_key"], [], s["filters"], len(s["cuts"]) - 1))
    for x in s["slots"]:
        x["leaf"] = True
    need = param(ws, "same_cause_min_share")
    merged = []
    for i, a in enumerate(s["slots"]):
        for b in s["slots"][i + 1:]:
            if not (a["leaf"] and b["leaf"]):
                continue
            sa, sb = _cell_share(ws, s, a, b)
            s["notes"].append({"same_cause_test": [a["id"], b["id"]], "cell_share_of_each": [sa, sb]})
            if sa is not None and sb is not None and sa >= need and sb >= need:
                a["leaf"] = b["leaf"] = False
                new = _slot(ws, s, b["dimension"], b["value"], [(a["dimension"], a["value"])], s["filters"], b["cut"])
                new.update(leaf=True, merged_from=[a["id"], b["id"]], cell_share_of_each=[sa, sb])
                merged.append(new)
    s["slots"].extend(merged)


def step_second_sides(ws, s):
    m = s["metric"]
    comp = next(c for c in ws.model.get("comparisons", []) if c["id"] == s["config"]["compare"])
    dim, (a, b) = comp["dimension"], comp["sides"]
    seg = (s["config"].get("dimensions") or [comp.get("segment_by")])[0]
    fa, fb = {**s["filters"], dim: a}, {**s["filters"], dim: b}
    sa = ws.segments(m, seg, s["base"], s["current"], fa)
    sb = ws.segments(m, seg, s["base"], s["current"], fb)
    try:
        if ws.metrics[m].get("kind") == "ratio":
            # gap = side A's rate change - side B's rate change, split by segment and by structure / rate.
            res = second_order.across_time_rate(sb, sa, label=comp["id"])
            res.update(operator="second_order_sides_rate", growth_a=res["growth_w2"], growth_b=res["growth_w1"], gap=res["growth_change"])
        else:
            res = second_order.across_sides(sa, sb, label=comp["id"], names=(a, b))
    except ValueError as exc:
        err = {"dimension": seg, "filters": dict(s["filters"]), "error": str(exc)}
        if has_families(ws):
            err.update(rule="second_sides", reach="unsupported", based_on_inferred=based_on_inferred(ws, seg))
        s["errors"].append(err)
        return _finish_cuts(ws, s, "explain")
    res["comparison"] = comp["id"]
    g = search.gate(ws, s, res, "second")
    hit = _decide(ws, "stop.cut", {"result": res, "cut": g}, s) or {"then": {"action": "stop"}}
    cut = {"dimension": seg, "path": [], "filters": dict(s["filters"]), "sides": [a, b],
           "side_dimension": dim, "result": res, "decision": hit, "gate": g, "role": "layer"}
    _stamp_cut(ws, cut, "second_sides")
    s["cuts"].append(cut)
    if hit["then"].get("action") == "drill":
        s["slots"].append({**_slot(ws, s, seg, res["top1_key"], [], s["filters"], len(s["cuts"]) - 1,
                                   extra=[(dim, a), (dim, b)]), "leaf": True})
    return _finish_cuts(ws, s, "explain")


def step_second_time(ws, s):
    m = s["metric"]
    w2, b2 = s["current"], s["base"]
    w1, b1 = _second_time_windows(ws, s)
    pr = (ws.model.get("priorities") or {}).get(m, {})
    stated = bool(s["config"].get("dimensions") or (pr.get("order") and pr.get("status") == "confirmed"))
    if has_families(ws) and not stated:
        pref = [d for d in route_preference(ws, m) if d in ws.metric_dimensions(m)]
        seg = pref[0] if pref else sorted(ws.metric_dimensions(m))[0]
    else:
        seg = (s["config"].get("dimensions") or pr.get("order") or sorted(ws.metric_dimensions(m)))[0]
    s1 = ws.segments(m, seg, b1, w1, s["filters"])
    s2 = ws.segments(m, seg, b2, w2, s["filters"])
    fn = second_order.across_time_rate if ws.metrics[m].get("kind") == "ratio" else second_order.across_time
    try:
        res = fn(s1, s2, label=seg)
    except ValueError as exc:
        err = {"dimension": seg, "filters": dict(s["filters"]), "error": str(exc)}
        if has_families(ws):
            err.update(rule="second_time", reach="unsupported", based_on_inferred=based_on_inferred(ws, seg))
        s["errors"].append(err)
        return _finish_cuts(ws, s, "explain")
    res["previous_window"], res["previous_base"] = [w1[0], w1[1]], [b1[0], b1[1]]
    g = search.gate(ws, s, res, "second")
    hit = _decide(ws, "stop.cut", {"result": res, "cut": g}, s) or {"then": {"action": "stop"}}
    cut = {"dimension": seg, "path": [], "filters": dict(s["filters"]), "result": res, "decision": hit,
           "gate": g, "role": "layer"}
    _stamp_cut(ws, cut, "second_time")
    s["cuts"].append(cut)
    if hit["then"].get("action") == "drill":
        s["slots"].append({**_slot(ws, s, seg, res["top1_key"], [], s["filters"], len(s["cuts"]) - 1), "leaf": True})
    return _finish_cuts(ws, s, "explain")


def _anchor(ws, s, slot):
    """The decomposition row the slot stands for (for a merged slot, the shared cell)."""
    cut = s["cuts"][slot["cut"]]
    if slot.get("merged_from"):
        try:
            a = next(x for x in s["slots"] if x["id"] == slot["merged_from"][0])
            seg = ws.segments(s["metric"], [a["dimension"], slot["dimension"]], s["base"], s["current"], s["filters"])
            r = search.op_for(ws, s["metric"]).decompose(seg)
            return next((x for x in r["segments"] if x["key"] == f"{a['value']} / {slot['value']}"), None)
        except ValueError:
            return None
    return next((x for x in cut["result"].get("segments", []) if x["key"] == slot["value"]), None)


def step_explain(ws, s):
    world = World(ws)
    suspect = s["quality"].get("suspect")
    ratio = ws.metrics[s["metric"]].get("kind") == "ratio"
    for slot in s["slots"]:
        pairs = [tuple(p) for p in slot["path"]] + [(slot["dimension"], slot["value"])] + \
                [tuple(p) for p in slot["extra"]] + list(slot["filters"].items())
        ctx = world.context(pairs)
        mech, events, actions = world.cite(s["metric"], ctx, s["current"])
        anchor = _anchor(ws, s, slot)
        term = dominant_term(anchor) if s["order"] == "first" else "change"
        slot["dominant_term"] = term
        cites, external = [], []
        for e in mech:
            cites.append({"kind": "mechanism", "id": e["id"], "status": e["status"], "source": e.get("source"),
                          "explains": fit(e, s["base"], s["current"], term)})
        for e in events:
            item = {"kind": "event", "id": e["id"], "status": e["status"], "source": e.get("source"),
                    "external": e.get("kind") == "external", "explains": fit(e, s["base"], s["current"], term)}
            if item["external"]:
                if s["order"] == "first":
                    f = slot["filters"]
                    scope_delta = ws.total(s["metric"], s["current"], f) - ws.total(s["metric"], s["base"], f)
                    item["checks"] = external_checks(ws, world, e, s["metric"], s["base"], s["current"], f, scope_delta)
                else:
                    item["checks"] = {"status": "timing_only", "note": "slice and size checks need a first-order question"}
                external.append(item)
            cites.append(item)
        # A record explains a slot only if it fits the change and someone vouches for it: confirmed by the user, or
        # (for an outside event) passed the three checks. A proposed record from a document or a system table that
        # fits is a hypothesis "to confirm" until the user confirms it.
        explains = [c for c in cites if c["explains"] == "change"
                    and (c["checks"]["status"] == "supported" if c.get("external") else c["status"] == "confirmed")]
        pending = [c for c in cites if c["explains"] == "change" and not c.get("external") and c["status"] == "proposed"]
        slot["context"] = sorted(ctx)
        slot["citations"] = cites
        slot["actions"] = [a["id"] for a in actions]
        if suspect:
            slot["status"] = "data_suspect"
        else:
            slot["status"] = "explained" if explains else "hypothesis" if (external or pending) else "gap"
        slot["pending_confirmation"] = [c["id"] for c in pending]
        if not slot.get("leaf", True):
            continue
        if slot["status"] == "gap":
            s["gaps"].append({"slot": slot["id"], "metric": s["metric"], "dimension": slot["dimension"],
                              "value": slot["value"], "context": sorted(ctx), "dominant_term": term,
                              "cited_but_cannot_explain": [c["id"] for c in cites if c["explains"] != "change"]})
        for c in cites:
            if c["status"] == "proposed" or c.get("external"):
                s["to_confirm"].append({"slot": slot["id"], **{k: c[k] for k in ("kind", "id", "status")}})
    leaves = [x for x in s["slots"] if x.get("leaf", True)]
    explained = sum(1 for x in leaves if x["status"] == "explained")
    s["coverage"] = {"explained": explained, "slots": len(leaves),
                     "share": None if suspect or not leaves else explained / len(leaves),
                     "data_suspect": bool(suspect)}
    return "actions"


def step_actions(ws, s):
    seen = []
    for slot in s["slots"]:
        if slot["status"] in ("explained", "hypothesis"):
            seen.extend(a for a in slot["actions"] if a not in seen)
    s["actions"] = seen
    s["narrative"] = narrative.build(ws, s)
    s["charts"] = narrative.charts(ws, s)
    return "checks"


def _results(s):
    yield from s["horizontal"]
    for c in s["cuts"]:
        yield c["result"]


def _cut_dims(cut) -> list[str]:
    d = cut["dimension"]
    return [d] if isinstance(d, str) else list(d)


def _blank_rows_outside_groups(ws, s, cut) -> bool:
    """True when blank dimension values leave rows in no group of this cut."""
    dims = [d for d in _cut_dims(cut) if d in ws.dimensions]
    if not dims:
        return False
    try:
        for mid in ws.metric_measures(s["metric"]):
            for w in (s["current"], s["base"]):
                blank, _rows = quality.blank_share(ws, mid, dims, w, cut["filters"])
                if blank:
                    return True
    except (KeyError, ValueError):
        return False
    return False


def _agg_cannot_add_across_groups(ws, s) -> bool:
    """True when a measure of this metric is not an aggregation that adds across groups.

    Based on aggregation kind only (count_distinct of a non-unique column; mean/min/max),
    never on role names, field names, or units.
    """
    try:
        for mid in ws.metric_measures(s["metric"]):
            spec = ws.measures[mid]
            agg = spec.get("agg")
            if agg in ("mean", "min", "max"):
                return True
            if agg == "count_distinct" and not ws._row_unique(spec["source"], spec["column"]):
                return True
    except (KeyError, ValueError):
        return False
    return False


def _why_short(ws, s, cut) -> str:
    """What a shortfall of the groups is made of, when the data can show it: rows with a blank in the cut's dimension."""
    dims = _cut_dims(cut)
    try:
        # Prefer blank-dim explanation when present; else non-additive distinct-count wording.
        usable = [d for d in dims if d in ws.dimensions]
        parts = []
        for mid in ws.metric_measures(s["metric"]):
            for tag, w in (("current", s["current"]), ("base", s["base"])):
                blank, rows = quality.blank_share(ws, mid, usable, w, cut["filters"])
                if blank:
                    parts.append(f"{blank:,} of {rows:,} rows ({blank / rows:.1%}) in the {tag} period")
            if parts:
                return f"; blank {', '.join(usable)} on " + " and ".join(parts) + ", and rows with a blank value fall in no group"
        for mid in ws.metric_measures(s["metric"]):
            spec = ws.measures[mid]
            if spec["agg"] == "count_distinct" and not ws._row_unique(spec["source"], spec["column"]):
                return (f"; {mid} counts distinct {spec['column']} and the same {spec['column']} appears in more than one "
                        f"{', '.join(dims)}, so it is counted in each group and the groups cannot be added up")
    except (KeyError, ValueError):
        return ""
    return ""


def _reconcile(ws, s):
    """Independent check: the groups of every first-order cut add up to the total computed without grouping.

    Returns (ok, detail, soft). soft=True when the only mismatches are from an aggregation that
    cannot be added across groups and no blank dimension left rows outside every group — record
    the mismatch (check may still fail) but do not block the whole run.
    """
    hard, soft = [], []
    for c in s["cuts"]:
        r = c["result"]
        if r.get("operator") not in ("additive", "divisive"):
            continue
        f = c["filters"]
        if r["operator"] == "additive":
            pairs = [(r["total_base"], ws.total(s["metric"], s["base"], f)), (r["total_cur"], ws.total(s["metric"], s["current"], f))]
        else:
            m = ws.metrics[s["metric"]]
            seg = r["segments"]
            pairs = [(math.fsum(x["num_base"] for x in seg), ws.total(m["numerator"], s["base"], f)),
                     (math.fsum(x["den_base"] for x in seg), ws.total(m["denominator"], s["base"], f)),
                     (math.fsum(x["num_cur"] for x in seg), ws.total(m["numerator"], s["current"], f)),
                     (math.fsum(x["den_cur"] for x in seg), ws.total(m["denominator"], s["current"], f))]
        mismatched = False
        detail = ""
        for got, want in pairs:
            if not math.isclose(got, want, rel_tol=1e-9, abs_tol=1e-6):
                mismatched = True
                detail = f"{c['dimension']}: groups add to {got:,.2f}, total is {want:,.2f}" + _why_short(ws, s, c)
                break
        if not mismatched:
            continue
        if _blank_rows_outside_groups(ws, s, c):
            hard.append(detail)
        elif _agg_cannot_add_across_groups(ws, s):
            soft.append(detail)
        else:
            hard.append(detail)
    if hard:
        return False, "; ".join(hard), False
    if soft:
        return False, "; ".join(soft), True
    return True, "", False


def _is_proportion_ratio(ws, metric_name: str) -> bool:
    """count/count is not evidence of a part-over-whole bound. Kept as a stub → always False."""
    return False


def _source_key_cols(ws, source_name: str) -> list[str]:
    spec = (ws.sources.specs or {}).get(source_name) or {}
    keys = spec.get("key")
    if isinstance(keys, str):
        return [keys]
    return list(keys or [])


def _aggregation_knowledge_blob(ws) -> str:
    """Text that may declare how a measure should be aggregated (knowledge / model notes)."""
    parts: list[str] = []
    for g in (ws.model.get("glossary") or []):
        if isinstance(g, dict):
            parts.append(str(g.get("content") or ""))
    know = Path(ws.root) / "knowledge" / "records.jsonl"
    if know.is_file():
        try:
            parts.append(know.read_text(encoding="utf-8"))
        except OSError:
            pass
    for _name, meas in (ws.measures or {}).items():
        if not isinstance(meas, dict):
            continue
        parts.append(str(meas.get("content") or ""))
        parts.append(str((meas.get("additivity_basis") or {}).get("why") or ""))
        parts.append(str(meas.get("declared_agg") or ""))
    for _name, metric in (ws.metrics or {}).items():
        if isinstance(metric, dict):
            parts.append(str(metric.get("content") or ""))
    return "\n".join(parts)


def _declared_agg_from_knowledge(blob: str, col: str, metric_name: str) -> str | None:
    """Parse an explicit aggregation declaration for this column/metric from knowledge text."""
    if not blob:
        return None
    patterns = [
        rf"\b{re.escape(metric_name)}\s*=\s*(sum|count_distinct|count|mean|min|max)\s*\(\s*{re.escape(col)}\s*\)",
        rf"\b{re.escape(col)}\s*=\s*(sum|count_distinct|count|mean|min|max)\s*\(\s*{re.escape(col)}\s*\)",
        rf"\b(sum|count_distinct|count|mean|min|max)\s*\(\s*{re.escape(col)}\s*\)",
    ]
    for pat in patterns:
        m = re.search(pat, blob, re.I)
        if m:
            return m.group(1).lower()
    return None


def _measure_aggregation_error(ws, metric_name: str) -> str | None:
    """Independent aggregation-error evidence for ratios_within_bounds (no role/unit/name lists).

    Evidence used here:
    - sum of a declared source key (summing identifiers);
    - knowledge/model text declares an agg for the column that disagrees with the measure.

    Runtime segment-vs-total conservation is the existing check segments_add_up_to_total
    (_reconcile), not re-implemented here as a name-based rule.
    """
    metric = ws.metrics.get(metric_name) or {}
    mid = metric.get("measure")
    if not mid:
        return None
    meas = ws.measures.get(mid) or {}
    agg = meas.get("agg")
    col = meas.get("column")
    src = meas.get("source")
    if not agg or not col:
        return None
    keys = _source_key_cols(ws, src)
    label = metric.get("label", {})
    if isinstance(label, dict):
        label_s = label.get(ws.lang) or label.get("en") or metric_name
    else:
        label_s = str(label or metric_name)

    if agg == "sum" and col in keys:
        if ws.lang == "zh":
            return f"{label_s}：对来源键列 {col} 做了 sum（把编号加总），汇总方式出错。"
        return f"{label_s}: sums source key column {col} (adding identifiers) — aggregation error."

    blob = _aggregation_knowledge_blob(ws)
    declared = _declared_agg_from_knowledge(blob, str(col), metric_name)
    if declared and declared != str(agg).lower():
        if ws.lang == "zh":
            return (
                f"{label_s}：知识/模型说明应为 {declared}({col})，度量实际是 {agg}——"
                f"汇总方式与说明不一致。"
            )
        return (
            f"{label_s}: knowledge/model declares {declared}({col}) but the measure uses {agg} — "
            f"aggregation disagrees with the declaration."
        )

    return None


def _ratio_aggregation_error(ws, ratio_name: str) -> str | None:
    """Aggregation-error evidence on either side of a ratio (or the ratio metric itself)."""
    m = ws.metrics.get(ratio_name) or {}
    if m.get("kind") != "ratio":
        return _measure_aggregation_error(ws, ratio_name)
    for side in (m.get("numerator"), m.get("denominator")):
        if not side:
            continue
        err = _measure_aggregation_error(ws, side)
        if err:
            return err
    return None


def _ratios_in_run(ws, s) -> list:
    """Every ratio metric the run's metric tree expands (not gated on count/count)."""
    names = []
    asked = s.get("metric")
    if asked and (ws.metrics.get(asked) or {}).get("kind") == "ratio":
        names.append(asked)
    tree = s.get("tree") or {}
    used_ids = set(tree.get("identities") or [])
    if not used_ids and asked:
        used = []
        _expand(ws, asked, s.get("filters") or {}, set(), used)
        used_ids = {i["id"] for i in used}
    for ident in ws.model.get("identities", []):
        if ident.get("id") not in used_ids:
            continue
        for factor in ident.get("factors", []):
            if isinstance(factor, str) and (ws.metrics.get(factor) or {}).get("kind") == "ratio":
                names.append(factor)
        left = ident.get("left")
        if isinstance(left, str) and (ws.metrics.get(left) or {}).get("kind") == "ratio":
            names.append(left)
    return list(dict.fromkeys(names))


def _check_ratios_within_bounds(ws, s) -> list:
    """Block only when independent aggregation-error evidence exists on a ratio in the tree.

    Ratio > 1 alone is a hint (recorded on s['notes']), never a block. count/count units
    are not evidence. When evidence fires, the message still quotes the observed totals
    so callers can see the magnitude (e.g. 10571%).
    """
    from .defaults import param

    issues = []
    max_ratio = param(ws, "ratio_proportion_max")
    zh = ws.lang == "zh"
    notes = s.setdefault("notes", [])

    for ratio_name in _ratios_in_run(ws, s):
        m = ws.metrics.get(ratio_name) or {}
        ratio_label = m.get("label", {})
        if isinstance(ratio_label, dict):
            ratio_label = ratio_label.get(ws.lang, ratio_label.get("en", ratio_name))
        else:
            ratio_label = str(ratio_label) if ratio_label else ratio_name

        evidence = _ratio_aggregation_error(ws, ratio_name)
        try:
            base_val = ws.total(ratio_name, s["base"], s["filters"])
            cur_val = ws.total(ratio_name, s["current"], s["filters"])
        except Exception:
            if evidence:
                issues.append(evidence)
            continue

        over = (
            base_val < 0 or base_val > max_ratio or cur_val < 0 or cur_val > max_ratio
        )
        if evidence:
            if zh:
                issues.append(
                    f"{ratio_label}：基期 {base_val:.2%}，本期 {cur_val:.2%}——"
                    f"汇总方式出错（{evidence}）。"
                )
            else:
                issues.append(
                    f"{ratio_label}: base {base_val:.2%}, current {cur_val:.2%} - "
                    f"aggregation error ({evidence})."
                )
            continue

        if over:
            if zh:
                notes.append({
                    "ratio_hint": ratio_name,
                    "detail": (
                        f"{ratio_label}：基期 {base_val:.2%}，本期 {cur_val:.2%}——"
                        f"大于 {max_ratio:.0%}，仅提示；无独立汇总错误证据，不阻断。"
                    ),
                })
            else:
                notes.append({
                    "ratio_hint": ratio_name,
                    "detail": (
                        f"{ratio_label}: base {base_val:.2%}, current {cur_val:.2%} - "
                        f"above {max_ratio:.0%}; hint only — no independent aggregation-error evidence."
                    ),
                })

    return issues


def _base_has_data_detail(failed_windows: list) -> str:
    """Bilingual detail for a failed base_has_data check (zh then en, joined by ' / ')."""
    if not failed_windows:
        return ""
    zh_reason = {"row_count_zero": "行数为 0", "denominator_zero": "分母合计为 0"}
    en_reason = {"row_count_zero": "row count is 0", "denominator_zero": "denominator sums to 0"}
    zh_win = {"current": "本期", "base": "基期", "previous": "上期", "previous_base": "上期的基期"}
    en_win = {"current": "current", "base": "base", "previous": "previous period",
              "previous_base": "previous base"}
    zh_parts, en_parts = [], []
    for fw in failed_windows:
        r = fw["reason"]
        zh_parts.append(f"{zh_win.get(fw['window'], fw['window'])}（{fw['start']} 至 {fw['end']}）"
                        f"{zh_reason.get(r, r)}")
        en_parts.append(f"{en_win.get(fw['window'], fw['window'])} ({fw['start']} to {fw['end']}): "
                        f"{en_reason.get(r, r)}")
    return "；".join(zh_parts) + " / " + "; ".join(en_parts)


_CUT_ERR_ZH = {
    "total denominator is zero in one period; the rate is undefined": "某一期的分母合计为 0，比率没有定义",
    "base total is zero; growth is undefined": "基期合计为 0，增长率没有定义",
}


def _cut_errors_detail(errors: list, base_entirely_empty: bool) -> str:
    """Bilingual detail for cut_errors (pass, fail, or skipped when the whole base is empty)."""
    if base_entirely_empty:
        return "整个基期为空，不单独报某一刀 / the whole base period is empty; individual cut errors are not reported separately"
    parts_zh, parts_en = [], []
    for e in errors:
        dim = e.get("dimension", "?")
        err_msg = e.get("error", "")
        err_zh = _CUT_ERR_ZH.get(err_msg, err_msg)
        parts_zh.append(f"「{dim}」这一刀在基期算不出来：{err_zh}")
        parts_en.append(f"cut by \"{dim}\" could not be computed in the base period: {err_msg}")
    return "；".join(parts_zh) + " / " + "; ".join(parts_en)


def step_checks(ws, s):
    checks = []

    def add(name, ok, detail="", status=None):
        tier = CHECK_TIERS.get(name, "wrong")
        # Only an explicit skip carries status (main decision 2026-12-04); the appendix uses c.get("status").
        entry = {"check": name, "pass": bool(ok), "detail": detail, "tier": tier}
        if status is not None:
            entry["status"] = status
        checks.append(entry)

    add("workspace_valid", not s["problems"], "; ".join(s["problems"][:5]))
    q = s["quality"]
    add("data_quality", not q.get("suspect"),
        "data in doubt: " + ", ".join(q.get("failed", [])) if q.get("suspect") else "")
    n_cur, n_base = s["window_days"]
    add("windows_same_length", n_cur == n_base or s.get("per_day"),
        f"current has {n_cur} days, base has {n_base}; a change between windows of different length is not comparable "
        "(re-run with per_day: true to compare daily averages)")

    windows_ok, failed_windows = _all_comparison_windows_check(ws, s)
    s["empty_windows"] = failed_windows
    # "whole base empty" for cut_errors skip / identities: the base window itself has no data.
    base_window_empty = any(w["window"] == "base" for w in failed_windows)
    add("base_has_data", windows_ok,
        _base_has_data_detail(failed_windows) if not windows_ok else "")

    # cut_errors: same data tier as base_has_data. When the base window is empty, skip it.
    cut_errs = _analysis_errors(s["errors"])
    if base_window_empty:
        add("cut_errors", True, _cut_errors_detail(cut_errs, True), status="skipped")
    else:
        add("cut_errors", not cut_errs,
            _cut_errors_detail(cut_errs, False) if cut_errs else "")

    # identities_computable only when the base window is not empty (a single cut error no longer skips it)
    if not s["problems"] and not base_window_empty:
        dp = data_problems(ws, s["current"]) + data_problems(ws, s["base"])
        if s["filters"]:
            dp += data_problems(ws, s["current"], s["filters"]) + data_problems(ws, s["base"], s["filters"])
        add("identities_computable", not dp, "; ".join(dp[:5]))

    ratio_issues = _check_ratios_within_bounds(ws, s)
    add("ratios_within_bounds", not ratio_issues, "; ".join(ratio_issues[:3]))

    _rec = _reconcile(ws, s)
    # Tests may monkeypatch a 2-tuple (ok, detail); product returns (ok, detail, soft).
    if len(_rec) == 2:
        reconcile_ok, reconcile_detail = _rec
        reconcile_soft = False
    else:
        reconcile_ok, reconcile_detail, reconcile_soft = _rec
    add("segments_add_up_to_total", reconcile_ok, reconcile_detail)
    if reconcile_soft and not reconcile_ok:
        # Record the mismatch for the model; do not treat as a wrong-tier block.
        checks[-1]["tier"] = "evidence"
        s.setdefault("notes", []).append({
            "reconcile_hint": True,
            "detail": reconcile_detail,
        })
    bad = [r.get("label") for r in _results(s) if not r.get("closed")]
    add("every_decomposition_closes", not bad, ", ".join(map(str, bad)))
    off = []
    for c in s["cuts"]:
        shares = [x.get("share") for x in c["result"].get("segments", [])]
        if shares and all(x is not None for x in shares) and not math.isclose(math.fsum(shares), 1.0, abs_tol=1e-9):
            off.append(c["dimension"])
    add("contribution_shares_sum_to_100pct", not off, ", ".join(off))

    # Main chart accounting: read charts.waterfall itself (not parts_closed / shares_sum_to_one flags).
    base_has = next((c for c in checks if c["check"] == "base_has_data"), None)
    main_ok, main_detail, main_status = _main_chart_adds_up(s, base_has_data_failed=bool(base_has and not base_has["pass"]))
    add("main_chart_adds_up", main_ok, main_detail, status=main_status)
    if main_status is None and not main_ok:
        # Same principle as soft reconcile: when the aggregation cannot be added across
        # groups and no blank dim left rows out, record but do not wrong-tier block.
        blank_out = any(_blank_rows_outside_groups(ws, s, c) for c in (s.get("cuts") or []))
        if _agg_cannot_add_across_groups(ws, s) and not blank_out:
            checks[-1]["tier"] = "evidence"
            s.setdefault("notes", []).append({"chart_hint": True, "detail": main_detail})
        else:
            from . import waterfall as wf_mod
            narr = s.get("narrative")
            if isinstance(narr, dict):
                narr["decomposition_sentence"] = wf_mod.sentence_main_chart_blocked()

    add("every_slot_explained_or_flagged",
        all(x.get("status") in ("explained", "hypothesis", "gap", "data_suspect") for x in s["slots"]))
    claimed = [x["id"] for x in s["slots"] if x["status"] == "explained"
               and not any(c.get("explains") == "change" for c in x["citations"])]
    add("explanations_fit_the_change", not claimed, ", ".join(claimed))
    unproven = [x["id"] for x in s["slots"] if x["status"] == "explained"
                and all(c.get("external") and c["checks"]["status"] != "supported" for c in x["citations"])]
    add("outside_events_not_stated_as_fact", not unproven, ", ".join(unproven))
    add("every_cut_went_through_a_decision_table", all(c.get("decision", {}).get("table") for c in s["cuts"]))
    s["checks"] = checks
    s["blocked"] = any(not c["pass"] and c["tier"] == "wrong" for c in checks)
    s["data_suspect"] = any(not c["pass"] and c["tier"] == "data" for c in checks)
    return "record"


def _main_chart_adds_up(s, *, base_has_data_failed: bool) -> tuple[bool, str, str | None]:
    """Return (pass, detail, status). status='skipped' when the check is not applicable."""
    from .ops.common import is_closed

    fail_en = ("One step in the main chart is not a finite number, or the steps do not add up "
               "to the net change; do not use this breakdown.")
    fail_zh = "主图里有一步不是有限数字，或各步加起来不等于总变化；这份报告的拆解不能用。"
    fail = f"{fail_zh} / {fail_en}"
    if base_has_data_failed:
        return True, "基期没有数据 / base period has no data", "skipped"
    charts = s.get("charts") or {}
    skip = charts.get("waterfall_skip") or {}
    wf = charts.get("waterfall")
    if wf is None:
        reason = skip.get("reason") or "no_main_chart"
        if reason == "no_cut":
            detail = "本次没有做切分，没有主图 / no cut was made, so there is no main chart"
        elif reason == "non_additive_ratio_parts":
            detail = ("分子或分母不能按段相加，未画主图 / "
                      "numerator or denominator cannot be added across segments; no main chart")
        else:
            detail = "没有主图 / no main chart"
        return True, detail, "skipped"
    fields = [wf.get("base"), wf.get("current"), wf.get("net_change")]
    for st in wf.get("steps") or []:
        fields.append(st.get("value"))
        fields.append(st.get("share_of_net"))
    if any(not isinstance(x, (int, float)) or not math.isfinite(float(x)) for x in fields if x is not None):
        # share_of_net may be 0 when net is 0; None is not allowed on a drawn chart step.
        return False, fail, None
    if any(x is None for x in (wf.get("base"), wf.get("current"), wf.get("net_change"))):
        return False, fail, None
    for st in wf.get("steps") or []:
        if st.get("value") is None or st.get("share_of_net") is None:
            return False, fail, None
    net = float(wf["net_change"])
    values = [float(st["value"]) for st in wf["steps"]]
    if not is_closed(net, values):
        return False, fail, None
    share_sum = math.fsum(float(st["share_of_net"]) for st in wf["steps"])
    if net and abs(share_sum - 1.0) > 1e-9:
        return False, fail, None
    return True, "", None


STEPS = {"frame": step_frame, "quality": step_quality, "qualify": step_qualify, "horizontal": step_horizontal, "vertical": step_vertical,
         "second_sides": step_second_sides, "second_time": step_second_time, "explain": step_explain,
         "actions": step_actions, "checks": step_checks}

PHASES = {
    "frame": "P0",
    "quality": "P1",
    "qualify": "P2",
    "horizontal": "P2",
    "vertical": "P2",
    "second_sides": "P2",
    "second_time": "P2",
    "explain": "P3",
    "actions": "P4",
    "checks": "P5",
    "record": "P5",
}

CHECK_TIERS = {
    "workspace_valid": "wrong",
    "identities_computable": "wrong",
    "segments_add_up_to_total": "wrong",
    "every_decomposition_closes": "wrong",
    "contribution_shares_sum_to_100pct": "wrong",
    "main_chart_adds_up": "wrong",
    "ratios_within_bounds": "wrong",
    "data_quality": "data",
    "windows_same_length": "data",
    "base_has_data": "data",
    "cut_errors": "data",
    "every_slot_explained_or_flagged": "evidence",
    "explanations_fit_the_change": "evidence",
    "outside_events_not_stated_as_fact": "evidence",
    "every_cut_went_through_a_decision_table": "evidence",
}


def _replace_nonfinite(obj, *, found: list | None = None):
    """Replace NaN/inf floats with None in-place; append plain paths to `found`."""
    found = found if found is not None else []
    if isinstance(obj, float):
        if not math.isfinite(obj):
            found.append(True)
            return None
        return obj
    if isinstance(obj, dict):
        for k, v in list(obj.items()):
            obj[k] = _replace_nonfinite(v, found=found)
        return obj
    if isinstance(obj, list):
        for i, v in enumerate(obj):
            obj[i] = _replace_nonfinite(v, found=found)
        return obj
    return obj


def sanitize_record_for_write(s: dict) -> list[str]:
    """Scrub non-finite floats before writing outputs. Returns plain-language notes if any were found."""
    found: list = []
    _replace_nonfinite(s, found=found)
    notes = []
    if found:
        notes.append("某处数字不是有限数字，已不写出 / a number somewhere was not finite and was not written out")
        # Gate via the same wrong-tier check so we do not add a second check name.
        checks = s.get("checks") or []
        hit = next((c for c in checks if c.get("check") == "main_chart_adds_up"), None)
        detail = ("主图里有一步不是有限数字，或各步加起来不等于总变化；这份报告的拆解不能用。 / "
                  "One step in the main chart is not a finite number, or the steps do not add up "
                  "to the net change; do not use this breakdown.")
        if hit is None:
            checks.append({"check": "main_chart_adds_up", "pass": False, "detail": detail, "tier": "wrong"})
            s["checks"] = checks
        elif hit.get("status") == "skipped" or hit.get("pass"):
            hit["pass"] = False
            hit.pop("status", None)
            hit["detail"] = detail
        s["blocked"] = True
        narr = s.get("narrative")
        if isinstance(narr, dict):
            from . import waterfall as wf_mod
            narr["decomposition_sentence"] = wf_mod.sentence_main_chart_blocked()
        s.setdefault("notes", []).append({"nonfinite_scrubbed": True, "detail": notes[0]})
    return notes


def write_run_outputs(ws: Workspace, s: dict, out_dir: str | Path) -> Path:
    """Write record.json (strict JSON), Markdown, and HTML after scrubbing non-finite floats."""
    from . import report, reportpage

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    sanitize_record_for_write(s)
    (out / "record.json").write_text(
        json.dumps(s, ensure_ascii=False, indent=1, allow_nan=False, default=str), encoding="utf-8")
    for lang in ("zh", "en"):
        (out / f"report.{lang}.md").write_text(report.render(ws, s, lang, out), encoding="utf-8")
        (out / f"report.{lang}.html").write_text(reportpage.render(ws, s, lang, out), encoding="utf-8")
    s["out_dir"] = str(out)
    return out


def _hash(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12] if path.exists() else None


def fingerprint(state: dict) -> str:
    """SHA-256 of the run record without created_at / fingerprint, first 12 hex digits.

    Stable across rewrites of the same run; recomputing from record.json strips those two fields too.
    """
    payload = {k: v for k, v in state.items() if k not in ("created_at", "fingerprint", "earlier_findings")}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def run(
    ws: Workspace | str | Path,
    config: dict,
    out_dir: str | Path | None = None,
    write: bool = True,
    *,
    gate_caller: str | None = None,
    followup_from: str | Path | None = None,
    _recalc_pass: bool = False,
) -> dict:
    from .card import check_card_gate

    ws = ws if isinstance(ws, Workspace) else Workspace(ws)
    ws.run_metric = config.get("metric")
    card_block = check_card_gate(ws, config, gate_caller=gate_caller)
    s = {"config": dict(config), "steps": [], "decisions": [], "horizontal": [], "cuts": [], "slots": [],
         "gaps": [], "to_confirm": [], "notes": [], "actions": [], "checks": [], "blocked": False, "errors": [],
         "definitions": {f: _hash(ws.root / f) for f in ("project.yaml", "model.yaml", "rules.yaml", "world.yaml")},
         "card": card_block, "skipped_sources": []}
    if card_block.get("state") == "absent":
        s["notes"].append({"card": "absent", "reason": card_block.get("reason") or "no exploration"})
    step = "frame"
    try:
        while step != "record":
            nxt = STEPS[step](ws, s)
            s["steps"].append({"step": step, "next": nxt, "phase": PHASES.get(step, "P5")})
            step = nxt
    finally:
        # one run's excluded days and per-day scaling must not leak into the next run on the same workspace
        ws.exclude_days, ws.per_day, ws.run_exclude, ws.run_metric = frozenset(), False, {}, None
    s["steps"].append({"step": "record", "next": None, "phase": "P5"})
    s["run_id"] = config.get("id") or f"{s['metric']}-{s['current'][0]}-{s['current'][1]}"
    s["created_at"] = dt.datetime.now().isoformat(timespec="seconds")
    from .workspace import is_new_route
    if is_new_route(ws.root) and not _recalc_pass:
        from .recalc import apply_new_route_recalc
        apply_new_route_recalc(ws, s, followup_from=followup_from)
    s["fingerprint"] = fingerprint(s)
    from .findings import earlier_findings, sync_candidates

    s["earlier_findings"] = earlier_findings(ws, s["run_id"])
    if write and explored_workspace(ws):
        sync_candidates(ws, s)
    if write:
        out = Path(out_dir) if out_dir else ws.root / "runs" / s["run_id"]
        write_run_outputs(ws, s, out)
    return s
