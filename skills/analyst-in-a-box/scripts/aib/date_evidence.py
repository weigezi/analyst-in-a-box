"""Evidence for window metrics: how many rows a date window could not include because their date is not a date.

A row whose date cannot be read stays in its table with an empty date (see sources.to_dates, sources.unparsed_dates), so a
metric over a date window leaves it out. This module counts those rows for the tables and date columns a command used and
puts the numbers next to the metric. It is evidence only: it never blocks, warns, changes a metric value or an exit code.

Field `rows_with_unparsed_date`:
  {"total": int,                       sum of `rows` over by_source
   "by_source": [{"source": str,       table name (project.yaml sources, or external)
                  "date_column": str,  the date column the window was cut on
                  "rows": int,         rows of the table whose date column is empty after loading (cannot be read as a date,
                                       or was empty); not narrowed by filters or by the window
                  "of_rows": int,      rows of the table
                  "origin": "source" | "external"}]}
Each (table, date column) is listed once however many metrics read it. A count of 0 is listed as 0. When a command computed
no metric over a window the list is empty and the total is 0.
"""

from __future__ import annotations

import pandas as pd

from .sources import to_dates

FIELD = "rows_with_unparsed_date"


def _unreadable(s: pd.Series) -> int:
    """Rows whose value is not a date. A column already read as dates holds NaT where it was not readable."""
    if pd.api.types.is_datetime64_any_dtype(s):
        return int(s.isna().sum())
    try:
        return int(to_dates(s).isna().sum())
    except (ValueError, TypeError):
        return 0


def _entry(sources, source: str, column, origin: str):
    df = sources.frame(source)
    if column not in df.columns:
        return None
    return {"source": source, "date_column": column, "rows": _unreadable(df[column]), "of_rows": int(len(df)),
            "origin": origin}


def count(ws, *, metrics=(), measures=(), sources=(), external=()) -> dict:
    """The field for the tables behind these metrics / measures, plus whole sources (their first date column, as
    Workspace.rows reads it) and external sources (their `date` column, as explain.external_checks reads it)."""
    wanted: list[tuple[str, str, str]] = []
    names = list(measures)
    for m in metrics:
        if m in ws.metrics:
            names += ws.metric_measures(m)
    for n in names:
        spec = ws.measures.get(n)
        if spec:
            wanted.append((spec["source"], spec["date"], "source"))
    for s in sources:
        col = ((ws.sources.specs.get(s) or {}).get("date_columns") or [None])[0]
        if col:
            wanted.append((s, col, "source"))
    for s in external:
        spec = ws.external.specs.get(s) or {}
        wanted.append((s, spec.get("date", "date"), "external"))
    by_source, seen = [], set()
    for source, column, origin in dict.fromkeys(wanted):
        if (source, column, origin) in seen:
            continue
        seen.add((source, column, origin))
        e = _entry(ws.sources if origin == "source" else ws.external, source, column, origin)
        if e is not None:
            by_source.append(e)
    return {"total": sum(e["rows"] for e in by_source), "by_source": by_source}
