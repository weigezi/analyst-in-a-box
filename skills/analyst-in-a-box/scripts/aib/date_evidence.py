"""Evidence for window metrics: how many rows a date window could not include because their date is not a date.

A row whose date cannot be read stays in its table with an empty date (see sources.to_dates, sources.unparsed_dates), so a
metric over a date window leaves it out. This module counts those rows for the tables and date columns a command used and
puts the numbers next to the metric. It is evidence only: it never blocks, warns, changes a metric value or an exit code.

Field `rows_with_unparsed_date`:
  {"total": int,                       sum of `rows` over by_source (table x date column: a row whose two date columns are
                                       both bad is counted once per column)
   "by_source": [{"source": str,       table name (project.yaml sources, or external)
                  "date_column": str,  the date column the window was cut on
                  "rows": int,         rows of the table whose date column is empty after loading (cannot be read as a date, or
                                       was blank); the whole table, not narrowed by filters or by the window
                  "of_rows": int,      rows of the table
                  "origin": "source" | "external",
                  "rows_in_slice": int | None}   only when the command applied a filter: the same count inside that slice;
                                       None when the slice cannot be cut on that table (not computed, not 0)
                 ...or, when the count cannot be taken: "rows": None, "status": "date_column_missing" |
                  "date_column_not_read_as_dates", "note": a plain sentence (列缺失 ...); such an entry adds nothing to total],
   "scope": "whole_table",
   "includes_blank_dates": True,
   "fact": a plain sentence saying all of the above}
Each (table, date column) is listed once however many metrics read it. A count of 0 is listed as 0. When a command computed
no metric over a window the list is empty and the total is 0.
"""

from __future__ import annotations

import pandas as pd

FIELD = "rows_with_unparsed_date"
SCOPE = "whole_table"
FACT = ("rows 是整表口径：该表日期为空（读不出的日期，或本来就是空白）的行数，不是筛选切片内的行数；"
        "有切片时 rows_in_slice 才是切片内的行数；total 按「表×日期列」相加，同一行两个日期列都坏，每列各计一次。"
        " / rows counts the whole table, not the filtered slice: rows whose date is empty (unreadable, or already blank); "
        "rows_in_slice, when present, is the same count inside the slice; total adds up table x date column, so a row "
        "bad in two date columns is counted once per date column.")


def _problem(source, column, origin, df, status, note) -> dict:
    return {"source": source, "date_column": column, "rows": None, "of_rows": None if df is None else int(len(df)),
            "origin": origin, "status": status, "note": note}


def _entry(sources, source: str, column, origin: str) -> dict:
    df = sources.frame(source)
    if column not in df.columns:
        return _problem(source, column, origin, df, "date_column_missing",
                        f"列缺失：表「{source}」没有日期列「{column}」，没有计数 / date column '{column}' is missing in '{source}'; not counted")
    s = df[column]
    if not pd.api.types.is_datetime64_any_dtype(s):
        return _problem(source, column, origin, df, "date_column_not_read_as_dates",
                        f"「{source}」的列「{column}」没有按日期读入（未登记为日期列），没有计数 / column '{column}' of '{source}' "
                        "was not read as dates (not a registered date column); not counted")
    return {"source": source, "date_column": column, "rows": int(s.isna().sum()), "of_rows": int(len(df)), "origin": origin}


def _rows_in_slice(ws, measure: str, entry: dict, filters: dict):
    """Bad-date rows of this table that pass the filters the measure applies, or None when the slice cannot be cut here."""
    from .workspace import AuxiliarySourceSkipped, FilterColumnMissing
    try:
        spec = ws.measures[measure]
        cols = {ws.column(measure, k): k for k in filters}
        frame, _used = ws._resolve_source_frame(entry["source"], list(cols), cols)
        d = frame[frame[entry["date_column"]].isna()]
        if spec.get("where_filled"):
            d = d[d[spec["where_filled"]].notna()]
        d = ws._apply_slice_filters(d, {c: filters[k] for c, k in cols.items()}, ws._exclude_fcols(measure),
                                    source=entry["source"], col_to_dim=cols)
        return int(len(d))
    except (KeyError, FilterColumnMissing, AuxiliarySourceSkipped):
        return None


def count(ws, *, metrics=(), measures=(), sources=(), external=(), filters=None) -> dict:
    """The field for the tables behind these metrics / measures, plus whole sources (their first date column, as
    Workspace.rows reads it) and external sources (their `date` column, as explain.external_checks reads it).
    `filters` is the slice the command applied (dimension -> value): each source entry then also gets rows_in_slice."""
    wanted: list[tuple[str, str, str, str | None]] = []
    names = list(measures)
    for m in metrics:
        if m in ws.metrics:
            names += ws.metric_measures(m)
    for n in names:
        spec = ws.measures.get(n)
        if spec:
            wanted.append((spec["source"], spec["date"], "source", n))
    for s in sources:
        col = ((ws.sources.specs.get(s) or {}).get("date_columns") or [None])[0]
        if col:
            wanted.append((s, col, "source", None))
    for s in external:
        spec = ws.external.specs.get(s) or {}
        wanted.append((s, spec.get("date", "date"), "external", None))
    by_source, seen = [], set()
    for source, column, origin, measure in wanted:
        if (source, column, origin) in seen:
            continue
        seen.add((source, column, origin))
        e = _entry(ws.sources if origin == "source" else ws.external, source, column, origin)
        if filters and origin == "source" and measure and e["rows"] is not None:
            e["rows_in_slice"] = _rows_in_slice(ws, measure, e, dict(filters))
        by_source.append(e)
    return {"total": sum(e["rows"] for e in by_source if e["rows"] is not None), "by_source": by_source,
            "scope": SCOPE, "includes_blank_dates": True, "fact": FACT}
