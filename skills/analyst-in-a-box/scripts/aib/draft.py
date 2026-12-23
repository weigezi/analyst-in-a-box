"""First use: read a table, draft a workspace, and let the caller say what every column is.

Nothing here decides what a column means. The draft lists what can be counted about each column (raw type, filled and
empty cells, distinct values, smallest and largest value, a few samples); every role, label and unit in the workspace is
the caller's own answer, kept as written.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import pandas as pd
import yaml

from . import defaults
from .sources import LOADERS, MISSING_TEXT, to_dates


# Holiday calendar: one row per day. Written into project.yaml external specs; sources.frame copies start → end.
CALENDAR_SINGLE_DAY_KEY = "single_day"

CALENDAR_SINGLE_DAY_PROBLEM = {
    "zh": "「{table}」只有一列日期「{column}」，按起止同一天读取（每行是一天，不合并多行）。",
    "en": "Table \"{table}\" has only one date column \"{column}\"; treating each row as a single day "
          "(start = end, rows not merged).",
}

CALENDAR_DUP_DROPPED_PROBLEM = {
    "zh": "「{table}」有 {n} 行与另一行同名且起止日期完全相同，已去重只计一次。",
    "en": "Table \"{table}\": dropped {n} exact duplicate row(s) with the same name and start/end dates "
          "(counted once).",
}

CALENDAR_EMPTY_NAME_PROBLEM = {
    "zh": "「{table}」有 {n} 行节假日名称为空，已保留为空字符串（不会读成 nan）。",
    "en": "Table \"{table}\": {n} row(s) had an empty holiday name; kept as an empty string "
          "(not the text 'nan').",
}


def calendar_name_value(value) -> str:
    """Holiday name for one cell: empty/missing → \"\", never the literal string 'nan'."""
    if value is None or (isinstance(value, float) and pd.isna(value)) or pd.isna(value):
        return ""
    text = str(value).strip()
    if not text or text.lower() == "nan":
        return ""
    return text


def inspect_calendar_rows(df: pd.DataFrame, name_col: str, start_col: str, end_col: str) -> dict:
    """Read name/start/end once before writing the calendar. Returns counts and whether any start is after end."""
    names = df[name_col].map(calendar_name_value) if name_col in df.columns else pd.Series([""] * len(df))
    starts = pd.to_datetime(df[start_col], errors="coerce")
    ends = pd.to_datetime(df[end_col], errors="coerce")
    start_after_end = bool((starts.notna() & ends.notna() & (starts > ends)).any())
    empty_names = int((names == "").sum())
    keyed = pd.DataFrame({
        "name": names,
        "start": starts.dt.strftime("%Y-%m-%d"),
        "end": ends.dt.strftime("%Y-%m-%d"),
    })
    dropped_duplicates = int(len(keyed) - len(keyed.drop_duplicates()))
    return {
        "start_after_end": start_after_end,
        "empty_names": empty_names,
        "dropped_duplicates": dropped_duplicates,
    }


# Readable names for columns. These are names, not meanings: what a column *means* is still asked as a question
# (role:<column>) and never taken from its name. A token missing from the table stays as it is, and the person
# answering can override any name with an answer "name:<column>" (a string, or {"zh": ..., "en": ...}).
TOKEN_ZH = {
    "id": "编号", "order": "订单", "date": "日期", "time": "时间", "datetime": "时间", "day": "日期", "week": "周",
    "month": "月份", "year": "年份", "customer": "客户", "client": "客户", "country": "国家", "region": "大区",
    "province": "省份", "city": "城市", "store": "门店", "shop": "门店", "group": "分组", "status": "状态",
    "market": "市场", "revenue": "营收", "gmv": "成交额", "amount": "金额", "value": "金额", "items": "件数",
    "lines": "行数", "invoice": "发票", "quantity": "数量", "qty": "数量", "price": "单价", "unit": "单价",
    "sku": "商品编号", "product": "商品", "channel": "渠道", "category": "品类", "type": "类型", "name": "名称",
    "delivery": "配送方式", "shipping": "配送", "promotion": "活动", "campaign": "活动", "start": "开始",
    "end": "结束", "weather": "天气", "rainfall": "降雨量", "rain": "降雨", "mm": "毫米", "visits": "访问量",
    "visit": "访问量", "traffic": "流量", "sessions": "会话数", "profit": "毛利", "margin": "毛利率",
    "cost": "成本", "gross": "毛利", "net": "净", "total": "合计", "average": "平均", "avg": "平均", "discount": "折扣", "refund": "退款", "return": "退货", "supplier": "供应商", "brand": "品牌",
    "spend": "花费", "clicks": "点击", "click": "点击", "impressions": "曝光", "conversion": "转化",
    "user": "用户", "member": "会员", "subscription": "订阅", "plan": "套餐", "list": "标价", "label": "名称",
    "zh": "中文", "en": "英文", "reason": "原因", "change": "变动", "sales": "销售额", "note": "备注",
}
UNITS = {"mm": "毫米", "pct": "%", "kg": "千克", "g": "克", "km": "公里"}
ACRONYMS = {"id": "ID", "sku": "SKU", "gmv": "GMV", "qty": "Qty", "mm": "mm", "url": "URL", "kpi": "KPI"}


COMPOUND = {
    "list_price": {"zh": "标价", "en": "List price"}, "unit_price": {"zh": "单价", "en": "Unit price"},
    "label_zh": {"zh": "名称（中文）", "en": "Name (Chinese)"}, "label_en": {"zh": "名称（英文）", "en": "Name (English)"},
}


def readable(column):
    """{"zh": ..., "en": ...} from the column's own tokens; not a statement about what the column means."""
    if str(column).lower() in COMPOUND:
        return dict(COMPOUND[str(column).lower()])
    tokens = [t for t in re.split(r"[_\-\s]+", str(column)) if t]
    parts, prev = [], None
    for i, t in enumerate(tokens):
        word = TOKEN_ZH.get(t.lower(), t)
        if t.lower() in UNITS and i:
            word = f"（{word}）"
        if word != prev:                      # "unit_price" must not read "单价单价"
            parts.append(word)
            prev = word
    en = " ".join(ACRONYMS.get(t.lower(), t[:1].upper() + t[1:].lower()) for t in tokens)
    return {"zh": "".join(parts) or str(column), "en": en or str(column)}


def _extreme(s: pd.Series, which: str):
    """Smallest or largest filled value as plain JSON, or None when the column cannot be ordered (mixed types) or is empty."""
    v = s.dropna()
    if v.empty:
        return None
    try:
        x = v.min() if which == "min" else v.max()
    except TypeError:
        return None
    if hasattr(x, "item"):
        x = x.item()
    return x if isinstance(x, (int, float, str, bool)) else str(x)


def profile(df: pd.DataFrame) -> dict:
    """What can be counted about a table: rows, rows that are an exact copy of an earlier one, and for every column its
    name, raw type, filled and empty cells, distinct values, smallest and largest value, and up to five sample values."""
    cols = []
    for col in df.columns:
        s = df[col]
        cols.append({"name": col, "raw_dtype": str(s.dtype), "non_null_count": int(s.notna().sum()),
                     "null_count": int(s.isna().sum()), "distinct_count": int(s.nunique(dropna=True)),
                     "min": _extreme(s, "min"), "max": _extreme(s, "max"),
                     "sample_values": [str(x) for x in s.dropna().unique()[:5]]})
    return {"rows": int(len(df)), "duplicate_rows": int(df.duplicated().sum()), "columns": cols}


def is_constant(s: pd.Series) -> bool:
    """Exactly one distinct non-null value, on at least two filled rows. Arithmetic, not a judgement: such a column splits
    nothing, and every other column trivially "belongs to" it."""
    return int(s.notna().sum()) >= 2 and int(s.nunique(dropna=True)) == 1


def constant_columns(df: pd.DataFrame, table: str) -> list[dict]:
    """Evidence: the constant columns of a table, with their one value and how many rows hold it."""
    out = []
    for c in df.columns:
        if is_constant(df[c]):
            v = df[c].dropna().iloc[0]
            out.append({"table": table, "column": c, "value": v.item() if hasattr(v, "item") else v, "rows": int(df[c].notna().sum())})
    return out


def belongs_to_candidates(df: pd.DataFrame, cols: list[str]) -> list[dict]:
    """child -> parent when every child value sits under exactly one parent value and the parent is coarser.
    A constant column is neither: it has no groups to belong to or to hold (see is_constant)."""
    out = []
    cols = [c for c in cols if not is_constant(df[c])]
    for c in cols:
        for p in cols:
            if c == p:
                continue
            pairs = df[[c, p]].dropna().drop_duplicates()
            if len(pairs) and pairs[c].is_unique and pairs[p].nunique() < pairs[c].nunique():
                out.append({"child": c, "parent": p, "pairs": int(len(pairs))})
    return out


def questions(prof: dict, fds: list[dict], lang: str = "zh", quiet: list[dict] | None = None) -> list[dict]:
    """The questions a caller answers before confirm. Every column of the table is offered for each of them; none is
    pre-selected or ordered by what it looks like. A measure is a column the caller answers role:<column> for."""
    zh = lang == "zh"
    cols = [c["name"] for c in prof["columns"]]
    options = [{"value": c, "label": readable(c)[lang]} for c in cols]
    qs = [{"id": "date_column", "ask": "按哪一列的日期统计？" if zh else "Which date column should the numbers be counted by?",
           "options": options},
          {"id": "order_id", "ask": "哪一列是一笔订单（或一笔交易、一个订阅）的编号？没有就选 none。" if zh else
           "Which column identifies one order (or one transaction, one subscription)? none if there is not one.",
           "options": [*options, "none"]},
          {"id": "north_star", "ask": "你最关心哪一个数？答案是你在 role:<列名> 里选过的列。" if zh else
           "Which number matters most to you? The answer is a column you gave a role:<column> answer for.",
           "options": cols},
          {"id": "dimensions", "multi": True,
           "ask": "哪些列可以用来切分看（渠道、地区、品类这类）？" if zh else "Which columns can the numbers be cut by (channel, region, category and the like)?",
           "options": cols}]
    for f in fds:
        qs.append({"id": f"belongs:{f['child']}>{f['parent']}",
                   "ask": (f"数据里每个「{f['child']}」只出现在一个「{f['parent']}」下面。它是不是属于那个「{f['parent']}」？" if zh else
                           f"Every \"{f['child']}\" appears under exactly one \"{f['parent']}\". Does it belong to that \"{f['parent']}\"?"),
                   "options": ["yes", "no"]})
    if quiet:
        names = {"zh": ["周一", "周二", "周三", "周四", "周五", "周六", "周日"],
                 "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]}[lang]
        ev = "，".join(f"{names[q['weekday']]} {q['empty_weeks']}/{q['weeks']} 周没有记录" for q in quiet) if zh else \
            "; ".join(f"{names[q['weekday']]}: no rows in {q['empty_weeks']} of {q['weeks']} weeks" for q in quiet)
        qs.append({"id": "closed_weekdays", "multi": True,
                   "ask": (f"这几天几乎从来没有记录（{ev}）。是不营业吗？勾上的那几天，缺数据不算问题。" if zh else
                           f"These days almost never have rows ({ev}). Is the business closed then? "
                           "Days you tick are not reported as missing data."),
                   "options": [{"value": q["weekday"], "label": names[q["weekday"]]} for q in quiet]})
    qs.append({"id": "single_point_share",
               "ask": "一刀切下去，第一名占全部变动多少才算「单点」、值得往下钻？" if zh else
                      "After a cut, what share of all movement must the top segment carry to count as a single point worth drilling into?",
               "options": [0.5, 0.6, 0.7, "own value", "unknown"]})
    return qs


def quiet_weekdays(df: pd.DataFrame, date_col: str, min_share: float = 0.9) -> list[dict]:
    """Weekdays with no rows in at least `min_share` of the weeks the data covers (evidence for a closing day).
    The 0.9 only decides whether to ask; the answer is the user's."""
    d = to_dates(df[date_col]).dropna().dt.normalize()
    if d.empty:
        return []
    full = pd.date_range(d.min(), d.max(), freq="D")
    seen = set(d.unique())
    out = []
    for wd in range(7):
        days = [x for x in full if x.weekday() == wd]
        empty = sum(1 for x in days if x not in seen)
        if days and empty / len(days) >= min_share:
            out.append({"weekday": wd, "weeks": len(days), "empty_weeks": empty})
    return out


def load_table(path: Path, sheet=None) -> tuple[pd.DataFrame, dict]:
    suffix = "".join(path.suffixes).lower()
    if suffix.endswith((".xlsx", ".xls")):
        spec = {"type": "excel", "path": path.name, **({"sheet": sheet} if sheet is not None else {})}
    elif suffix.endswith((".db", ".sqlite", ".sqlite3")):
        raise ValueError("for SQLite or DuckDB, write project.yaml by hand with a table or query (see the format reference)")
    else:
        spec = {"type": "csv", "path": path.name}
    return LOADERS[spec["type"]](spec, path.parent), spec


def init(data_path, workspace, lang: str = "zh") -> dict:
    """Profile the data and write draft.json with the questions. Nothing is decided yet."""
    data_path, ws = Path(data_path).resolve(), Path(workspace)
    ws.mkdir(parents=True, exist_ok=True)
    df, spec = load_table(data_path)
    prof = profile(df)
    draft = {"data": str(data_path), "source": spec, "language": lang, "rows": len(df), "profile": prof,
             "questions": questions(prof, [], lang)}
    (ws / "draft.json").write_text(json.dumps(draft, ensure_ascii=False, indent=1), encoding="utf-8")
    return draft


def closed_block(answers: dict, quiet: list, said: dict, today: str) -> dict | None:
    """project.yaml 'quality' block from the closed_weekdays answer, or None."""
    closed = answers.get("closed_weekdays") or []
    if isinstance(closed, dict):
        # {"days": [5], "basis": "inferred_from_data", "note": "..."}: the person answering did not know the opening
        # days and chose them from the evidence the question showed. Recorded as an inference, waiting to be confirmed.
        days, basis, note = closed.get("days") or [], closed.get("basis"), closed.get("note", "")
    else:
        days, basis, note = closed, None, ""
    if not days:
        return None
    evidence = {q["weekday"]: q for q in quiet}
    src = ({"kind": "data", "date": today, "note": note or "inferred from rows: " + ", ".join(
                f"weekday {d}: {evidence[d]['empty_weeks']}/{evidence[d]['weeks']} weeks empty" for d in days if d in evidence)}
           if basis == "inferred_from_data" else {**said, "note": "answer to the closed_weekdays question"})
    return {"closed_weekdays": sorted(int(x) for x in days), "source": src,
            "status": "proposed" if basis == "inferred_from_data" else "confirmed",
            "evidence": [evidence[d] for d in sorted(int(x) for x in days) if d in evidence]}


def proposed_priorities(measures: dict, metrics: dict, dims: list, said: dict) -> dict:
    """The user's dimension selection, per metric, keeping only the dimensions that metric's data can be cut by."""
    def cut_by(m):
        x = metrics[m]
        parts = [x["numerator"], x["denominator"]] if x.get("kind") == "ratio" else [m]
        sets = [set(measures[metrics[p]["measure"]].get("dimensions", [])) for p in parts]
        return set.intersection(*sets) if sets else set()
    out = {}
    for m in metrics:
        order = [d for d in dims if d in cut_by(m)]
        if order:
            out[m] = {"order": order, "mode": "drill", "source": {**said, "note": "order of the user's selection; not yet a priority, "
                                                                  "so every layer is chosen by score until the user confirms one"},
                      "status": "proposed"}
    return out


def _as_name(v):
    if isinstance(v, dict):
        return {"zh": v.get("zh") or v.get("en"), "en": v.get("en") or v.get("zh")}
    return {"zh": v, "en": v}


# --------------------------------------------------------------------------- conversion denominator (visits role)


def name_map(columns, answers: dict) -> dict:
    """Readable name per column: the answer "name:<column>" if given, else the one read from the column name."""
    out = {}
    for c in columns:
        given = answers.get(f"name:{c}")
        out[c] = _as_name(given) if given else readable(c)
    return out


def _metric_conflict_cols(specs: list) -> set[str]:
    """Column names chosen as non-skip metrics on more than one source table."""
    sources_by_col: dict[str, set[str]] = {}
    for sp in specs:
        if sp.get("role") == "skip":
            continue
        sources_by_col.setdefault(sp["column"], set()).add(sp["source"])
    return {col for col, sources in sources_by_col.items() if len(sources) > 1}


def _conflict_metric_label(col: str, source: str, names: dict | None):
    """Label from the column's known name plus the table name — no role-based business guess."""
    base = (names or {}).get(col) or _as_name(col)
    return {"en": f"{base['en']} ({source})", "zh": f"{base['zh']}（{source}）"}


def build_metrics(specs: list, id_spec: dict | None, said: dict, names: dict | None = None,
                  conflicts_out: list | None = None, main_source: str | None = None):
    """Measures and metrics from the columns the caller named, exactly as named. Returns (measures, metrics).

    specs: [{column, source, date, dimensions[, role, unit, label, agg, count, columns]}]. role and unit are kept as written
    when given and left out when not; nothing is read off them. agg is the aggregation word the caller gave (sum when none);
    count, when given, counts distinct values of count['column'] (or the rows when it is None) instead of adding up.
    id_spec: the column that identifies one order, if any: it becomes one distinct count, id_count.
    No ratio, identity or formula is added: a ratio is a metric the caller writes.

    conflicts_out: when given, cleared and filled with one dict per column name chosen on more than one source:
      {column, entries: [{source, metric_id, label}, ...], main_source} — both are kept, never one over the other.
    """
    measures, metrics = {}, {}
    nm = lambda c: (names or {}).get(c) or _as_name(c)  # noqa: E731
    conflict_cols = _metric_conflict_cols(specs)
    conflict_entries: dict[str, list] = {c: [] for c in conflict_cols}
    for sp in specs:
        col = sp["column"]
        source = sp["source"]
        if col in conflict_cols:
            metric_id = f"{source}__{col}"
            measure_key = f"m_{metric_id}"
            label = sp.get("label") or _conflict_metric_label(col, source, names)
        else:
            metric_id = col
            measure_key = f"m_{col}"
            label = sp.get("label") or nm(col)
        m = {"label": nm(col), "source": source, "agg": sp.get("agg") or "sum", "column": col, "date": sp["date"],
             "dimensions": list(sp["dimensions"])}
        if sp.get("count"):
            by = sp["count"].get("column")
            m = {**{k: v for k, v in m.items() if k != "column"}, "agg": "count_distinct" if by else "count",
                 **({"column": by, "additive_over": list(sp["dimensions"])} if by else {})}
        if sp.get("columns"):
            m["columns"] = dict(sp["columns"])
        measures[measure_key] = m
        metric = {"label": label, "measure": measure_key, "source": said, "status": "confirmed"}
        if sp.get("role") is not None:
            metric["role"] = sp["role"]
        if sp.get("unit") is not None:
            metric["unit"] = sp["unit"]
        metrics[metric_id] = metric
        if col in conflict_cols:
            conflict_entries[col].append({"source": source, "metric_id": metric_id, "label": label})
    if conflicts_out is not None:
        conflicts_out.clear()
        for col, entries in conflict_entries.items():
            if len({e["source"] for e in entries}) > 1:
                conflicts_out.append({"column": col, "entries": entries, "main_source": main_source})
    if id_spec:
        d = list(id_spec["dimensions"])
        rows_only = bool(id_spec.get("rows_only"))
        measures["m_count"] = ({"source": id_spec["source"], "agg": "count", "date": id_spec["date"], "dimensions": d}
                               if rows_only else
                               {"source": id_spec["source"], "agg": "count_distinct", "column": id_spec["column"],
                                "date": id_spec["date"], "dimensions": d, "additive_over": d})
        label = {"en": "Rows", "zh": "行数"} if rows_only else \
            {"en": f"Distinct {nm(id_spec['column'])['en']}", "zh": f"不重复的{nm(id_spec['column'])['zh']}"}
        metrics["id_count"] = {"label": label, "measure": "m_count", "unit": "count", "source": said, "status": "confirmed"}
    return measures, metrics


class _NoAliasDumper(yaml.SafeDumper):
    """YAML dumper that never emits anchors/aliases."""
    def ignore_aliases(self, data):
        return True


def _dump(p: Path, data):
    p.write_text(yaml.dump(data, Dumper=_NoAliasDumper, allow_unicode=True, sort_keys=False, width=120), encoding="utf-8")


def _additive_dims(df, id_col, dims):
    """Distinct ids add up across a dimension only if each id has one value on it."""
    if not id_col:
        return list(dims)
    return [d for d in dims if df.groupby(id_col)[d].nunique().max() <= 1]


def confirm(workspace, answers: dict, today: dt.date | None = None) -> dict:
    """Turn the caller's answers into project.yaml, model.yaml, rules.yaml and world.yaml. Only a missing date_column
    stops it, and the message names it. A column becomes a measure when it has a role:<column> answer."""
    ws = Path(workspace)
    draft = json.loads((ws / "draft.json").read_text(encoding="utf-8"))
    lang = draft["language"]
    today = (today or dt.date.today()).isoformat()
    said = {"kind": "user", "date": today}
    df, _ = load_table(Path(draft["data"]))
    date_col = answers.get("date_column")
    if not date_col:
        raise ValueError("missing answer: date_column")
    for col in [date_col, *[k[5:] for k in answers if k.startswith("role:")]]:
        if col not in df.columns:
            raise ValueError(f"'{col}' was answered, but the table has no column of that name")
    dims = [d for d in answers.get("dimensions", [])]
    id_col = answers.get("order_id") if answers.get("order_id") not in (None, "none") else None
    roles = {k[5:]: v for k, v in answers.items() if k.startswith("role:") and v is not None}

    source = {**draft["source"], "path": draft["data"], "date_columns": [date_col]}
    if id_col and df[id_col].notna().all() and df[id_col].is_unique:
        # the user named the column as the order id, and the data confirms one row per value: a key to check
        source["key"] = id_col
    project = {"name": Path(draft["data"]).stem, "language": lang, "sources": {"data": source}}
    quiet = quiet_weekdays(df, date_col) if answers.get("closed_weekdays") else []
    q = closed_block(answers, quiet, said, today)
    if q:
        project["quality"] = q

    specs = [{"column": col, "role": role, "source": "data", "date": date_col, "dimensions": dims,
              **({"unit": answers[f"unit:{col}"]} if answers.get(f"unit:{col}") is not None else {})}
             for col, role in roles.items()]
    id_spec = None
    if id_col:
        id_spec = {"column": id_col, "source": "data", "date": date_col, "dimensions": _additive_dims(df, id_col, dims)}
    names = name_map(df.columns, answers)
    project["columns"] = {c: n for c, n in names.items()}
    _dump(ws / "project.yaml", project)
    measures, metrics = build_metrics(specs, id_spec, said, names)
    north = answers.get("north_star") if answers.get("north_star") in metrics else next(iter(metrics), None)
    model = {"north_star": north, "measures": measures, "metrics": metrics, "identities": [],
             "dimensions": {d: {"label": names.get(d) or _as_name(d), "column": d} for d in dims},
             "priorities": proposed_priorities(measures, metrics, dims, said),
             "comparisons": []}
    _dump(ws / "model.yaml", model)

    from .workspace import threshold_from_answer
    rules = defaults.rules()
    thr = threshold_from_answer(answers, "single_point_share", 0.5, today)
    rules["params"]["single_point_min_share"] = thr
    _dump(ws / "rules.yaml", rules)

    entities, relations = [], []
    for d in dims:
        for v in sorted(map(str, df[d].dropna().unique())):
            entities.append({"id": f"{d}:{v}", "type": d, "dimension": d, "key": v, "label": v,
                             "source": {"kind": "data"}, "status": "confirmed"})
    ids = {e["id"] for e in entities}
    for f in belongs_to_candidates(df, dims):
        if answers.get(f"belongs:{f['child']}>{f['parent']}") != "yes":
            continue
        for c, p in df[[f["child"], f["parent"]]].dropna().drop_duplicates().itertuples(index=False):
            a, b = f"{f['child']}:{c}", f"{f['parent']}:{p}"
            if a in ids and b in ids:
                relations.append({"id": f"rel:{a}>{b}", "subject": a, "predicate": "belongs_to", "object": b,
                                  "source": {"kind": "data", "note": "confirmed by the user"}, "status": "confirmed"})
    _dump(ws / "world.yaml", {"entities": entities, "relations": relations, "mechanisms": [], "events": [], "actions": []})
    from . import explore
    return {"north_star": north, "metrics": list(metrics), "dimensions": dims,
            "first_run": first_run(ws, north) if north else None,
            "next": explore.next_after_intake_confirm(lang)}


def first_run(workspace, metric) -> dict:
    """The last complete Monday-to-Sunday week before the data's last day (which is often only partly loaded),
    compared with the same weekdays a year earlier if the data reaches back, else with the week before."""
    from .workspace import Workspace
    w = Workspace(workspace)
    m = w.measures[w.metric_measures(metric)[0]]
    dates = w.sources.frame(m["source"])[m["date"]]
    lo, hi = dates.min().date(), dates.max().date()
    if (dates.dt.day == 1).all():
        # dates that are all the first of a month (year + month): compare the last full month with the one before
        # it, or with the same month a year earlier when the data reaches back that far
        last = dates.max()
        cur = (last.date(), (last + pd.offsets.MonthEnd(0)).date())
        yoy = (last - pd.DateOffset(years=1)).date()
        base = "yoy" if yoy >= lo else "pop"
        return {"metric": metric, "current": [cur[0].isoformat(), cur[1].isoformat()], "base": base}
    end = hi - dt.timedelta(days=(hi.weekday() + 1) % 7 or 7)
    cur = (end - dt.timedelta(days=6), end)
    base = "yoy" if cur[0] - dt.timedelta(days=364) >= lo else "pop"
    return {"metric": metric, "current": [cur[0].isoformat(), cur[1].isoformat()], "base": base}
