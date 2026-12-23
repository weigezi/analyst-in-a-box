"""Data access. Every source type turns into the same thing: a table of rows.

Adding a new kind of source (an online spreadsheet, a warehouse) means adding one loader here;
nothing else in the skill changes.
"""

from __future__ import annotations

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
MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                      "september", "october", "november", "december"], 1)}
MONTHS.update({m[:3]: i for m, i in list(MONTHS.items())})


DERIVE_OPS = {"add": lambda a, b: a + b, "sub": lambda a, b: a - b, "mul": lambda a, b: a * b}
# "add" takes two or more columns; "sub" and "mul" take exactly two.
ADD_MIN_COLUMNS = 2
# Operations that are not a plain two-column arithmetic: a ratio that is blank where it cannot be taken, and bands.
DERIVE_SPECIAL = ("div", "bands", "by_key")
# by_key: one number per value of a key column (an order), put back on every row with that key.
BY_KEY_AGGS = ("count", "sum", "first")
# from_detail: the same three, but over the rows of another source (a detail table whose key repeats), attached back to
# this table by key. The other source is read through the Sources it is loaded by (see Sources.frame), never joined.
DERIVE_SPECIAL = (*DERIVE_SPECIAL, "from_detail")


def needs_other_source(specs) -> bool:
    """Whether a list of derived columns reads another source (op from_detail)."""
    return any((sp or {}).get("op") == "from_detail" for sp in specs or [])


def _numeric(df, name, c):
    if c not in df.columns:
        raise ValueError(f"derived column '{name}': no column '{c}' in the table")
    if not pd.api.types.is_numeric_dtype(df[c]) or pd.api.types.is_bool_dtype(df[c]):
        raise ValueError(f"derived column '{name}': column '{c}' is not a number")


def _bands(s: pd.Series, edges: list, labels: list) -> pd.Series:
    """Each value in the band [edge i-1, edge i): below the first edge is the first band, from the last edge up the last.
    A blank stays blank. The result is text (one label per band), so it reads as an ordinary category."""
    bins = [float("-inf"), *[float(e) for e in edges], float("inf")]
    cut = pd.cut(s.astype(float), bins=bins, right=False, labels=list(labels))
    return cut.astype(object).where(cut.notna(), None)


def _by_key(df: pd.DataFrame, agg: str, key: str, value: str | None) -> pd.Series:
    """count: rows with this key; sum: the value added over the key's rows (blank when all are blank); first: the first
    filled value of the key's rows. A row with a blank key gets a blank."""
    k = df[key]
    if agg == "count":
        per = k.dropna().value_counts()
    elif agg == "sum":
        per = df[value].groupby(k, dropna=True).sum(min_count=1)
    else:
        per = df[value].groupby(k, dropna=True).first()
    return k.map(per).astype(float)


def _key_text(s: pd.Series) -> pd.Series:
    """An id as text, blank kept blank. Whole numbers stored as decimals (an id column with a blank is read as 1.0, 2.0)
    are written without the ".0", so 1.0 here finds "1" there."""
    v = s
    if pd.api.types.is_float_dtype(s) and (s.dropna() % 1 == 0).all():
        v = s.astype("Int64")
    return v.astype(object).where(s.notna(), None).map(lambda x: None if x is None else str(x))


def _from_detail(df: pd.DataFrame, sp: dict, lookup) -> pd.Series:
    """One number per key of this table, from the rows of another source with that key: count (0 for a key with no rows
    there), sum (blank when all are blank) or first."""
    name, cols = sp.get("name"), list(sp.get("columns") or [])
    src = sp.get("source")
    if not src or not isinstance(src, str):
        raise ValueError(f"derived column '{name}': op from_detail needs 'source', the name of the detail table's source")
    if lookup is None:
        raise ValueError(f"derived column '{name}': op from_detail reads source '{src}', which can only be done through Sources")
    try:
        detail = lookup(src)
    except KeyError as e:
        # Detail table not in this run's sources: say so — do not pretend the derived column is available.
        raise ValueError(
            f"derived column '{name}': detail table '{src}' is missing from this run's sources "
            f"(from_detail cannot be computed without it)"
        ) from e
    dk = sp.get("detail_key") or cols[0]
    if cols[0] not in df.columns:
        raise ValueError(f"derived column '{name}': no column '{cols[0]}' in the table")
    if dk not in detail.columns:
        raise ValueError(f"derived column '{name}': source '{src}' has no column '{dk}'")
    if len(cols) > 1:
        _numeric(detail, name, cols[1])
    k, dkey = df[cols[0]], detail[dk]
    if k.dtype != dkey.dtype:      # the same id read as a number in one file and as text in the other
        k, dkey = _key_text(k), _key_text(dkey)
    agg = sp.get("agg")
    if agg == "count":
        per = dkey.dropna().value_counts()
        return k.map(per).astype(float).where(k.isna(), k.map(per).fillna(0).astype(float))
    vals = detail[cols[1]].groupby(dkey, dropna=True)
    per = vals.sum(min_count=1) if agg == "sum" else vals.first()
    return k.map(per).astype(float)


def apply_derived_columns(df: pd.DataFrame, specs: list, lookup=None) -> pd.DataFrame:
    """New columns from existing ones, in order (a later one may use an earlier one). A fixed set of operations, never an
    expression that is evaluated:
      [{name, op: sub|mul, columns: [a, b]}]      a blank in either column gives a blank;
      [{name, op: add, columns: [a, b, ...]}]     the sum of two or more columns, a blank in any of them gives a blank;
      [{name, op: div, columns: [a, b]}]          a / b, blank where a or b is blank or b is zero (a negative b divides as usual);
      [{name, op: bands, columns: [a], edges: [e1, ...], labels: [l0, l1, ...]}]  the band each value of a falls in,
          with literal edges (written at intake, never recomputed on load) and one label more than there are edges;
      [{name, op: by_key, agg: count, columns: [key]}] or [{name, op: by_key, agg: sum|first, columns: [key, a]}]
          one number per key (rows of an order, the order's amount added up or taken once), on every row of that key;
      [{name, op: from_detail, agg: count, columns: [key], source: S, detail_key: k}] or
      [{name, op: from_detail, agg: sum|first, columns: [key, a], source: S, detail_key: k}]
          the same per key, but over the rows of source S whose column k equals this table's key (a of S), attached back
          to this table by key; needs `lookup` (a source name -> its table, Sources.frame).
    Other keys of a spec (an explanation of where the edges came from) are kept as they are and not read here."""
    for sp in specs or []:
        name, op, cols = sp.get("name"), sp.get("op"), list(sp.get("columns") or [])
        if op not in DERIVE_OPS and op not in DERIVE_SPECIAL:
            raise ValueError(f"derived column '{name}': op must be one of {', '.join([*DERIVE_OPS, *DERIVE_SPECIAL])}, not {op!r}")
        if op in ("by_key", "from_detail") and sp.get("agg") not in BY_KEY_AGGS:
            raise ValueError(f"derived column '{name}': agg must be one of {', '.join(BY_KEY_AGGS)}, not {sp.get('agg')!r}")
        need = 1 if op == "bands" or (op in ("by_key", "from_detail") and sp.get("agg") == "count") else 2
        if op == "add":
            if len(cols) < ADD_MIN_COLUMNS:
                raise ValueError(f"derived column '{name}': op add needs at least two columns, got {len(cols)}")
        elif len(cols) != need:
            raise ValueError(f"derived column '{name}': needs exactly {'one column' if need == 1 else 'two columns'}, got {len(cols)}")
        if not name or name in df.columns:
            raise ValueError(f"derived column '{name}': the table already has a column of that name")
        if op == "from_detail":
            df[name] = _from_detail(df, sp, lookup)
            continue
        if op == "by_key":
            if cols[0] not in df.columns:
                raise ValueError(f"derived column '{name}': no column '{cols[0]}' in the table")
            for c in cols[1:]:
                _numeric(df, name, c)
            df[name] = _by_key(df, sp["agg"], cols[0], cols[1] if len(cols) > 1 else None)
            continue
        for c in cols:
            _numeric(df, name, c)
        if op == "div":
            a, b = df[cols[0]].astype(float), df[cols[1]].astype(float)
            ok = b.notna() & (b != 0) & a.notna()
            df[name] = (a / b.where(ok)).where(ok)
        elif op == "bands":
            edges, labels = list(sp.get("edges") or []), list(sp.get("labels") or [])
            if not edges or any(not isinstance(e, (int, float)) or isinstance(e, bool) for e in edges):
                raise ValueError(f"derived column '{name}': edges must be a non-empty list of numbers "
                             "(YAML reads 1e3 as text: write 1000 or 1.0e+3)")
            if any(b <= a for a, b in zip(edges, edges[1:])):
                raise ValueError(f"derived column '{name}': edges must increase")
            if len(labels) != len(edges) + 1 or len(set(map(str, labels))) != len(labels):
                raise ValueError(f"derived column '{name}': needs {len(edges) + 1} different labels, one per band")
            df[name] = _bands(df[cols[0]], edges, [str(x) for x in labels])
        elif op == "add":
            total = df[cols[0]]
            for c in cols[1:]:
                total = total + df[c]
            df[name] = total
        else:
            df[name] = DERIVE_OPS[op](df[cols[0]], df[cols[1]])
    return df


def div_denominator_evidence(numerator: pd.Series, denominator: pd.Series) -> dict:
    """Row counts for a division a / b: how many rows have a zero, a negative or an empty denominator. Numbers only;
    the division itself leaves a blank where b is zero or empty and divides as usual where b is negative."""
    b = pd.to_numeric(denominator, errors="coerce")
    return {"rows": int(len(b)), "zero_denominator_rows": int((b == 0).sum()),
            "negative_denominator_rows": int((b < 0).sum()), "null_denominator_rows": int(b.isna().sum())}

def clean(df: pd.DataFrame, derive: list | None = None, exclude_rows: dict | None = None,
          drop_duplicates: bool = False, derive_columns: list | None = None) -> pd.DataFrame:
    """The one place a table is tidied, for intake and for every later run: header cells lose their outer spaces, and the
    dates the workspace derived from several columns (see `derive_dates`) are added. Cell values are never rewritten:
    a text column stays text (`currency_column_evidence` counts the cells that carry a currency sign)."""
    stripped = {c: c.strip() for c in df.columns if isinstance(c, str) and c != c.strip()}
    taken = set(df.columns)
    # a header that would collide with another once its spaces are gone keeps its spaces
    df = df.rename(columns={c: n for c, n in stripped.items() if n not in taken and list(stripped.values()).count(n) == 1})
    for d in derive or []:
        df[d["name"]] = derive_dates(df, d)
    df = apply_derived_columns(df, derive_columns)
    df = exclude(df, exclude_rows)
    for c in df.columns:
        if pd.api.types.is_datetime64_any_dtype(df[c]) and getattr(df[c].dt, "tz", None) is not None:
            df[c] = df[c].dt.tz_convert(None)
    return df.drop_duplicates() if drop_duplicates else df


def currency_column_evidence(df: pd.DataFrame) -> list[dict]:
    """For every text column: how many cells carry a currency sign or a thousands comma (symbol_rows) and, in a column that
    has any, how many filled cells are not a number once the sign, commas and blanks are taken out (unparsed_rows, with
    up to five of them in unparsed_samples). The table is not changed."""
    out = []
    for c in df.columns:
        s = df[c]
        if not (s.dtype == object or pd.api.types.is_string_dtype(s)):   # pandas 3 reads text as its own "str" type
            continue
        vals = s.dropna().astype(str)
        symbol = vals.str.contains(r"[$€£¥,]", regex=True)
        item = {"column": c, "symbol_rows": int(symbol.sum()), "unparsed_rows": 0, "unparsed_samples": []}
        if item["symbol_rows"]:
            stripped = vals.str.replace(r"[$€£¥,\s]", "", regex=True)
            bad = vals[pd.to_numeric(stripped, errors="coerce").isna() & (stripped != "")]
            item["unparsed_rows"] = int(len(bad))
            item["unparsed_samples"] = [str(x) for x in bad.unique()[:5]]
        out.append(item)
    return out


def exclude(df: pd.DataFrame, exclude_rows: dict | None) -> pd.DataFrame:
    # Cancelled, refunded or otherwise reversed rows, as named by the user at intake ({column: [values]}). They are
    # dropped here, once, so every number, every quality check and every group size sees the same table.
    for col, values in (exclude_rows or {}).items():
        if col in df.columns:
            df = df[~df[col].astype(str).isin([str(v) for v in values])]
    return df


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


def _own_derive(spec):
    """The derived columns a loader applies by itself: all of them, unless one reads another source (from_detail); then
    none, and Sources.frame applies the whole list in order (a loader called alone gets the table without them)."""
    specs = spec.get("derive_columns")
    return None if needs_other_source(specs) else specs


@loader("csv")
def _csv(spec, root):
    opts = {**READ_AS_TEXT, **READ_CSV_ONCE, **spec.get("options", {})}
    return clean(pd.read_csv(root / spec["path"], **opts), spec.get("derive_dates"), spec.get("exclude_rows"),
                 spec.get("drop_duplicates", False), _own_derive(spec))


@loader("excel")
def _excel(spec, root):
    opts = {**READ_AS_TEXT, **spec.get("options", {})}
    return clean(pd.read_excel(root / spec["path"], sheet_name=spec.get("sheet", 0), **opts), spec.get("derive_dates"),
                 spec.get("exclude_rows"), spec.get("drop_duplicates", False), _own_derive(spec))


@loader("sqlite")
def _sqlite(spec, root):
    con = sqlite3.connect(root / spec["path"])
    try:
        sql = spec.get("query") or f'SELECT * FROM "{spec["table"]}"'
        return apply_derived_columns(pd.read_sql_query(sql, con), _own_derive(spec))
    finally:
        con.close()


@loader("duckdb")
def _duckdb(spec, root):
    import duckdb  # optional dependency, only needed for this source type
    con = duckdb.connect(str(root / spec["path"]), read_only=True)
    try:
        sql = spec.get("query") or f'SELECT * FROM "{spec["table"]}"'
        return apply_derived_columns(con.execute(sql).df(), _own_derive(spec))
    finally:
        con.close()


class Sources:
    """Loads each named source once and caches it."""

    def __init__(self, specs: dict, root: Path):
        self.specs = specs or {}
        self.root = Path(root)
        self._cache: dict = {}
        self._date_evidence: dict = {}
        self._join_evidence: dict = {}

    def names(self):
        return list(self.specs)

    def frame(self, name: str) -> pd.DataFrame:
        if name not in self._cache:
            spec = self.specs.get(name)
            if spec is None:
                raise KeyError(f"unknown source '{name}'")
            kind = spec.get("type")
            if kind == "join":
                # Rebuilt main table: lookups first, then derive_columns (including from_detail). Dropping derive here
                # would silently lose detail-based dimensions that were already proposed.
                df = self._join(name, spec)
                derive = spec.get("derive_columns")
                if derive:
                    df = apply_derived_columns(df, derive, lookup=self.frame if needs_other_source(derive) else None)
                    df = exclude(df, spec.get("exclude_rows"))
                    if spec.get("drop_duplicates"):
                        df = df.drop_duplicates()
            elif kind not in LOADERS:
                raise ValueError(f"source '{name}': unsupported type '{kind}' (supported: {', '.join([*LOADERS, 'join'])})")
            elif needs_other_source(spec.get("derive_columns")):
                # derived columns that read another source (from_detail): loaded without them, then applied here in the
                # same order as clean does (derived columns, then the excluded rows), with this Sources as the lookup
                plain = {k: v for k, v in spec.items() if k not in ("derive_columns", "exclude_rows", "drop_duplicates")}
                df = apply_derived_columns(LOADERS[kind](plain, self.root), spec.get("derive_columns"), lookup=self.frame)
                df = exclude(df, spec.get("exclude_rows"))
                if spec.get("drop_duplicates"):
                    df = df.drop_duplicates()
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
                raw = df[col]
                s = pd.to_datetime(raw, errors="coerce")
                if getattr(s.dt, "tz", None) is not None:
                    s = s.dt.tz_convert(None)
                bad = raw[s.isna() & raw.notna()]
                self._date_evidence.setdefault(name, {})[col] = {
                    "unparsed_count": int(len(bad)), "unparsed_samples": [str(x) for x in bad.unique()[:5]]}
                df[col] = s.dt.normalize()
            self._cache[name] = df
        return self._cache[name]

    def date_parse_evidence(self, name: str) -> dict:
        """{date column: {unparsed_count, unparsed_samples}}: the cells of the source's date_columns that are not a date
        (they are blank in the table; the other rows keep their dates)."""
        self.frame(name)
        return self._date_evidence.get(name, {})

    def join_evidence(self, name: str) -> dict:
        """What the lookups of a join source did: rows before and after, and for each lookup the number of keys that repeat
        in its table (right_duplicate_key_count), the rows those keys sit on (right_duplicate_row_count), the columns it
        brought that the base already has (clash_columns) and the names they were kept under (renamed_columns)."""
        self.frame(name)
        return self._join_evidence.get(name, {})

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
        Nothing stops the join. A key that repeats in the lookup repeats the base row (the row count shows it); a column the
        base already has comes in under the name <column>_<source>. What happened is in join_evidence(name)."""
        df = self.frame(spec["base"]).copy()
        n = len(df)
        ev = {"joins": [], "rows_before": n, "right_duplicate_key_count": 0, "right_duplicate_row_count": 0,
              "clash_columns": [], "renamed_columns": {}}
        for j in spec.get("joins", []):
            (left, right), = j["on"].items()
            other = self.frame(j["source"])
            counts = other[right].dropna().value_counts()
            dup_keys, dup_rows = int((counts > 1).sum()), int(counts[counts > 1].sum())
            cols = [c for c in j.get("columns", []) if c != right]
            clash = [c for c in cols if c in df.columns]
            rename = {c: f"{c}_{j['source']}" for c in clash}
            look = other[[right, *cols]].rename(columns=rename)
            if left != right:
                look = look.rename(columns={right: left})
            before = len(df)
            df = df.merge(look, on=left, how="left")
            ev["joins"].append({"source": j["source"], "right_duplicate_key_count": dup_keys,
                                "right_duplicate_row_count": dup_rows, "clash_columns": clash, "renamed_columns": rename,
                                "rows_before": before, "rows_after": len(df)})
            ev["right_duplicate_key_count"] += dup_keys
            ev["right_duplicate_row_count"] += dup_rows
            ev["clash_columns"] += [c for c in clash if c not in ev["clash_columns"]]
            ev["renamed_columns"].update(rename)
        ev["rows_after"] = len(df)
        self._join_evidence[name] = ev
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
