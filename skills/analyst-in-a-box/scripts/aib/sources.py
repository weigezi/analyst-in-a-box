"""Data access. Every source type turns into the same thing: a table of rows.

Adding a new kind of source (an online spreadsheet, a warehouse) means adding one loader here;
nothing else in the skill changes.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pandas as pd

LOADERS = {}


def loader(kind):
    def wrap(fn):
        LOADERS[kind] = fn
        return fn
    return wrap


# Words that mean "no value" to pandas by default but are real values in a business table ("None" as an offer type,
# "NULL" as an agent code). Only an empty cell is missing.
# low_memory=False: pandas otherwise guesses each column's type block by block, so a column that turns to text late in
# the file ends up holding numbers and words together, and counts such as exact copies change with the block size.
READ_AS_TEXT = {"keep_default_na": False, "na_values": [""]}
READ_CSV_ONCE = {"low_memory": False}
CURRENCY = re.compile(r"^\s*[-+]?\s*[$€£¥]?\s*[-+]?\d{1,3}(,\d{3})*(\.\d+)?\s*$|^\s*[-+]?\s*[$€£¥]?\s*[-+]?\d+(\.\d+)?\s*$")
MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                      "september", "october", "november", "december"], 1)}
MONTHS.update({m[:3]: i for m, i in list(MONTHS.items())})


DERIVE_OPS = {"add": lambda a, b: a + b, "sub": lambda a, b: a - b, "mul": lambda a, b: a * b}


def apply_derived_columns(df: pd.DataFrame, specs: list) -> pd.DataFrame:
    """New numeric columns from two existing ones, in order (a later one may use an earlier one):
    [{name, op: add|sub|mul, columns: [a, b]}]. A fixed set of operations, never an expression that is evaluated.
    A blank in either column gives a blank."""
    for sp in specs or []:
        name, op, cols = sp.get("name"), sp.get("op"), list(sp.get("columns") or [])
        if op not in DERIVE_OPS:
            raise ValueError(f"derived column '{name}': op must be one of {', '.join(DERIVE_OPS)}, not {op!r}")
        if len(cols) != 2:
            raise ValueError(f"derived column '{name}': needs exactly two columns, got {len(cols)}")
        if not name or name in df.columns:
            raise ValueError(f"derived column '{name}': the table already has a column of that name")
        for c in cols:
            if c not in df.columns:
                raise ValueError(f"derived column '{name}': no column '{c}' in the table")
            if not pd.api.types.is_numeric_dtype(df[c]) or pd.api.types.is_bool_dtype(df[c]):
                raise ValueError(f"derived column '{name}': column '{c}' is not a number")
        df[name] = DERIVE_OPS[op](df[cols[0]], df[cols[1]])
    return df


def clean(df: pd.DataFrame, derive: list | None = None, exclude_rows: dict | None = None,
          drop_duplicates: bool = False, derive_columns: list | None = None) -> pd.DataFrame:
    """The one place a table is tidied, for intake and for every later run: header cells lose their outer spaces,
    a text column of amounts such as "$1,025.00 " becomes numbers, and the dates the workspace derived from
    several columns (see `derive_dates`) are added. Columns that are not clearly amounts are left alone."""
    stripped = {c: c.strip() for c in df.columns if isinstance(c, str) and c != c.strip()}
    taken = set(df.columns)
    # a header that would collide with another once its spaces are gone keeps its spaces
    df = df.rename(columns={c: n for c, n in stripped.items() if n not in taken and list(stripped.values()).count(n) == 1})
    for c in df.columns:
        s = df[c]
        if not (s.dtype == object or pd.api.types.is_string_dtype(s)):   # pandas 3 reads text as its own "str" type
            continue
        vals = s.dropna().astype(str)
        if len(vals) and vals.str.contains(r"[$€£¥,]", regex=True).any() and vals.map(lambda v: bool(CURRENCY.match(v))).all():
            df[c] = pd.to_numeric(s.astype(str).str.replace(r"[$€£¥,\s]", "", regex=True).replace({"nan": None, "": None}),
                                  errors="coerce")
    for d in derive or []:
        df[d["name"]] = derive_dates(df, d)
    df = apply_derived_columns(df, derive_columns)
    # Cancelled, refunded or otherwise reversed rows, as named by the user at intake ({column: [values]}). They are
    # dropped here, once, so every number, every quality check and every group size sees the same table.
    for col, values in (exclude_rows or {}).items():
        if col in df.columns:
            df = df[~df[col].astype(str).isin([str(v) for v in values])]
    for c in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[c]) and getattr(df[c].dt, "tz", None) is not None:
            df[c] = df[c].dt.tz_convert(None)
    return df.drop_duplicates() if drop_duplicates else df


def derive_dates(df: pd.DataFrame, spec: dict) -> pd.Series:
    """A real date built from the columns of a composite date: year + month (the first of the month), year + month
    name + day, or a yyyymmdd whole number."""
    k, cols = spec["kind"], spec["columns"]
    if k == "year_month":
        y, m = pd.to_numeric(df[cols[0]], errors="coerce"), pd.to_numeric(df[cols[1]], errors="coerce")
        return pd.to_datetime(dict(year=y, month=m, day=1), errors="coerce")
    if k == "year_monthname_day":
        m = df[cols[1]].astype(str).str.strip().str.lower().map(MONTHS)
        return pd.to_datetime(dict(year=pd.to_numeric(df[cols[0]], errors="coerce"), month=m,
                                   day=pd.to_numeric(df[cols[2]], errors="coerce")), errors="coerce")
    if k == "year_month_day":
        return pd.to_datetime(dict(year=pd.to_numeric(df[cols[0]], errors="coerce"), month=pd.to_numeric(df[cols[1]], errors="coerce"),
                                   day=pd.to_numeric(df[cols[2]], errors="coerce")), errors="coerce")
    if k == "yyyymmdd":
        return pd.to_datetime(df[cols[0]].astype("Int64").astype(str), format="%Y%m%d", errors="coerce")
    raise ValueError(f"unknown composite date kind: {k}")


@loader("csv")
def _csv(spec, root):
    opts = {**READ_AS_TEXT, **READ_CSV_ONCE, **spec.get("options", {})}
    return clean(pd.read_csv(root / spec["path"], **opts), spec.get("derive_dates"), spec.get("exclude_rows"),
                 spec.get("drop_duplicates", False), spec.get("derive_columns"))


@loader("excel")
def _excel(spec, root):
    opts = {**READ_AS_TEXT, **spec.get("options", {})}
    return clean(pd.read_excel(root / spec["path"], sheet_name=spec.get("sheet", 0), **opts), spec.get("derive_dates"),
                 spec.get("exclude_rows"), spec.get("drop_duplicates", False), spec.get("derive_columns"))


@loader("sqlite")
def _sqlite(spec, root):
    con = sqlite3.connect(root / spec["path"])
    try:
        sql = spec.get("query") or f'SELECT * FROM "{spec["table"]}"'
        return pd.read_sql_query(sql, con)
    finally:
        con.close()


@loader("duckdb")
def _duckdb(spec, root):
    import duckdb  # optional dependency, only needed for this source type
    con = duckdb.connect(str(root / spec["path"]), read_only=True)
    try:
        sql = spec.get("query") or f'SELECT * FROM "{spec["table"]}"'
        return con.execute(sql).df()
    finally:
        con.close()


class Sources:
    """Loads each named source once and caches it."""

    def __init__(self, specs: dict, root: Path):
        self.specs = specs or {}
        self.root = Path(root)
        self._cache: dict = {}

    def names(self):
        return list(self.specs)

    def frame(self, name: str) -> pd.DataFrame:
        if name not in self._cache:
            spec = self.specs.get(name)
            if spec is None:
                raise KeyError(f"unknown source '{name}'")
            kind = spec.get("type")
            if kind == "join":
                df = self._join(name, spec)
            elif kind not in LOADERS:
                raise ValueError(f"source '{name}': unsupported type '{kind}' (supported: {', '.join([*LOADERS, 'join'])})")
            else:
                df = LOADERS[kind](spec, self.root)
            if spec.get("rename"):
                df = df.rename(columns=spec["rename"])
            if spec.get("role") == "calendar":
                from . import draft
                df = df.copy()
                # One-row-per-day holiday calendars store only start; end is the same day (flag set at intake).
                if spec.get("single_day") and "start" in df.columns and "end" not in df.columns:
                    df["end"] = df["start"]
                if "name" in df.columns:
                    df["name"] = df["name"].map(draft.calendar_name_value)
                # Exact same name + start + end counts once (qualify row-sum vs set must agree per name).
                subset = [c for c in ("name", "start", "end") if c in df.columns]
                if len(subset) == 3:
                    df = df.drop_duplicates(subset=subset)
            for col in spec.get("date_columns", []):
                s = pd.to_datetime(df[col])
                if getattr(s.dt, "tz", None) is not None:
                    s = s.dt.tz_convert(None)
                df[col] = s.dt.normalize()
            self._cache[name] = df
        return self._cache[name]

    def frame_once(self, name: str) -> pd.DataFrame:
        """The source with exact copies of a row counted once (computed on the finished table, cached). Nothing is
        removed from `frame`: whether a copy is a second real record is decided per metric."""
        key = ("once", name)
        if key not in self._cache:
            self._cache[key] = self.frame(name).drop_duplicates()
        return self._cache[key]

    def overlay_column(self, name: str, column: str, values):
        """Temporarily add a column to one cached source. The original frame is restored on exit, including on raise."""
        import contextlib

        @contextlib.contextmanager
        def cm():
            base = self.frame(name)
            series = values if isinstance(values, pd.Series) else pd.Series(values, index=base.index)
            saved = self._cache[name]
            once_key = ("once", name)
            had_once = once_key in self._cache
            saved_once = self._cache.get(once_key)
            over = saved.copy()
            over[column] = series.reindex(over.index).to_numpy()
            self._cache[name] = over
            self._cache.pop(once_key, None)
            try:
                yield over
            finally:
                self._cache[name] = saved
                if had_once:
                    self._cache[once_key] = saved_once
                else:
                    self._cache.pop(once_key, None)
        return cm()

    def _join(self, name, spec):
        """A base table with attribute columns looked up from other tables by a key.

        spec: {type: join, base: <source>, joins: [{source: <source>, on: {base_col: key_col}, columns: [...]}]}.
        Each lookup key must be unique in its table, so every base row stays exactly one row; a base value with no
        match gets empty attributes (the data-quality step's reconciliation then shows it)."""
        df = self.frame(spec["base"]).copy()
        n = len(df)
        for j in spec.get("joins", []):
            (left, right), = j["on"].items()
            other = self.frame(j["source"])
            if not other[right].is_unique:
                raise ValueError(f"source '{name}': key '{right}' repeats in '{j['source']}'; a lookup needs one row per key")
            cols = [c for c in j.get("columns", []) if c != right]
            clash = [c for c in cols if c in df.columns]
            if clash:
                raise ValueError(f"source '{name}': '{j['source']}' would bring in {', '.join(clash)}, which '{spec['base']}' already has; "
                                 "the two are not the same number (an order's price repeated on each of its items would be added up once per item). "
                                 "Leave the column out of the join, or rename one of them.")
            look = other[[right, *cols]]
            if left != right:
                look = look.rename(columns={right: left})
            df = df.merge(look, on=left, how="left", validate="many_to_one")
        if len(df) != n:
            raise ValueError(f"source '{name}': the lookups changed the number of rows ({n} -> {len(df)})")
        return df


AGGS = {"sum", "count", "count_distinct", "mean", "min", "max"}
EXACT_COPIES = ("every_row", "once", "unknown")


def _align_date_window(df: pd.DataFrame, date_col: str, window: tuple) -> tuple[pd.DataFrame, pd.Timestamp, pd.Timestamp]:
    """Compare window bounds to date_col even when the column is timezone-aware."""
    start, end = pd.Timestamp(window[0]), pd.Timestamp(window[1])
    col = df[date_col]
    if pd.api.types.is_datetime64_any_dtype(col) and getattr(col.dt, "tz", None) is not None:
        col = col.dt.tz_convert(None)
        df = df.assign(**{date_col: col})
        start = start.tz_localize(None) if start.tzinfo else start
        end = end.tz_localize(None) if end.tzinfo else end
    return df, start, end


def aggregate(df: pd.DataFrame, agg: str, column: str | None, date_col: str,
              window: tuple, by: list | None = None, filters: dict | None = None,
              where_filled: str | None = None, *, source: str = "unknown") -> pd.Series | float:
    """Aggregate one measure over a date window [start, end] inclusive, optionally grouped."""
    df, start, end = _align_date_window(df, date_col, window)
    d = df[(df[date_col] >= start) & (df[date_col] <= end)]
    if where_filled:
        d = d[d[where_filled].notna()]
    if filters:
        from .workspace import _coerce_to_series, FilterColumnMissing  # delayed: avoid import cycle
        for col, val in filters.items():
            if col not in d.columns:
                raise FilterColumnMissing(col, source)
            vals = list(val) if isinstance(val, (list, tuple, set)) else [val]
            vals = _coerce_to_series(d[col], vals)
            d = d[d[col].isin(vals)]
    by = list(by or [])

    def agg_fn(frame):
        if agg == "count":
            return len(frame)
        series = frame[column]
        return {"sum": series.sum, "count_distinct": series.nunique, "mean": series.mean,
                "min": series.min, "max": series.max}[agg]()

    if not by:
        return float(agg_fn(d)) if len(d) or agg in ("sum", "count", "count_distinct") else float("nan")
    if agg == "count":
        return d.groupby(by).size().astype(float)
    g = d.groupby(by)[column]
    return {"sum": g.sum, "count_distinct": g.nunique, "mean": g.mean, "min": g.min, "max": g.max}[agg]().astype(float)
