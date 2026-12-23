"""Residual of a run: five disjoint sets A–E (C4.3).

Claim order, on rows inside the base and current windows:
  A  union of in-network cells the route claimed
  B  remaining rows blank on any in-network dimension
  C  remaining rows whose layer-0 value appears in only one period
  D  remaining rows in the union of outside-network cells
  E  whatever is left

Sets are labelled with a transient `__residual_set` column so the values go through
Workspace.total (the same path as every other number). The column and the workspace
caches are cleared on the way out, including when a later step raises.

Additive measures: each set's value is its own change, and the five add up to the
total change. A ratio on one source is split with the rate decomposition. A measure
that does not add, or a ratio across two sources, is unsupported — not reported as
a partition.
"""

from __future__ import annotations

import math

import pandas as pd

from .ops.common import REL_TOL, closure_gap, share
from .ops import divisive

RESIDUAL_LABEL = "__residual_set"
_SETS = "ABCDE"


def closure_flags(delta_t: float, parts: list[float], base_level: float, cur_level: float,
                  *, tol: float | None = None) -> dict:
    gap = closure_gap(delta_t, parts)
    scale = max(1.0, abs(float(base_level)), abs(float(cur_level)))
    eff_tol = REL_TOL if tol is None else float(tol)
    return {
        "closure_gap": gap,
        "rel_gap": abs(gap) / scale,
        "scale": scale,
        "tol": eff_tol,  # the tolerance actually used (REL_TOL when the caller gave none)
        "closed": abs(gap) <= eff_tol * scale,
    }


def _kind(ws, metric: str) -> tuple[str, str | None]:
    m = ws.metrics[metric]
    if m.get("kind") == "ratio":
        num, den = ws.metrics.get(m.get("numerator")) or {}, ws.metrics.get(m.get("denominator")) or {}
        if "measure" not in num or "measure" not in den:
            return "unsupported", "ratio parts are not measures"
        nspec, dspec = ws.measures[num["measure"]], ws.measures[den["measure"]]
        if nspec.get("source") != dspec.get("source") or nspec.get("date") != dspec.get("date"):
            return "ratio_cross_source", "ratio spans two sources or two dates"
        if ws.measure_additivity(num["measure"]) != "additive" or ws.measure_additivity(den["measure"]) != "additive":
            return "not_additive", "a ratio part does not add across rows"
        return "ratio", None
    meas = m.get("measure")
    if not meas or ws.measure_additivity(meas) != "additive":
        return "not_additive", "a non-additive measure cannot be split into disjoint row sets that add up"
    return "additive", None


def _primary(ws, metric: str) -> tuple[str, dict]:
    m = ws.metrics[metric]
    if m.get("kind") == "ratio":
        m = ws.metrics[m["numerator"]]
    return m["measure"], ws.measures[m["measure"]]


def _nullish(series: pd.Series) -> pd.Series:
    text = series.astype(str)
    return series.isna() | (text.str.strip() == "") | (text == "nan") | (text == "None") | (text == "<NA>")


def _col(ws, measure: str, dim: str) -> str:
    try:
        return ws.column(measure, dim)
    except KeyError:
        return dim


def _mask_filters(ws, df: pd.DataFrame, measure: str, filters: dict) -> pd.Series:
    mask = pd.Series(True, index=df.index)
    for key, val in (filters or {}).items():
        if key == RESIDUAL_LABEL:
            continue
        col = _col(ws, measure, key)
        if col not in df.columns:
            return pd.Series(False, index=df.index)
        vals = list(val) if isinstance(val, (list, tuple, set)) else [val]
        mask &= df[col].isin(vals)
    for key, val in (getattr(ws, "run_exclude", None) or {}).items():
        col = _col(ws, measure, key)
        if col not in df.columns:
            return pd.Series(False, index=df.index)
        vals = list(val) if isinstance(val, (list, tuple, set)) else [val]
        mask &= ~df[col].isin(vals)
    return mask


def _period_masks(df: pd.DataFrame, date_col: str, base, cur) -> tuple[pd.Series, pd.Series]:
    ts = pd.to_datetime(df[date_col], errors="coerce")
    if getattr(ts.dt, "tz", None) is not None:
        ts = ts.dt.tz_convert(None)
    ts = ts.dt.normalize()
    in_base = (ts >= pd.Timestamp(base[0])) & (ts <= pd.Timestamp(base[1]))
    in_cur = (ts >= pd.Timestamp(cur[0])) & (ts <= pd.Timestamp(cur[1]))
    return in_base.fillna(False), in_cur.fillna(False)


def _cell_mask(df: pd.DataFrame, cell: dict, measure: str, ws) -> pd.Series:
    mask = pd.Series(True, index=df.index)
    if not cell:
        return pd.Series(False, index=df.index)
    for key, val in cell.items():
        col = _col(ws, measure, key)
        if col not in df.columns:
            return pd.Series(False, index=df.index)
        mask &= df[col].astype(str) == str(val)
    return mask


def _union(df, cells, measure, ws) -> pd.Series:
    mask = pd.Series(False, index=df.index)
    for cell in cells or []:
        if isinstance(cell, dict) and cell:
            mask |= _cell_mask(df, cell, measure, ws)
    return mask


def label_rows(ws, metric: str, base, cur, filters: dict, *, in_network_cells, outside_cells,
               in_network_dims, layer0_dimension) -> tuple[pd.Series, pd.Series, str]:
    """Return (set labels, outside-union labels, source name). Labels are '' off the claim universe."""
    measure, spec = _primary(ws, metric)
    source = spec["source"]
    df = ws.sources.frame(source)
    labels = pd.Series("", index=df.index, dtype=object)
    standalone = pd.Series("", index=df.index, dtype=object)
    in_base, in_cur = _period_masks(df, spec["date"], base, cur)
    if ws.exclude_days:
        ts = pd.to_datetime(df[spec["date"]], errors="coerce")
        if getattr(ts.dt, "tz", None) is not None:
            ts = ts.dt.tz_convert(None)
        banned = ts.dt.date.isin(set(ws.exclude_days))
        in_base = in_base & ~banned.fillna(False)
        in_cur = in_cur & ~banned.fillna(False)
    scope = _mask_filters(ws, df, measure, filters) & (in_base | in_cur)
    if not bool(scope.any()):
        return labels, standalone, source

    a_mask = _union(df, in_network_cells, measure, ws)
    labels.loc[scope & a_mask] = "A"

    rem = scope & (labels == "")
    if in_network_dims:
        nullish = pd.Series(False, index=df.index)
        for dim in sorted(in_network_dims):
            col = _col(ws, measure, dim)
            if col in df.columns:
                nullish |= _nullish(df[col])
        labels.loc[rem & nullish] = "B"

    rem = scope & (labels == "")
    if layer0_dimension:
        col = _col(ws, measure, layer0_dimension)
        if col in df.columns:
            base_vals = set(df.loc[scope & in_base, col].dropna().astype(str))
            cur_vals = set(df.loc[scope & in_cur, col].dropna().astype(str))
            only = (base_vals - cur_vals) | (cur_vals - base_vals)
            one_period = df[col].astype(str).isin(only)
            labels.loc[rem & one_period] = "C"

    rem = scope & (labels == "")
    d_mask = _union(df, outside_cells, measure, ws)
    labels.loc[rem & d_mask] = "D"
    labels.loc[scope & (labels == "")] = "E"

    # d_standalone ignores claim order: every in-window row in an outside cell, including rows already in A.
    standalone.loc[scope & d_mask] = "S"
    return labels, standalone, source


def _unsupported(kind: str, reason: str, delta_t, layer0) -> dict:
    return {
        "kind": kind,
        "reason": reason,
        "reach": "unsupported",
        "delta_t": delta_t,
        "sets": {name: {"value": None, "share": None} for name in _SETS},
        "d_standalone": None,
        "closure_gap": None,
        "rel_gap": None,
        "tol": None,  # nothing was computed, so no tolerance was used
        "closed": None,  # not computed: neither closed nor open
        "layer0_dimension": layer0,
    }


def _pack(kind: str, delta_t: float, values: dict, d_standalone: float, flags: dict, layer0) -> dict:
    sets = {}
    for name in _SETS:
        val = float(values.get(name) or 0.0)
        sets[name] = {"value": val, "share": share(val, delta_t)}
    return {
        "kind": kind,
        "reason": None,
        "delta_t": float(delta_t),
        "sets": sets,
        "d_standalone": None if d_standalone is None else float(d_standalone),
        "closure_gap": flags["closure_gap"],
        "rel_gap": flags["rel_gap"],
        "tol": flags["tol"],
        "closed": flags["closed"],
        "layer0_dimension": layer0,
    }


def _delta(ws, metric, cur, base, filters, label: str | None) -> float:
    f = dict(filters or {})
    if label is not None:
        f[RESIDUAL_LABEL] = label
    return ws.total(metric, cur, f) - ws.total(metric, base, f)


def compute(ws, metric: str, base, cur, filters: dict | None = None, *, in_network_cells=None,
            outside_cells=None, in_network_dims=None, layer0_dimension=None, tol: float | None = None) -> dict:
    out = _compute(ws, metric, base, cur, filters, in_network_cells=in_network_cells, outside_cells=outside_cells,
                   in_network_dims=in_network_dims, layer0_dimension=layer0_dimension, tol=tol)
    # evidence only: rows no window of this metric could include because their date cannot be read
    out["rows_with_unparsed_date"] = ws.rows_with_unparsed_date(metrics=[metric], filters=filters)
    return out


def _compute(ws, metric: str, base, cur, filters: dict | None = None, *, in_network_cells=None,
             outside_cells=None, in_network_dims=None, layer0_dimension=None, tol: float | None = None) -> dict:
    filters = dict(filters or {})
    kind, why = _kind(ws, metric)
    delta_t = None
    try:
        delta_t = ws.total(metric, cur, filters) - ws.total(metric, base, filters)
        if isinstance(delta_t, float) and math.isnan(delta_t):
            delta_t = None
    except (KeyError, ValueError, ZeroDivisionError):
        delta_t = None
    if kind not in ("additive", "ratio"):
        return _unsupported(kind if kind != "ratio_cross_source" else "ratio", why or "unsupported", delta_t, layer0_dimension)

    labels, standalone, source = label_rows(
        ws, metric, base, cur, filters,
        in_network_cells=in_network_cells or [],
        outside_cells=outside_cells or [],
        in_network_dims=in_network_dims or [],
        layer0_dimension=layer0_dimension,
    )
    if kind == "additive":
        with ws.labeled_column(source, RESIDUAL_LABEL, labels):
            values = {name: _delta(ws, metric, cur, base, filters, name) for name in _SETS}
        with ws.labeled_column(source, RESIDUAL_LABEL, standalone):
            d_standalone = _delta(ws, metric, cur, base, filters, "S")
        base_level = ws.total(metric, base, filters)
        cur_level = ws.total(metric, cur, filters)
        flags = closure_flags(delta_t if delta_t is not None else 0.0, [values[n] for n in _SETS], base_level, cur_level, tol=tol)
        return _pack("additive", delta_t if delta_t is not None else 0.0, values, d_standalone, flags, layer0_dimension)

    # Ratio on one source: Kitagawa across the five labels. Contributions add up to the rate change.
    num = ws.metrics[metric]["numerator"]
    den = ws.metrics[metric]["denominator"]
    try:
        with ws.labeled_column(source, RESIDUAL_LABEL, labels):
            segs = {}
            for name in _SETS:
                f = {**filters, RESIDUAL_LABEL: name}
                segs[name] = (
                    ws.total(num, base, f), ws.total(den, base, f),
                    ws.total(num, cur, f), ws.total(den, cur, f),
                )
        dec = divisive.decompose(segs, label="residual")
    except ValueError as exc:
        return _unsupported("ratio", str(exc), delta_t, layer0_dimension)
    by_key = {row["key"]: row["total"] for row in dec["segments"]}
    values = {name: float(by_key.get(name, 0.0)) for name in _SETS}
    # Standalone outside cell versus everything else still inside the windows. Claim order is ignored.
    in_scope = labels != ""
    two = pd.Series("", index=standalone.index, dtype=object)
    two.loc[in_scope & (standalone == "S")] = "S"
    two.loc[in_scope & (standalone != "S")] = "R"
    try:
        with ws.labeled_column(source, RESIDUAL_LABEL, two):
            def quad(label):
                f = {**filters, RESIDUAL_LABEL: label}
                return (ws.total(num, base, f), ws.total(den, base, f), ws.total(num, cur, f), ws.total(den, cur, f))
            dec_s = divisive.decompose({"S": quad("S"), "R": quad("R")}, label="d_standalone")
        d_standalone = float(next(row["total"] for row in dec_s["segments"] if row["key"] == "S"))
    except (ValueError, StopIteration) as exc:
        return _unsupported("ratio", str(exc), delta_t, layer0_dimension)
    base_level = ws.total(metric, base, filters)
    cur_level = ws.total(metric, cur, filters)
    flags = closure_flags(delta_t if delta_t is not None else 0.0, [values[n] for n in _SETS], base_level, cur_level, tol=tol)
    return _pack("ratio", delta_t if delta_t is not None else 0.0, values, d_standalone, flags, layer0_dimension)

