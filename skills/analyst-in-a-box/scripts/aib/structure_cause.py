"""Report-side: a derived dimension built from the analysed metric is structure, not a cause.

Reads only Workspace (metrics, measures, sources.specs[*].derive_columns). Follows each
entry's `columns` list (and ignores extra keys such as bands' `edges` / `labels`).

Exception (data-driven): for some ops, certain column *positions* are grouping keys, not
value sources — skip those indices when tracing. No column-name special cases.
"""

from __future__ import annotations

NOTE_ZH = "这是结构，不是原因。"
NOTE_EN = "This is structure, not a cause."

# Per-op indices in `columns` that are grouping keys (not value sources to follow).
# by_key: columns[0] is the key (e.g. order id); columns[1] if present is the value.
KEY_COLUMN_INDEX: dict[str, frozenset[int]] = {
    "by_key": frozenset({0}),
}


def note(lang: str) -> str:
    return NOTE_ZH if lang == "zh" else NOTE_EN


def _value_columns(entry: dict) -> list[str]:
    """Columns to follow for tracing: skip key positions for the entry's op."""
    cols = list(entry.get("columns") or [])
    skip = KEY_COLUMN_INDEX.get(str(entry.get("op") or ""), frozenset())
    return [str(c) for i, c in enumerate(cols) if i not in skip]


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


def metric_value_columns(ws, metric: str) -> set[str]:
    """Columns the metric aggregates or counts.

    For kind=ratio, recurse into numerator and denominator. For each measure, only the
    aggregated / counted `column` counts. Columns used only in a measure's filters
    (including `where_filled`) do not count.
    """
    cols: set[str] = set()
    measures = ws.measures or {}
    for name in _metric_measures(ws, metric):
        sp = measures.get(name) or {}
        col = sp.get("column")
        if col:
            cols.add(col)
    return cols


def _derive_by_name(ws) -> dict[str, dict]:
    """Map derived column name → the derive entry (later specs win on duplicate names)."""
    out: dict[str, dict] = {}
    specs = getattr(getattr(ws, "sources", None), "specs", None) or {}
    for src in specs.values():
        if not isinstance(src, dict):
            continue
        for entry in src.get("derive_columns") or []:
            if not isinstance(entry, dict):
                continue
            name = entry.get("name")
            cols = entry.get("columns")
            if not name or not isinstance(cols, (list, tuple)):
                continue
            out[str(name)] = entry
    return out


def _raw_columns(name: str, derive: dict[str, dict], seen: set[str] | None = None) -> set[str]:
    """Follow derive_columns chains to raw columns via value-source `columns` only.

    Key positions (see KEY_COLUMN_INDEX) are skipped. A by_key row-count with only the
    key column therefore contributes no value columns.
    """
    seen = seen or set()
    if name in seen:
        return set()
    seen.add(name)
    if name not in derive:
        return {name}
    out: set[str] = set()
    for col in _value_columns(derive[name]):
        if col in derive:
            out |= _raw_columns(col, derive, seen)
        else:
            out.add(col)
    return out


def dimension_field_column(ws, dimension: str) -> str:
    """The column this dimension cuts on: model `column` if present, else the dimension key."""
    meta = (ws.dimensions or {}).get(dimension) or {}
    if isinstance(meta, dict) and "column" in meta and meta["column"] is not None and meta["column"] != "":
        return str(meta["column"])
    return str(dimension)


def dimension_comes_from_metric(ws, metric: str, dimension: str) -> bool:
    """True iff the dimension's field column is a derive_columns `name` whose chain hits the metric."""
    if not dimension or not metric:
        return False
    derive = _derive_by_name(ws)
    if not derive:
        return False
    # Use the dimension's `column` when set; fall back to the key only when `column` is absent.
    start = dimension_field_column(ws, dimension)
    if start not in derive:
        return False
    raw = _raw_columns(start, derive)
    return bool(raw & metric_value_columns(ws, metric))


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
