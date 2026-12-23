"""Data quality evidence: raw counts and statistics only — no threshold verdicts or blocking."""

from __future__ import annotations

import datetime as dt
import math
import statistics

import pandas as pd

from . import date_evidence
from .sources import to_dates
from .windows import days
from .workspace import AuxiliarySourceSkipped

class MissingQualityParam(ValueError):
    """Required quality parameter was not passed by the caller."""

    def __init__(self, name: str):
        self.name = name
        super().__init__(
            f"缺少必填参数「{name}」，请显式传入后再运行。 / "
            f"Missing required parameter \"{name}\". Pass it explicitly and retry."
        )


def _skipped_entry(exc: AuxiliarySourceSkipped) -> dict:
    """Explicit evidence record when an auxiliary table lacks a filter column (not 0; not computed)."""
    return {
        "source": exc.source,
        "missing_columns": list(getattr(exc, "missing_columns", None) or ()),
        "dimensions": list(getattr(exc, "missing_dimensions", None) or ()),
        "reason": "missing_filter_column",
        "not_zero": True,
        "note": (
            f"辅助表「{exc.source}」缺少过滤列，已跳过未计算（不是 0） / "
            f"auxiliary source '{exc.source}' skipped: missing filter column (not 0; not computed)"
        ),
    }


WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _cfg(ws):
    return ws.project.get("quality") or {}


def closed_weekdays(ws) -> set:
    out = set()
    for x in _cfg(ws).get("closed_weekdays", []) or []:
        out.add(x if isinstance(x, int) else WEEKDAYS.index(str(x).lower()))
    return out


def closed_dates(ws) -> set:
    return {dt.date.fromisoformat(str(x)) for x in _cfg(ws).get("closed_dates", []) or []}


def expected_days(ws, w) -> list:
    cw, cd = closed_weekdays(ws), closed_dates(ws)
    return [x for x in days(w) if x.weekday() not in cw and x not in cd and x not in ws.exclude_days]


def _sources_for(ws, metrics):
    """{source: (date column, [(measure name, measure spec)])} for the measures behind these metrics."""
    out = {}
    for m in metrics:
        for name in ws.metric_measures(m):
            spec = ws.measures[name]
            out.setdefault(spec["source"], (spec["date"], []))[1].append((name, spec))
    return out


def _daily_rows(df, date):
    return df.groupby(date).size()


def is_monthly(df, date) -> bool:
    """Every date is the first of a month: the source was dated by year + month, so there are no days to check."""
    d = to_dates(df[date]).dropna()
    return d.nunique() >= 2 and bool((d.dt.day == 1).all())


def whole_months(w) -> bool:
    """The window starts on the 1st and ends on the last day of a month."""
    return w[0].day == 1 and (w[1] + dt.timedelta(days=1)).day == 1


def monthly_mismatch(ws, metric, cur, base) -> str | None:
    """One plain sentence when the metric's source is dated by month and a window is not whole months, else None."""
    for src, (date, _) in _sources_for(ws, [metric]).items():
        if is_monthly(ws.sources.frame(src), date) and not (whole_months(cur) and whole_months(base)):
            return (f"source '{src}' is monthly data (every date is the 1st of a month) and the window is not whole months, "
                    "so the window holds no records; ask for whole calendar months")
    return None


def expected_months(w) -> list:
    """The first of each calendar month a window touches."""
    return [m.date() for m in pd.date_range(pd.Timestamp(w[0]).replace(day=1), pd.Timestamp(w[1]), freq="MS")]


def _jump(series_by_day: pd.Series, check_days, holidays, weeks):
    """Ratio of each day to the median of the same weekday in the previous `weeks` weeks.
    Returns (computed_rows, not_computed_reasons). A day needs at least one reference day to be computed (the median of
    nothing does not exist); each row says how many reference days it used and does not judge whether that is enough.
    Zero-value days report ratio=0.0."""
    rows, skipped = [], []
    for day in check_days:
        if day in holidays:
            skipped.append({"day": day.isoformat(), "reason": "holiday"})
            continue
        v = float(series_by_day.get(pd.Timestamp(day), 0.0))
        ref = []
        for k in range(1, weeks + 1):
            past = day - dt.timedelta(days=7 * k)
            x = float(series_by_day.get(pd.Timestamp(past), float("nan")))
            if past not in holidays and math.isfinite(x) and x > 0:
                ref.append(x)
        if not ref:
            skipped.append({"day": day.isoformat(), "reason": "no_reference_days", "reference_days_used": 0})
            continue
        med = statistics.median(ref)
        rows.append({"day": day.isoformat(), "value": v, "usual": med, "ratio": v / med, "reference_days_used": len(ref)})
    return rows, skipped


def typical_change_detail(ws, metric, pairs, filters) -> dict:
    """Usual size of this question's change, in the metric's own unit: 1.4826 x MAD of past changes.
    Needs only the mathematical minimum, 1 past change (the median of nothing does not exist); it does not judge whether
    that is enough. Always says how many past periods it used and how many it could not compute. With none: undefined."""
    vals, skipped = [], 0
    for w, b in pairs:
        try:
            v = ws.total(metric, w, filters) - ws.total(metric, b, filters)
        except Exception:  # a past window that cannot be computed is not history; it is counted below, not hidden
            skipped += 1
            continue
        if math.isfinite(v):
            vals.append(v)
        else:
            skipped += 1
    out = {"periods_used": len(vals), "periods_not_computed": skipped}
    if not vals:
        return {**out, "status": "undefined", "value": None,
                "reason": f"not computed: no past change to use ({skipped} past windows could not be computed)" if skipped
                else "not computed: no past change to use (no past windows given)"}
    med = statistics.median(vals)
    return {**out, "status": "computed", "value": 1.4826 * statistics.median(abs(v - med) for v in vals), "reason": None}


def typical_change(ws, metric, pairs, filters) -> float | None:
    """The value of typical_change_detail, None when undefined."""
    return typical_change_detail(ws, metric, pairs, filters)["value"]


def assess(ws, metric, base, cur, filters, holidays=frozenset(), metrics=None, pairs=(), *,
           jump_lookback_weeks: int | None = None, top_rows: int | None = None) -> dict:
    if jump_lookback_weeks is None:
        raise MissingQualityParam("jump_lookback_weeks")
    if top_rows is None:
        raise MissingQualityParam("top_rows")
    metrics = metrics or [metric]
    checks = []
    srcs = _sources_for(ws, metrics)

    def add(name, **detail):
        checks.append({"check": name, **detail})

    # 1. calendar
    missing = {"base": [], "current": []}
    for src, (date, _) in srcs.items():
        df = ws.sources.frame(src)
        seen = set(to_dates(df[date]).dropna().dt.date.unique())
        monthly = is_monthly(df, date)
        for tag, w in (("base", base), ("current", cur)):
            expect = expected_months(w) if monthly else expected_days(ws, w)
            missing[tag] += [x.isoformat() for x in expect if x not in seen and x.isoformat() not in missing[tag]]
    n_missing = len(missing["base"]) + len(missing["current"])
    add("calendar_complete", missing=missing, missing_count=n_missing,
        closed_weekdays=sorted(closed_weekdays(ws)), closed_dates=sorted(x.isoformat() for x in closed_dates(ws)))

    # 2. declared keys
    dups = []
    for src, (date, _) in srcs.items():
        key = ws.sources.specs[src].get("key")
        if not key:
            continue
        cols = [key] if isinstance(key, str) else list(key)
        df = ws.sources.frame(src)
        part = df[((df[date] >= pd.Timestamp(base[0])) & (df[date] <= pd.Timestamp(base[1]))) |
                  ((df[date] >= pd.Timestamp(cur[0])) & (df[date] <= pd.Timestamp(cur[1])))]
        n = len(part)
        d = int(part.duplicated(cols).sum()) if n else 0
        share = d / n if n else 0.0
        if d:
            dups.append({"source": src, "key": cols, "rows": n, "duplicates": d, "share": share,
                         "examples": [str(x) for x in part[part.duplicated(cols, keep=False)][cols[0]].head(3)]})
    no_key = [s for s in srcs if not ws.sources.specs[s].get("key")]
    add("key_unique", duplicates=dups, sources_without_key=no_key)

    # 3. daily volume and value ratios (all comparable days, no threshold filtering)
    weeks = int(jump_lookback_weeks)
    check_days = [x for x in days(base) + days(cur) if x not in ws.exclude_days]
    vol, val, vol_nc, val_nc = [], [], [], []
    for src, (date, measures) in srcs.items():
        df = ws.sources.frame(src)
        if is_monthly(df, date):
            vol_nc.append({"source": src, "reason": "monthly_source"})
            val_nc.append({"source": src, "reason": "monthly_source"})
            continue
        lo_day = pd.Timestamp(min(base[0], cur[0]) - dt.timedelta(days=7 * weeks))
        part = df[(df[date] >= lo_day) & (df[date] <= pd.Timestamp(cur[1]))]
        v_rows, v_skip = _jump(_daily_rows(part, date), check_days, holidays, weeks)
        for h in v_rows:
            vol.append({"source": src, **h})
        for s_item in v_skip:
            vol_nc.append({"source": src, **s_item})
        for name, spec in measures:
            if spec["agg"] != "sum":
                continue
            s = part.groupby(date)[spec["column"]].sum()
            m_rows, m_skip = _jump(s, check_days, holidays, weeks)
            for h in m_rows:
                val.append({"source": src, "measure": name, **h})
            for s_item in m_skip:
                val_nc.append({"source": src, "measure": name, **s_item})
    add("daily_volume_steady", days=vol, not_computed=vol_nc)
    add("daily_value_steady", days=val, not_computed=val_nc)

    # 4. row ratio
    rr = []
    for src, (date, measures) in srcs.items():
        nb, unit = ws.group_size(measures[0][0], base)
        nc, _ = ws.group_size(measures[0][0], cur)
        r = nc / nb if nb else None
        rr.append({"source": src, "base_rows": nb, "current_rows": nc, "ratio": r, "unit": unit,
                   "monthly": is_monthly(ws.sources.frame(src), date), "whole_months": whole_months(base) and whole_months(cur)})
    add("row_ratio", sources=rr)

    # 5. leave one out
    tcd = typical_change_detail(ws, metric, pairs, filters)
    sr_detail = _single_rows(ws, metric, base, cur, filters, tcd["value"], top_rows=top_rows)
    sr_detail["typical_change_status"] = tcd["status"]
    sr_detail["typical_change_periods_used"] = tcd["periods_used"]
    sr_detail["typical_change_periods_not_computed"] = tcd["periods_not_computed"]
    if tcd["reason"]:
        sr_detail["typical_change_note"] = tcd["reason"]
    add("no_single_row_dominates", **sr_detail)

    # 6. dimension value changes
    add("dimension_values_stable", **_values(ws, metric, base, cur, filters))

    notes = data_notes(ws, metrics, base, cur, filters)
    top_note = _top_rows_note(ws, metric, base, cur, filters, next(
        (c for c in checks if c["check"] == "no_single_row_dominates"), {}), top_rows=top_rows)
    if top_note:
        notes.append(top_note)
    skipped_sources = []
    seen_skipped = set()
    for container in (*checks, *notes):
        for entry in container.get("skipped_sources") or []:
            key = (entry.get("source"), tuple(entry.get("missing_columns") or []))
            if key not in seen_skipped:
                seen_skipped.add(key)
                skipped_sources.append(entry)
    return {"checks": checks, "notes": notes, "skipped_sources": skipped_sources,
            date_evidence.FIELD: ws.rows_with_unparsed_date(metrics=metrics, filters=filters)}

def _frame(ws, measure, w, filters):
    spec = ws.measures[measure]
    col_to_dim = {ws.column(measure, k): k for k in (filters or {})}
    resolved = ws._resolve_source_frame(spec["source"], list(col_to_dim), col_to_dim)
    df, _used = resolved
    d = df[(df[spec["date"]] >= pd.Timestamp(w[0])) & (df[spec["date"]] <= pd.Timestamp(w[1]))]
    for k, v in (filters or {}).items():
        col = ws.column(measure, k)
        if col not in d.columns:
            raise FilterColumnMissing(col, spec["source"], dimension=k)
        d = d[d[col].isin(v if isinstance(v, (list, tuple, set)) else [v])]
    if ws.exclude_days:
        d = d[~d[spec["date"]].isin([pd.Timestamp(x) for x in ws.exclude_days])]
    return d


def _single_rows(ws, metric, base, cur, filters, typical_change=None, *, top_rows: int | None = None) -> dict:
    """Rows of the current period whose removal would move the change the most."""
    if top_rows is None:
        raise MissingQualityParam("top_rows")
    m = ws.metrics[metric]
    top = int(top_rows)
    if m.get("kind") == "ratio":
        num, den = ws.metrics[m["numerator"]], ws.metrics[m["denominator"]]
        if "measure" not in num or "measure" not in den:
            return {"rows": [], "note": "not computed: the ratio is not built from two plain measures"}
        mn, md = ws.measures[num["measure"]], ws.measures[den["measure"]]
        if mn["source"] != md["source"] or mn["agg"] != "sum" or md["agg"] not in ("count", "count_distinct", "sum"):
            return {"rows": [], "note": "not computed: numerator and denominator come from different tables"}
        try:
            d = _frame(ws, num["measure"], cur, filters)
        except AuxiliarySourceSkipped as exc:
            entry = _skipped_entry(exc)
            return {"rows": [], "skipped_sources": [entry], "note": entry["note"]}
        if len(d) < 2:
            return {"rows": []}
        n = d[mn["column"]].astype(float)
        dd = d[md["column"]].astype(float) if md["agg"] == "sum" else pd.Series(1.0, index=d.index)
        N, D = n.sum(), dd.sum()
        effect = N / D - (N - n) / (D - dd).where((D - dd) != 0)
        key_src = mn
    else:
        if "measure" not in m or ws.measures[m["measure"]]["agg"] != "sum":
            return {"rows": [], "note": "not computed: only for summed metrics and ratios of sums"}
        key_src = ws.measures[m["measure"]]
        try:
            d = _frame(ws, m["measure"], cur, filters)
        except AuxiliarySourceSkipped as exc:
            entry = _skipped_entry(exc)
            return {"rows": [], "skipped_sources": [entry], "note": entry["note"]}
        if not len(d):
            return {"rows": []}
        effect = d[key_src["column"]].astype(float)
    delta = ws.total(metric, cur, filters) - ws.total(metric, base, filters)
    scale = max(abs(delta), float(typical_change or 0.0))
    typical = float(effect.abs().median()) or 0.0
    key = ws.sources.specs[key_src["source"]].get("key")
    kcol = key if isinstance(key, str) else None
    order = effect.abs().sort_values(ascending=False).index[:top]
    rows = []
    for i in order:
        e = float(effect.loc[i])
        rows.append({"key": str(d.loc[i, kcol]) if kcol else str(i), "date": str(d.loc[i, key_src["date"]])[:10], "effect": e,
                     "share_of_change": e / delta if delta else None, "share_of_scale": e / scale if scale else None,
                     "times_typical": abs(e) / typical if typical else None})
    return {"rows": rows, "change": delta, "scale": scale, "typical_change": typical_change, "typical_row_effect": typical}


def _values(ws, metric, base, cur, filters) -> dict:
    measure = ws.metric_measures(metric)[-1]
    spec = ws.measures[measure]
    found = []
    for dim in sorted(ws.metric_dimensions(metric) - set(filters or {})):
        col = ws.column(measure, dim)
        try:
            b = _frame(ws, measure, base, filters)[col].value_counts()
            c = _frame(ws, measure, cur, filters)[col].value_counts()
        except AuxiliarySourceSkipped as exc:
            entry = _skipped_entry(exc)
            return {"dimensions": [], "skipped_sources": [entry], "note": entry["note"]}
        nb, nc = b.sum() or 1, c.sum() or 1
        gone = {str(k): float(v / nb) for k, v in b.items() if k not in c.index}
        new = {str(k): float(v / nc) for k, v in c.items() if k not in b.index}
        if gone or new:
            found.append({"dimension": dim, "gone": list(gone), "new": list(new),
                          "gone_shares": gone, "new_shares": new})
    return {"dimensions": found, "column_source": spec["source"]}

# ---------- data notes: what the summed columns look like (never a block) ----------

def _top_rows_amounts(ws, metric, w, filters, top: int) -> list[float]:
    """Largest absolute row effects in window `w` for an additive sum metric (empty when not applicable)."""
    m = ws.metrics[metric]
    if m.get("kind") == "ratio" or "measure" not in m or ws.measures[m["measure"]]["agg"] != "sum":
        return []
    key_src = ws.measures[m["measure"]]
    try:
        d = _frame(ws, m["measure"], w, filters)
    except AuxiliarySourceSkipped:
        return None
    if not len(d):
        return []
    effect = d[key_src["column"]].astype(float)
    return [float(x) for x in effect.abs().sort_values(ascending=False).head(top).tolist()]


def _top_rows_note(ws, metric, base, cur, filters, single_check: dict, *, top_rows: int | None = None) -> dict | None:
    """Top N current rows summary alongside the matching base-window total (never a block)."""
    if top_rows is None:
        raise MissingQualityParam("top_rows")
    rows = list(single_check.get("rows") or [])
    if not rows:
        return None
    top = int(top_rows)
    delta = single_check.get("change")
    if delta is None:
        delta = ws.total(metric, cur, filters) - ws.total(metric, base, filters)
    cur_sum = float(sum(abs(r.get("effect") or 0.0) for r in rows[:top]))
    share = (cur_sum / abs(delta)) if delta else None
    if share is None or abs(delta) < 1e-12:
        return None
    base_amounts = _top_rows_amounts(ws, metric, base, filters, top)
    base_sum = None if base_amounts is None else (float(sum(base_amounts)) if base_amounts else 0.0)
    return {
        "note": "top_rows_summary",
        "n": top,
        "current_sum": cur_sum,
        "base_sum": base_sum,
        "change": float(delta),
        "share_of_change": share,
        "diff": (cur_sum - base_sum) if base_sum is not None else None,
        # sum of big invoices / change is not the same as their contribution to the change
        "caveat": "share_is_amount_over_change_not_contribution",
    }


def _summed(ws, metrics):
    """{(source, column): [measure names]} for the summed measures behind these metrics."""
    out: dict = {}
    for m in metrics:
        for name in ws.metric_measures(m):
            spec = ws.measures[name]
            if spec["agg"] == "sum":
                out.setdefault((spec["source"], spec["column"]), []).append(name)
    return out


def blank_share(ws, measure, dims, w, filters=None) -> tuple | dict:
    """(rows with a blank in any of these dimensions, rows), or a skipped_sources dict (never (0, 0) pretending skipped is 0)."""
    try:
        d = _frame(ws, measure, w, filters)
    except AuxiliarySourceSkipped as exc:
        return {"blank": None, "rows": None, "skipped_sources": [_skipped_entry(exc)]}
    cols = [ws.column(measure, x) for x in dims]
    return int(d[cols].isna().any(axis=1).sum()), len(d)


def data_notes(ws, metrics, base, cur, filters) -> list:
    """Raw column statistics for the summed columns behind the metrics (no qualitative labels)."""
    notes = []
    for (src, col), names in _summed(ws, metrics).items():
        name = names[0]
        try:
            d_cur, d_base = _frame(ws, name, cur, filters), _frame(ws, name, base, filters)
        except AuxiliarySourceSkipped as exc:
            entry = _skipped_entry(exc)
            notes.append({**entry, "note": "auxiliary_source_skipped", "detail": entry["note"], "column": col, "skipped_sources": [entry]})
            continue
        n, nb = len(d_cur), len(d_base)
        if not n:
            continue
        v = d_cur[col]
        blank, blank_b = int(v.isna().sum()), int(d_base[col].isna().sum())
        zero = int((v == 0).sum())
        both = pd.concat([d_cur, d_base])
        x = pd.to_numeric(both[col], errors="coerce").dropna()
        notes.append({
            "source": src,
            "column": col,
            "rows": n,
            "blank": blank,
            "blank_share": blank / n,
            "zero": zero,
            "zero_share": zero / n,
            "base_rows": nb,
            "base_blank": blank_b,
            "base_blank_share": blank_b / nb if nb else None,
            "n_numeric": int(len(x)),
            "min": float(x.min()) if len(x) else None,
            "max": float(x.max()) if len(x) else None,
        })
    return notes

# ---------- what the run did and did not look at (for the report's "what this report did not check") ----------

def _root_source(ws, name):
    """The table a source is read from: a join stands on its base table."""
    seen = set()
    while ws.sources.specs.get(name, {}).get("type") == "join" and name not in seen:
        seen.add(name)
        name = ws.sources.specs[name]["base"]
    return name


def _removed_rows(ws, source, windows):
    """Rows the source's `exclude_rows` rule removes, counted in each window on the table as read without the rule.
    None when the source has no such rule."""
    from .sources import LOADERS
    spec = ws.sources.specs.get(source) or {}
    rule = spec.get("exclude_rows")
    if not rule or spec.get("type") not in ("csv", "excel"):
        return None
    raw = LOADERS[spec["type"]]({**spec, "exclude_rows": None, "drop_duplicates": False}, ws.root)
    hit = pd.Series(False, index=raw.index)
    for col, values in rule.items():
        if col in raw.columns:
            hit |= raw[col].astype(str).isin([str(v) for v in values])
    if spec.get("rename"):
        raw = raw.rename(columns=spec["rename"])
    out = {"source": source, "rule": {c: [str(v) for v in vs] for c, vs in rule.items()}, "windows": {}}
    for tag, w in windows.items():
        date = next((d for d in spec.get("date_columns", []) if d in raw.columns), None)
        if date is None:
            continue
        day = to_dates(raw[date]).dt.normalize()
        inside = (day >= pd.Timestamp(w[0])) & (day <= pd.Timestamp(w[1]))
        out["windows"][tag] = {"removed": int((hit & inside).sum()), "rows": int(inside.sum())}
    return out


def scope_facts(ws, s) -> dict:
    """What this run used and what it did not look at, from facts the run holds. Nothing here is inferred from a name:
    tables and columns come from the model, counts from the data, checks from the record."""
    m = s["metric"]
    names = list(ws.metric_measures(m))
    for h in s.get("horizontal", []):
        for f in h.get("factors", []):
            if f["factor"] in ws.metrics:
                names += [x for x in ws.metric_measures(f["factor"]) if x not in names]
    measures = []
    for n in dict.fromkeys(names):
        spec = ws.measures[n]
        measures.append({"name": n, "agg": spec["agg"], "column": spec.get("column"), "source": spec["source"], "date": spec["date"]})
    cut = list(dict.fromkeys(c["dimension"] for c in s.get("cuts", []) if isinstance(c["dimension"], str)))
    allowed = sorted(ws.metric_dimensions(m))
    windows = {"current": s["current"], "base": s["base"]}
    roots = list(dict.fromkeys(_root_source(ws, x["source"]) for x in measures))
    removed = [r for r in (_removed_rows(ws, src, windows) for src in roots) if r]
    first = ws.metric_measures(m)[0]
    blank = []
    for d in cut:
        row = {"dimension": d, "column": ws.column(first, d)}
        for tag, w in windows.items():
            bs = blank_share(ws, first, [d], w, s.get("filters"))
            if isinstance(bs, dict):
                continue
            b, n = bs
            row[tag] = {"blank": b, "rows": n}
        blank.append(row)
    copies = ws.copies_readings(m, s["current"]) if ws.copies_policy(m) == "depends" else None
    external = [c["id"] for x in s.get("slots", []) for c in x.get("citations", []) if c.get("external")]
    qc = s.get("quality", {}).get("checks", [])
    return {"measures": measures, "cut": cut, "not_cut": [d for d in allowed if d not in cut],
            "removed": removed, "has_removal_rule": bool(removed), "copies_answer": (copies or {}).get("answer"),
            "copies_matter": copies is not None, "blank": blank, "external": list(dict.fromkeys(external)),
            "market_compared": (s.get("qualify") or {}).get("market_growth") is not None,
            "checks": (
                {"ran": len([c for c in s["checks"] if c.get("tier") != "evidence"])}
                if "checks" in s else {"ran": None, "note": "not computed: 'checks' missing in record"}
            ),
            "quality": {"ran": len(qc)},
            "notes": len(s.get("quality", {}).get("notes", [])),
            date_evidence.FIELD: ws.rows_with_unparsed_date(measures=[x["name"] for x in measures],
                                                                       filters=s.get("filters"))}
