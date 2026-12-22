"""A workspace is one company's knowledge. The skill is generic; everything specific lives here.

<workspace>/
  project.yaml   name, language, data sources, external sources
  model.yaml     method layer: measures, metrics, identities, dimensions, priorities, comparisons
  rules.yaml     named params (with sources) and decision tables
  world.yaml     the part of the world that explains the numbers
  corrections.jsonl, regressions/, runs/   written by the skill as it is used
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import yaml

from . import defaults
from .sources import AGGS, Sources, aggregate

STATUSES = ("confirmed", "proposed", "retired")
SOURCE_KINDS = ("user", "document", "data", "system_record", "general_knowledge", "demo_setting", "formula",
                "inferred", "default")

# Policy switch (locked false): only items the user edited or individually ticked become confirmed.
# Passing the whole hypothesis card, bulk-accepting suggestions, or leaving an item unanswered
# leaves it inferred / default. Set True only to restore bulk-confirm behaviour.
ACCEPT_ALL_CONFIRMS = False

# Buckets where confirm also rewrites source to user+quote (E2 / corrections).
PROMOTE_SOURCE_BUCKETS = frozenset({"families", "decompositions", "scopes", "candidates", "findings"})
MODEL_BUCKETS = frozenset({"families", "decompositions", "scopes"})
WORLD_BUCKETS = frozenset({"mechanisms", "events", "actions", "candidates", "findings", "entities", "relations"})


class InferredNotADefinition(ValueError):
    """An inferred, unconfirmed item cannot be used as a metric/filter/threshold definition."""

    error_id = "inferred_not_a_definition"

    def __init__(self, what: str = "item"):
        self.what = what
        super().__init__(f"error: {self.error_id}: inferred {what} is not a usable definition until confirmed")


class FilterColumnMissing(ValueError):
    """A filter names a column that does not exist in the source table.
    
    过滤条件里的列在表里找不到。
    A filter column does not exist in the table being read.
    """

    error_id = "filter_column_missing"

    def __init__(self, column: str, source: str, dimension: str | None = None):
        self.column = column
        self.source = source
        self.dimension = dimension
        if dimension:
            super().__init__(
                f"error: {self.error_id}: 维度「{dimension}」的过滤列「{column}」在来源「{source}」里不存在 / "
                f"filter column \"{column}\" for dimension \"{dimension}\" does not exist in source \"{source}\""
            )
        else:
            super().__init__(
                f"error: {self.error_id}: 过滤列「{column}」在来源「{source}」里不存在 / "
                f"filter column \"{column}\" does not exist in source \"{source}\""
            )


class AuxiliarySourceSkipped(ValueError):
    """An auxiliary table cannot be read under this filter, and no join view supplies the column.

    The caller must skip that table. It must not treat the missing read as a zero.
    """

    error_id = "auxiliary_source_skipped"

    def __init__(self, source: str, missing_columns, missing_dimensions=None, metric=None, measure=None):
        self.source = source
        self.missing_columns = list(missing_columns or [])
        self.missing_dimensions = list(missing_dimensions or [])
        self.metric = metric
        self.measure = measure
        cols = ", ".join(self.missing_columns) or "?"
        super().__init__(
            f"error: {self.error_id}: auxiliary source \"{source}\" lacks column(s) {cols} / "
            f"辅助来源「{source}」缺少列 {cols}"
        )


def accepted_status(via: str = "picked") -> str:
    """Status for an answer the user accepted. `via` is picked | bulk_accept (from answers._via)."""
    if via == "bulk_accept" and not ACCEPT_ALL_CONFIRMS:
        return "proposed"
    return "confirmed"


def _answer_as_comparable(value) -> object:
    """Normalize an answer or suggested value for equality (lists keep order; dicts sort keys)."""
    if isinstance(value, dict):
        return tuple(sorted((str(k), _answer_as_comparable(v)) for k, v in value.items()))
    if isinstance(value, (list, tuple)):
        return tuple(_answer_as_comparable(x) for x in value)
    if value is None:
        return None
    return str(value)


def answer_matches_suggestion(answer, suggested) -> bool:
    if suggested is None:
        return False
    return _answer_as_comparable(answer) == _answer_as_comparable(suggested)


def suggestion_match_counts(questions: list, answers: dict | None) -> tuple[int, int]:
    """Visible check for `_via`: count questions that have a suggested answer.

    N = bulk_accept or answer equals the suggestion (including a hand pick that matches).
    M = the rest of those questions. Counts come from the answers themselves, not from `_via` alone.
    """
    answers = answers or {}
    via_map = answers.get("_via") or {}
    if not isinstance(via_map, dict):
        via_map = {}
    n = m = 0
    for q in questions or []:
        if not isinstance(q, dict) or "id" not in q:
            continue
        if "suggested" not in q or q.get("suggested") is None:
            continue
        qid = q["id"]
        via = via_map.get(qid, "picked")
        raw = answers.get(qid)
        matched = via == "bulk_accept" or answer_matches_suggestion(raw, q.get("suggested"))
        if matched:
            n += 1
        else:
            m += 1
    return n, m


def suggestion_match_line(n: int, m: int, lang: str = "en") -> str:
    if lang == "zh":
        return f"采纳建议 {n} / 手选 {m}"
    return f"matches suggestion {n} / chosen by hand {m}"


def user_source(quote: str, today: str | None = None, *, quote_auto: bool = False, note: str | None = None) -> dict:
    """Build a kind:user source. Quote must be non-empty for a real user claim."""
    out = {"kind": "user", "date": today or dt.date.today().isoformat(), "quote": quote}
    if quote_auto:
        out["quote_auto"] = True
    if note:
        out["note"] = note
    return out


def default_source(note: str = "not answered; default", today: str | None = None) -> dict:
    return {"kind": "default", "date": today or dt.date.today().isoformat(), "note": note}


def is_new_route(root) -> bool:
    """New route: new_route.json or landing.json at the workspace root."""
    root = Path(root)
    return (root / "new_route.json").is_file() or (root / "landing.json").is_file()


def require_usable_definition(item: dict | None, what: str = "item") -> dict:
    """Refuse source.kind inferred unless status is confirmed. Proposed ratios and default thresholds pass."""
    if not isinstance(item, dict):
        raise InferredNotADefinition(what)
    src = item.get("source") if isinstance(item.get("source"), dict) else {}
    if src.get("kind") == "inferred" and item.get("status") != "confirmed":
        raise InferredNotADefinition(what)
    return item


def threshold_from_answer(answers: dict, key: str, default_value, today: str) -> dict:
    """Map a threshold/choice answer to {value, source, status}. unknown / missing / bulk_accept → default."""
    via = (answers.get("_via") or {}).get(key, "picked")
    missing = key not in answers
    raw = answers.get(key, "unknown")
    unknown = missing or raw in (None, "unknown", "don't know", "dont_know")
    if unknown or (via == "bulk_accept" and not ACCEPT_ALL_CONFIRMS):
        if via == "bulk_accept" and not unknown:
            try:
                value = float(raw)
            except (TypeError, ValueError):
                value = float(default_value)
        else:
            value = float(default_value)
        return {"value": value, "source": default_source("not answered; default", today), "status": "proposed"}
    value = float(raw) if not isinstance(raw, (int, float)) else float(raw)
    src = user_source(f"{key}: {raw}", today, quote_auto=True)
    return {"value": value, "source": src, "status": accepted_status(via)}


def _read(path: Path, default):
    if not path.exists():
        return default
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or default


def label(x, lang: str = "en") -> str:
    if isinstance(x, dict):
        return str(x.get(lang) or x.get("en") or x.get("zh") or next(iter(x.values()), ""))
    return "" if x is None else str(x)


def window(start, end) -> tuple:
    return (dt.date.fromisoformat(str(start)), dt.date.fromisoformat(str(end)))


def _as_filter_values(val):
    if isinstance(val, (list, tuple, set)):
        return list(val)
    return [val]


def _cache_key_value(v):
    """Cache key fragment that keeps type (so 0 and '0' never share an entry)."""
    if isinstance(v, (list, tuple, set)):
        parts = tuple(sorted((_cache_key_value(x) for x in v), key=lambda p: (p[0], str(p[1]))))
        return ("seq", parts)
    return (type(v).__name__, v)


def _coerce_to_series(series, values: list):
    """Match filter values to a column's dtype so stringified keys still hit numeric cells."""
    import pandas as pd

    if not values or series is None or series.empty:
        return values
    non_null = series.dropna()
    if non_null.empty:
        return values
    # Build a map from string form → one native value present in the column.
    by_str = {}
    for raw in non_null.unique():
        by_str.setdefault(str(raw), raw)
    out = []
    for v in values:
        if v in non_null.values or (hasattr(non_null, "isin") and bool(non_null.isin([v]).any())):
            out.append(v)
            continue
        hit = by_str.get(str(v))
        if hit is not None:
            out.append(hit)
            continue
        # Last resort: try casting to the series dtype (e.g. "1" → 1 for int64).
        try:
            if pd.api.types.is_integer_dtype(series.dtype):
                out.append(type(non_null.iloc[0])(int(v)) if not isinstance(v, (int, float)) else type(non_null.iloc[0])(v))
            elif pd.api.types.is_float_dtype(series.dtype):
                out.append(float(v))
            elif pd.api.types.is_bool_dtype(series.dtype):
                out.append(str(v).lower() in ("1", "true", "yes"))
            else:
                out.append(v)
        except (TypeError, ValueError):
            out.append(v)
    return out


def resolve_run_slice(ws: "Workspace", config: dict) -> tuple[dict, dict]:
    """Include/exclude for a run: named scope plus equality filters from config."""
    include: dict = {}
    exclude: dict = {}
    scope_id = config.get("scope")
    if scope_id:
        sc = ws.scope(scope_id)
        include.update(dict(sc.get("include") or {}))
        exclude.update(dict(sc.get("exclude") or {}))
    include.update(dict(config.get("filters") or {}))
    return include, exclude


def shift_window(w: tuple, how: str) -> tuple:
    """The base for a window. Rules and their names live in windows.base; this keeps the 0.1 call signature."""
    from .windows import base
    return base(w, how)[0]


class Workspace:
    def __init__(self, root):
        self.root = Path(root)
        self.project = _read(self.root / "project.yaml", {})
        self.model = _read(self.root / "model.yaml", {})
        self.rules = _read(self.root / "rules.yaml", {})
        self.world = _read(self.root / "world.yaml", {})
        self.sources = Sources(self.project.get("sources", {}), self.root)
        self.external = Sources(self.project.get("external", {}), self.root)
        # Set by run for the length of one run, then reset: days left out of every window, and per-day scaling.
        self.exclude_days: frozenset = frozenset()
        self.run_exclude: dict = {}
        self.per_day = False
        self.run_metric = None
        self._daily: dict = {}
        self._unique: dict = {}

    # ---------- lookups ----------
    @property
    def lang(self):
        return self.project.get("language", "en")

    @property
    def measures(self):
        return self.model.get("measures", {})

    def measure_additivity(self, name: str) -> str:
        """The additivity of a measure: 'additive', 'distinct_count', or 'non_additive'.
        
        If the measure has an explicit 'additivity' field, use it. Otherwise, infer from 'agg':
        - sum, count → additive
        - count_distinct → distinct_count
        - mean, min, max → non_additive
        """
        m = self.measures.get(name, {})
        if m.get("additivity"):
            return m["additivity"]
        agg = m.get("agg")
        if agg in ("sum", "count"):
            return "additive"
        if agg == "count_distinct":
            return "distinct_count"
        return "non_additive"

    @property
    def metrics(self):
        return self.model.get("metrics", {})

    @property
    def dimensions(self):
        return self.model.get("dimensions", {})

    def scope(self, scope_id: str) -> dict:
        scopes = self.model.get("scopes") or {}
        if scope_id not in scopes:
            raise KeyError(f"unknown scope {scope_id}")
        item = scopes[scope_id]
        # New route: an inferred scope may be used; the report (later work) still has to say it was guessed.
        if is_new_route(self.root):
            if not isinstance(item, dict):
                raise InferredNotADefinition("scope")
            return item
        return require_usable_definition(item, what="scope")

    @property
    def params(self):
        return self.rules.get("params", {})

    def tables(self):
        return {t["id"]: t for t in self.rules.get("tables", [])}

    def column(self, measure: str, dim: str) -> str:
        m = self.measures[measure]
        return (m.get("columns") or {}).get(dim) or self.dimensions[dim].get("column", dim)

    def metric_measures(self, metric: str) -> list:
        m = self.metrics[metric]
        if m.get("kind") == "ratio":
            return [self.metrics[m["numerator"]]["measure"], self.metrics[m["denominator"]]["measure"]]
        return [m["measure"]]

    def metric_dimensions(self, metric: str) -> set:
        """Dimensions every measure of this metric can be cut by."""
        sets = [set(self.measures[x].get("dimensions", [])) for x in self.metric_measures(metric)]
        return set.intersection(*sets) if sets else set()

    # ---------- numbers ----------
    def _row_unique(self, source, column) -> bool:
        """True when a column never repeats in the source: a distinct count over it is then a plain row count."""
        k = (source, column)
        if k not in self._unique:
            s = self.sources.frame(source)[column]
            self._unique[k] = bool(s.notna().all() and s.is_unique)
        return self._unique[k]

    def _additive_by_day(self, name) -> bool:
        m = self.measures[name]
        return m["agg"] in ("sum", "count") or (m["agg"] == "count_distinct" and self._row_unique(m["source"], m["column"]))

    # ---------- exact copies of a row ----------
    def _exact_copies(self, source):
        """The user's answer about exact copies for a source (follows a join to its base table), or None."""
        seen = set()
        while source in self.sources.specs and source not in seen:
            seen.add(source)
            spec = self.sources.specs[source]
            if spec.get("exact_copies"):
                return spec["exact_copies"]
            source = spec.get("base")
        return None

    def measure_policy(self, name) -> str:
        """'every': the number counts every row whether or not copies are real (a sum, a distinct count, min, max).
        'depends': it changes with the answer (a count of rows, a mean)."""
        return "depends" if self.measures[name]["agg"] in ("count", "mean") else "every"

    def copies_policy(self, metric) -> str:
        m = self.metrics[metric]
        if m.get("kind") == "ratio":
            return "depends" if "depends" in (self.copies_policy(m["numerator"]), self.copies_policy(m["denominator"])) else "every"
        return self.measure_policy(m["measure"])

    def _reading(self, name, copies):
        """'each' or 'once': an explicit request wins; else the user's answer, for a measure that depends on it."""
        if copies:
            return copies
        if self.measure_policy(name) == "depends" and self._exact_copies(self.measures[name]["source"]) == "once":
            return "once"
        return "each"

    def copies_readings(self, metric, w, filters=None) -> "dict | None":
        """Both readings of a metric that depends on exact copies, or None for one that does not.
        {each, once, relative_difference, differ, param, reason, headline}: `differ` is true when the two differ by more
        than the `copies_second_number_min_diff` param (a second number is then worth showing)."""
        if self.copies_policy(metric) != "depends":
            return None
        each, once = self.total(metric, w, filters, copies="each"), self.total(metric, w, filters, copies="once")
        rel = abs(each - once) / abs(once) if once else float("nan")
        limit = defaults.param(self, "copies_second_number_min_diff")
        answer = next((self._exact_copies(self.measures[x]["source"]) for x in self.metric_measures(metric)), None)
        return {"each": each, "once": once, "relative_difference": rel, "differ": bool(rel > limit), "param": "copies_second_number_min_diff",
                "limit": limit, "headline": "once" if answer == "once" else "each", "answer": answer,
                "reason": defaults.PARAMS["copies_second_number_min_diff"]["source"]["note"]}

    def _exclude_fcols(self, name: str) -> dict:
        exc = self.run_exclude or {}
        return {self.column(name, k): _as_filter_values(v) for k, v in exc.items()}

    def _sources_of_metric(self, metric) -> set:
        """Every measure source of this metric, plus the tables a join stands on."""
        if not metric or metric not in (self.metrics or {}):
            return set()
        try:
            measures = self.metric_measures(metric)
        except (KeyError, TypeError):
            return set()
        out = set()
        for measure in measures:
            if measure not in self.measures:
                continue
            seen, cur = set(), self.measures[measure].get("source")
            while cur and cur not in seen:
                seen.add(cur)
                out.add(cur)
                spec = self.sources.specs.get(cur) or {}
                if spec.get("type") != "join":
                    break
                cur = spec.get("base")
        return out

    def _primary_sources(self) -> set:
        """Sources of the north star and of the metric this run is analyzing.

        A ratio north star has no single measure, so every one of its measures
        counts. The run's own target metric is primary too: its table is not an
        auxiliary table that can be skipped.
        """
        out = set()
        north = (self.model or {}).get("north_star")
        out |= self._sources_of_metric(north)
        run_metric = getattr(self, "run_metric", None)
        if run_metric and run_metric != north:
            out |= self._sources_of_metric(run_metric)
        if not out:
            return set(self.sources.specs)
        return out

    def _join_includes(self, spec: dict, source: str) -> bool:
        specs, seen, cur = self.sources.specs, set(), spec.get("base")
        while cur and cur not in seen:
            if cur == source:
                return True
            seen.add(cur)
            parent = specs.get(cur) or {}
            cur = parent.get("base") if parent.get("type") == "join" else None
        return any(j.get("source") == source for j in spec.get("joins") or [])

    def _join_view_with_columns(self, source: str, columns: list) -> str | None:
        """A join that includes this source and whose frame has every column."""
        hits = []
        for name, spec in self.sources.specs.items():
            if spec.get("type") != "join" or not self._join_includes(spec, source):
                continue
            frame = self.sources.frame(name)
            if all(c in frame.columns for c in columns):
                hits.append(name)
        if not hits:
            return None
        direct = [n for n in hits if self.sources.specs[n].get("base") == source]
        return sorted(direct or hits)[0]

    def _main_or_join_has_columns(self, columns: list) -> bool:
        """True when the north-star table or any join view already has these columns."""
        names = list(self._primary_sources())
        names += [n for n, spec in self.sources.specs.items() if spec.get("type") == "join" and n not in names]
        for name in names:
            frame = self.sources.frame(name)
            if all(c in frame.columns for c in columns):
                return True
        return False

    def _resolve_source_frame(self, source: str, columns: list, col_to_dim: dict | None = None):
        """Frame that contains every column, or raise when an auxiliary table must be skipped.

        Prefer this source. Else a join view that includes it. When this source is not a
        primary table and the main table or a join view has the missing columns, raise
        AuxiliarySourceSkipped so the caller does not invent a zero. Raise
        FilterColumnMissing only when the main table and the join views lack a column too.
        """
        col_to_dim = col_to_dim or {}
        columns = list(dict.fromkeys(c for c in columns if c))
        frame = self.sources.frame(source)
        missing = [c for c in columns if c not in frame.columns]
        if not missing:
            return frame, source
        alt = self._join_view_with_columns(source, columns)
        if alt is not None:
            return self.sources.frame(alt), alt
        if source not in self._primary_sources() and self._main_or_join_has_columns(missing):
            dims = [col_to_dim.get(c) or c for c in missing]
            raise AuxiliarySourceSkipped(source, missing, dims, metric=getattr(self, "run_metric", None))
        raise FilterColumnMissing(missing[0], source, dimension=col_to_dim.get(missing[0]))

    def _measure_on_frame(self, frame, measure: dict, w, cols, fcols, xcols, col_to_dim):
        """Aggregate one already-resolved frame. Used when a join view supplies a missing column."""
        import pandas as pd
        df = frame
        if self.exclude_days:
            df = df[~df[measure["date"]].isin([pd.Timestamp(x) for x in self.exclude_days])]
        if xcols:
            df = self._apply_slice_filters(df, {}, xcols, source=measure["source"], col_to_dim=col_to_dim)
        return aggregate(df, measure["agg"], measure.get("column"), measure["date"], w, cols, fcols,
                         measure.get("where_filled"), source=measure["source"])

    def _apply_slice_filters(self, df, fcols: dict, xcols: dict, *, source: str = "unknown",
                              col_to_dim: dict | None = None):
        """Apply include and exclude filters.
        
        col_to_dim: optional {column_name: dimension_id} mapping for error messages.
        """
        d = df
        col_to_dim = col_to_dim or {}
        for col, val in fcols.items():
            if col not in d.columns:
                raise FilterColumnMissing(col, source, dimension=col_to_dim.get(col))
            vals = _coerce_to_series(d[col], _as_filter_values(val))
            d = d[d[col].isin(vals)]
        for col, vals in xcols.items():
            if col not in d.columns:
                raise FilterColumnMissing(col, source, dimension=col_to_dim.get(col))
            coerced = _coerce_to_series(d[col], _as_filter_values(vals))
            d = d[~d[col].isin(coerced)]
        return d

    def _daily_frame(self, name, cols, fcols, once=False, col_to_dim=None):
        """Day x group table of one measure, cached: window totals become slices of it."""
        xcols = self._exclude_fcols(name)
        key = (name, tuple(cols),
               tuple(sorted((k, _cache_key_value(v)) for k, v in fcols.items())),
               tuple(sorted((k, _cache_key_value(v)) for k, v in xcols.items())), once)
        if key not in self._daily:
            m = self.measures[name]
            d = self.sources.frame_once(m["source"]) if once else self.sources.frame(m["source"])
            # Build col_to_dim for xcols (run_exclude) if not provided
            if col_to_dim is None:
                col_to_dim = {}
            xcol_to_dim = {self.column(name, k): k for k in (self.run_exclude or {})}
            full_col_to_dim = {**col_to_dim, **xcol_to_dim}
            d = self._apply_slice_filters(d, fcols, xcols, source=m["source"], col_to_dim=full_col_to_dim)
            if m.get("where_filled"):
                d = d[d[m["where_filled"]].notna()]
            import pandas as pd
            date_s = d[m["date"]]
            if pd.api.types.is_datetime64_any_dtype(date_s) and getattr(date_s.dt, "tz", None) is not None:
                d = d.assign(**{m["date"]: date_s.dt.tz_convert(None)})
            g = d.groupby([m["date"], *cols], dropna=True)
            s = g.size() if m["agg"] != "sum" else g[m["column"]].sum()
            s = s.astype(float)
            self._daily[key] = s.unstack(cols) if cols else s.to_frame("_all")
        return self._daily[key]

    def _measure(self, name, w, by=None, filters=None, copies=None):
        m = self.measures[name]
        once = self._reading(name, copies) == "once"
        cols = [self.column(name, d) for d in (by or [])]
        fcols = {self.column(name, k): v for k, v in (filters or {}).items()}
        col_to_dim = {self.column(name, k): k for k in (filters or {})}
        col_to_dim.update({self.column(name, d): d for d in (by or [])})
        xcols = self._exclude_fcols(name)
        xcol_to_dim = {self.column(name, k): k for k in (self.run_exclude or {})}
        resolved = self._resolve_source_frame(m["source"], [*cols, *fcols, *xcols], {**col_to_dim, **xcol_to_dim})
        frame, used = resolved
        if used != m["source"]:
            return self._measure_on_frame(frame, m, w, cols, fcols, xcols, {**col_to_dim, **xcol_to_dim})
        if self._additive_by_day(name):
            import pandas as pd
            f = self._daily_frame(name, cols, fcols, once, col_to_dim=col_to_dim)
            start, end = pd.Timestamp(w[0]), pd.Timestamp(w[1])
            if isinstance(f.index, pd.DatetimeIndex) and f.index.tz is not None:
                start = start.tz_localize(None) if start.tzinfo is None else start.tz_convert(None)
                end = end.tz_localize(None) if end.tzinfo is None else end.tz_convert(None)
                f = f.copy()
                f.index = f.index.tz_convert(None)
            part = f.loc[(f.index >= start) & (f.index <= end)]
            if self.exclude_days:
                part = part.loc[~part.index.isin([pd.Timestamp(x) for x in self.exclude_days])]
            if not cols:
                return float(part["_all"].sum()) if len(part) else 0.0
            present = part.notna().any(axis=0)
            return part.loc[:, present].sum(axis=0)
        df = self.sources.frame_once(m["source"]) if once else self.sources.frame(m["source"])
        if self.exclude_days:
            import pandas as pd
            df = df[~df[m["date"]].isin([pd.Timestamp(x) for x in self.exclude_days])]
        if xcols:
            xcol_to_dim = {self.column(name, k): k for k in (self.run_exclude or {})}
            df = self._apply_slice_filters(df, {}, xcols, source=m["source"], col_to_dim=xcol_to_dim)
        for col in fcols:
            if col not in df.columns:
                raise FilterColumnMissing(col, m["source"], dimension=col_to_dim.get(col))
        return aggregate(df, m["agg"], m.get("column"), m["date"], w, cols, fcols, m.get("where_filled"),
                         source=m["source"])

    def excluding(self, days):
        """Context manager: leave these days out of every window until the block ends."""
        import contextlib

        @contextlib.contextmanager
        def cm():
            old = self.exclude_days
            self.exclude_days = frozenset(old | set(days))
            try:
                yield self
            finally:
                self.exclude_days = old
        return cm()

    def labeled_column(self, source: str, column: str, values):
        """Add a transient label column for one calculation.

        Registers the column as a dimension so filters can name it, then clears `_daily` and
        `_unique` on the way out — including when the block raises — so the label cannot leak
        into a later total.
        """
        import contextlib

        @contextlib.contextmanager
        def cm():
            dims = self.model.setdefault("dimensions", {})
            prev = dims.get(column)
            dims[column] = {"column": column, "label": column}
            try:
                with self.sources.overlay_column(source, column, values):
                    yield self
            finally:
                if prev is None:
                    dims.pop(column, None)
                else:
                    dims[column] = prev
                self._daily.clear()
                self._unique.clear()
        return cm()

    def days_in(self, w: tuple) -> int:
        n = (w[1] - w[0]).days + 1
        return n - sum(1 for d in self.exclude_days if w[0] <= d <= w[1])

    def total(self, metric: str, w: tuple, filters=None, copies=None) -> float:
        """`copies`: 'each' counts every row, 'once' counts exact copies once; None follows the user's answer."""
        m = self.metrics[metric]
        if m.get("kind") == "ratio":
            n = self.total(m["numerator"], w, filters, copies)
            d = self.total(m["denominator"], w, filters, copies)
            return n / d if d else float("nan")
        v = float(self._measure(m["measure"], w, None, filters, copies))
        return v / max(self.days_in(w), 1) if self.per_day else v

    def rows(self, source: str, w: tuple, by=None, filters=None) -> "dict | float":
        """Row counts of a source in a window (for sample sizes and data-quality checks); never scaled per day."""
        spec = self.sources.specs[source]
        date = (spec.get("date_columns") or [None])[0]
        df = self.sources.frame(source)
        return aggregate(df, "count", None, date, w, list(by or []), filters or {}, source=source)

    def group_size(self, measure: str, w: tuple, by=None, filters=None) -> tuple:
        """(size per group, unit) behind a measure in a window: how many of the things it is about, not how many rows.

        The unit is, in order: the measure's own counted column; else the finest counted column of another measure on
        the same source (an orders measure over an order-lines table); else the source's declared key; else 'rows'.
        Same window, filters, blank handling and excluded days as the measure itself."""
        import pandas as pd
        m = self.measures[measure]
        col_to_dim = {self.column(measure, k): k for k in (filters or {})}
        col_to_dim.update({self.column(measure, k): k for k in (self.run_exclude or {})})
        col_to_dim.update({self.column(measure, x): x for x in (by or [])})
        needed = [self.column(measure, k) for k in list(filters or {}) + list(self.run_exclude or {}) + list(by or [])]
        resolved = self._resolve_source_frame(m["source"], needed, col_to_dim)
        d, _used = resolved
        d = d[(d[m["date"]] >= pd.Timestamp(w[0])) & (d[m["date"]] <= pd.Timestamp(w[1]))]
        if m.get("where_filled"):
            d = d[d[m["where_filled"]].notna()]
        if self.exclude_days:
            d = d[~d[m["date"]].isin([pd.Timestamp(x) for x in self.exclude_days])]
        for k, v in (filters or {}).items():
            col = self.column(measure, k)
            if col not in d.columns:
                raise FilterColumnMissing(col, m["source"], dimension=k)
            vals = _coerce_to_series(d[col], _as_filter_values(v))
            d = d[d[col].isin(vals)]
        for k, v in (self.run_exclude or {}).items():
            col = self.column(measure, k)
            if col not in d.columns:
                raise FilterColumnMissing(col, m["source"], dimension=k)
            vals = _coerce_to_series(d[col], _as_filter_values(v))
            d = d[~d[col].isin(vals)]
        cols = [self.column(measure, x) for x in (by or [])]
        unit = self._count_unit(m)
        if unit is None:
            return (d.groupby(cols).size().astype(float) if cols else float(len(d))), "rows"
        if cols:
            return d.drop_duplicates([*unit, *cols]).groupby(cols).size().astype(float), "+".join(unit)
        return float(len(d.drop_duplicates(unit))), "+".join(unit)

    def _count_unit(self, m: dict):
        """Columns whose distinct values a group's size counts, or None for plain rows."""
        if m["agg"] == "count_distinct":
            return [m["column"]]
        frame = self.sources.frame(m["source"])
        cands = [x["column"] for x in self.measures.values()
                 if x["source"] == m["source"] and x["agg"] == "count_distinct" and x["column"] in frame.columns]
        key = self.sources.specs[m["source"]].get("key")
        key = [key] if isinstance(key, str) else list(key or [])
        if len(key) == 1 and key[0] in frame.columns:
            cands.append(key[0])
        if cands:
            return [max(dict.fromkeys(cands), key=lambda c: frame[c].nunique())]
        return key if key and all(k in frame.columns for k in key) else None

    def source_of(self, metric: str) -> tuple:
        """(source name, date column) of a metric's first measure."""
        m = self.measures[self.metric_measures(metric)[0]]
        return m["source"], m["date"]

    def data_range(self, metric: str) -> tuple:
        src, date = self.source_of(metric)
        d = self.sources.frame(src)[date]
        return d.min().date(), d.max().date()

    def segments(self, metric: str, dim: str, base: tuple, cur: tuple, filters=None) -> dict:
        """Data shape the operators expect. Base metric: {value: (b, c)}; ratio: {value: (nb, db, nc, dc)}."""
        m = self.metrics[metric]
        if m.get("kind") == "ratio":
            num, den = m["numerator"], m["denominator"]
            parts = [self._grouped(num, dim, base, filters), self._grouped(den, dim, base, filters),
                     self._grouped(num, dim, cur, filters), self._grouped(den, dim, cur, filters)]
            keys = sorted(set().union(*[p.keys() for p in parts]), key=str)
            return {k: tuple(p.get(k, 0.0) for p in parts) for k in keys}
        b = self._grouped(metric, dim, base, filters)
        c = self._grouped(metric, dim, cur, filters)
        return {k: (b.get(k, 0.0), c.get(k, 0.0)) for k in sorted(set(b) | set(c), key=str)}

    def _grouped(self, metric, dim, w, filters):
        """dim may be a list: the keys are then the values joined with ' / ' (one cell per combination)."""
        dims = list(dim) if isinstance(dim, (list, tuple)) else [dim]
        s = self._measure(self.metrics[metric]["measure"], w, dims, filters)
        k = max(self.days_in(w), 1) if self.per_day else 1
        key = (lambda x: " / ".join(map(str, x)) if isinstance(x, tuple) else str(x))
        return {key(i): float(v) / k for i, v in s.items()}

    def series(self, metric: str, start, end, freq_days: int = 7, filters=None) -> list:
        """Consecutive non-overlapping windows ending at `end`, oldest first: [(window, value)]."""
        out = []
        b = end
        while b - dt.timedelta(days=freq_days - 1) >= start:
            a = b - dt.timedelta(days=freq_days - 1)
            out.append(((a, b), self.total(metric, (a, b), filters)))
            b = a - dt.timedelta(days=1)
        return list(reversed(out))
