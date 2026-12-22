"""Report-side: a derived dimension built from the analysed metric is structure, not a cause.

Reads only Workspace (metrics, measures, sources.specs[*].derive_columns). Follows each
entry's `columns` list (and ignores extra keys such as bands' `edges` / `labels`).

Dependencies are `(source, column)` pairs, not bare column names: two tables may share a
column name, and a `from_detail` value column is read on the detail source.

Exception (data-driven): for some ops, certain column *positions* are grouping keys, not
value sources — skip those indices when tracing. No column-name special cases.
"""

from __future__ import annotations

NOTE_ZH = "这是结构，不是原因。"
NOTE_EN = "This is structure, not a cause."

# Per-op indices in `columns` that are grouping keys (not value sources to follow).
# by_key / from_detail: columns[0] is the key; columns[1] if present is the value.
KEY_COLUMN_INDEX: dict[str, frozenset[int]] = {
    "by_key": frozenset({0}),
    "from_detail": frozenset({0}),
}

_SAME_SOURCE_OPS = frozenset({"add", "sub", "mul", "div", "bands", "by_key"})


def note(lang: str) -> str:
    return NOTE_ZH if lang == "zh" else NOTE_EN


def _specs(ws) -> dict:
    specs = getattr(getattr(ws, "sources", None), "specs", None) or {}
    return specs if isinstance(specs, dict) else {}


def _source_names_for(ws, source: str) -> list[str]:
    """The source itself, then a join/view base when the derive list lives there."""
    names = [str(source)] if source else []
    spec = _specs(ws).get(source) if source else None
    if isinstance(spec, dict):
        base = spec.get("base")
        if base and str(base) not in names:
            names.append(str(base))
    return names


def _derive_index(ws) -> dict[tuple[str, str], dict]:
    """Map (source, derived name) → the derive entry."""
    out: dict[tuple[str, str], dict] = {}
    for src_name, src in _specs(ws).items():
        if not isinstance(src, dict):
            continue
        for entry in src.get("derive_columns") or []:
            if not isinstance(entry, dict):
                continue
            name = entry.get("name")
            cols = entry.get("columns")
            if not name or not isinstance(cols, (list, tuple)):
                continue
            out[(str(src_name), str(name))] = entry
    return out


def _lookup_derive(ws, index: dict[tuple[str, str], dict], source: str, name: str) -> tuple[str, dict] | None:
    for src in _source_names_for(ws, source):
        entry = index.get((src, name))
        if entry is not None:
            return src, entry
    return None


def _metric_measures(ws, metric: str) -> list[str]:
    """Leaf measure names under a metric (ratio → numerator/denominator metrics, recursively)."""
    m = (ws.metrics or {}).get(metric) or {}
    if m.get("kind") == "ratio":
        out: list[str] = []
        for side in ("numerator", "denominator"):
            child = m.get(side)
            if child:
                out.extend(_metric_measures(ws, child))
        return out
    name = m.get("measure")
    return [name] if name else []


def metric_value_columns(ws, metric: str) -> set[tuple[str, str]]:
    """`(source, column)` pairs the metric aggregates or counts.

    For kind=ratio, recurse into numerator and denominator. For each measure, only the
    aggregated / counted `column` counts. Columns used only in a measure's filters
    (including `where_filled`) do not count.
    """
    cols: set[tuple[str, str]] = set()
    measures = ws.measures or {}
    for name in _metric_measures(ws, metric):
        sp = measures.get(name) or {}
        col = sp.get("column")
        src = sp.get("source")
        if col and src:
            cols.add((str(src), str(col)))
            for alias in _source_names_for(ws, str(src)):
                cols.add((alias, str(col)))
        elif col:
            cols.add(("", str(col)))
    return cols


def _raw_pairs(ws, source: str, name: str, index: dict[tuple[str, str], dict],
               seen: set[tuple[str, str]] | None = None) -> set[tuple[str, str]]:
    """Follow derive_columns chains to raw `(source, column)` pairs.

    Key positions (see KEY_COLUMN_INDEX) are skipped. A by_key / from_detail row-count
    with only the key column therefore contributes no value columns.
    """
    seen = seen if seen is not None else set()
    found = _lookup_derive(ws, index, source, name)
    if found is None:
        return {(str(source), str(name))} if source else set()
    src, entry = found
    key = (src, str(name))
    if key in seen:
        return set()
    seen.add(key)
    op = str(entry.get("op") or "")
    cols = [str(c) for c in (entry.get("columns") or [])]
    skip = KEY_COLUMN_INDEX.get(op, frozenset())
    out: set[tuple[str, str]] = set()
    if op == "from_detail":
        detail = str(entry.get("source") or "")
        for i, col in enumerate(cols):
            if i in skip:
                continue
            target = detail or src
            out |= _raw_pairs(ws, target, col, index, seen)
        return out
    if op and op not in _SAME_SOURCE_OPS:
        # Unknown op: follow every non-key column on this source rather than guessing names.
        pass
    for i, col in enumerate(cols):
        if i in skip:
            continue
        out |= _raw_pairs(ws, src, col, index, seen)
    return out


def dimension_field_column(ws, dimension: str) -> str:
    """The column this dimension cuts on: model `column` if present, else the dimension key."""
    meta = (ws.dimensions or {}).get(dimension) or {}
    if isinstance(meta, dict) and "column" in meta and meta["column"] is not None and meta["column"] != "":
        return str(meta["column"])
    return str(dimension)


def _trace_starts(ws, metric: str, start: str, index: dict[tuple[str, str], dict]) -> list[str]:
    """Sources on which to start tracing this derived column."""
    starts: list[str] = []
    measures = ws.measures or {}
    for name in _metric_measures(ws, metric):
        src = (measures.get(name) or {}).get("source")
        if src:
            starts.extend(_source_names_for(ws, str(src)))
    for src, nm in index:
        if nm == start:
            starts.append(src)
    # Keep order, drop duplicates.
    out, seen = [], set()
    for src in starts:
        if src not in seen:
            seen.add(src)
            out.append(src)
    return out


def dimension_comes_from_metric(ws, metric: str, dimension: str) -> bool:
    """True iff the dimension's field column is derived and its chain hits the metric's `(source, column)`."""
    if not dimension or not metric:
        return False
    index = _derive_index(ws)
    if not index:
        return False
    start = dimension_field_column(ws, dimension)
    derived_here = any(nm == start for _, nm in index)
    if not derived_here:
        return False
    metric_cols = metric_value_columns(ws, metric)
    if not metric_cols:
        return False
    for src in _trace_starts(ws, metric, start, index):
        raw = _raw_pairs(ws, src, start, index)
        if raw & metric_cols:
            return True
        # A join measure may name the join source while the leaf column lives on the base,
        # or the reverse: compare column on any alias of the metric source as well.
        for m_src, m_col in list(metric_cols):
            aliases = set(_source_names_for(ws, m_src))
            if any(col == m_col and src_name in aliases for src_name, col in raw):
                return True
    return False


def structure_dimensions(ws, s: dict) -> set[str]:
    """Derived dimensions in this run that come from the analysed metric."""
    metric = s.get("metric")
    if not metric:
        return set()
    dims: set[str] = set()
    for cut in s.get("cuts") or []:
        d = cut.get("dimension")
        if d and dimension_comes_from_metric(ws, metric, d):
            dims.add(d)
    main = (s.get("narrative") or {}).get("main") or {}
    d = main.get("dimension")
    if d and dimension_comes_from_metric(ws, metric, d):
        dims.add(d)
    return dims


def with_note(text: str, lang: str) -> str:
    """Append the structure note once if it is not already present.

    zh: no space before the note. en: exactly one space before the note.
    """
    n = note(lang)
    if not text:
        return n
    if n in text:
        return text
    if lang == "zh":
        if text[-1] in "。．.!？?，：、":
            return f"{text}{n}"
        return f"{text}。{n}"
    # English: always one space before the note.
    if text[-1] in ".!?,:;":
        return f"{text} {n}"
    return f"{text}. {n}"


class NoteOnce:
    """Append the structure note at most once per report (md or HTML page)."""

    def __init__(self, lang: str):
        self.lang = lang
        self.done = False

    def apply(self, text: str, hit: bool) -> str:
        if not hit or self.done:
            return text
        self.done = True
        return with_note(text, self.lang)
