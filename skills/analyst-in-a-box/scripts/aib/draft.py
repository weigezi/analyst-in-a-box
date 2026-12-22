"""First use: read a table, draft a workspace, and ask the user to confirm what every column means.

Column meaning is never guessed from a column name. The draft only looks at the shape of the data
(numbers or text, how many distinct values, unique per row or not) to decide which questions to ask
and which options to offer. Every role the workspace relies on comes from the user's answer.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

import pandas as pd
import yaml

from . import defaults
from .sources import LOADERS

ROLES = {
    "amount": {"en": "Money in (sales amount)", "zh": "收入金额（卖了多少钱）"},
    "profit": {"en": "Profit amount", "zh": "利润金额"},
    "cost": {"en": "Cost amount", "zh": "成本金额"},
    "quantity": {"en": "A count or quantity (items)", "zh": "数量（件数）"},
    "visits": {"en": "Visits or visitors (people who came, bought or not)", "zh": "访问量（来过的人，不管买没买）"},
    "records": {"en": "Each row is one visit or record: count the rows (or distinct keys)", "zh": "每一行是一次访问或一条记录：数行数（或数不重复的编号）"},
    "skip": {"en": "Not a number to analyse (an ID, a code, a name), ignore", "zh": "不是要分析的数（编号、代码、名称），忽略"},
}
TEMPLATES = Path(__file__).resolve().parents[2] / "templates" / "formulas"
MAX_DIM_VALUES = 50


ISO_DATE = r"^\d{4}-\d{1,2}-\d{1,2}([ T].*)?$"
MONTH_NAMES = {"january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
               "november", "december"}
MONTH_NAMES |= {m[:3] for m in MONTH_NAMES}


def is_identifier(s: pd.Series, share: float | None = None, grain: str | None = None) -> bool:
    """A whole-number column (integer type) with mostly distinct values: an order, session or user number.
    Decimals are never identifiers; a column of a few distinct values is never one either.
    
    When `grain` is 'per_date', the column is not treated as an identifier: a table aggregated by date has
    numeric columns that are daily totals (visits, revenue), and high uniqueness is natural for continuously
    varying numbers, not evidence of an identifier."""
    share = defaults.PARAMS["intake_id_distinct_share"]["value"] if share is None else share
    if not pd.api.types.is_integer_dtype(s) or pd.api.types.is_bool_dtype(s) or len(s) == 0:
        return False
    if grain == "per_date":
        return False
    return s.nunique(dropna=True) / len(s) >= share


ID_NEVER_ADDED = {"en": "A column of identifiers (a session, an order, a user number) is never added up: choose \"visits\" or \"records\" "
                        "to count its distinct values, or skip it.",
                  "zh": "编号类的列（会话号、订单号、用户号）不会被加起来：选「访问量」或「记录」就是数不重复的编号个数，不分析就选忽略。"}


def classify_measure(df: pd.DataFrame, column: str, grain: str, links: list | None = None) -> dict:
    """Classify how a numeric column should be aggregated based on table grain and column characteristics.
    
    Returns {"additivity": str, "confidence": "sure"|"unsure", "why": str} where additivity is one of:
    - "additive": values can be summed across rows
    - "distinct_count": count distinct values (identifier-like)
    - "non_additive": cannot be meaningfully summed (rates, prices, etc.)
    
    The classification is based on the table's grain:
    - per_date: a table with one row per date (or date × groups) has columns that are daily totals → additive
    - per_event: a table with multiple rows per date (orders, sessions) may have identifiers → check further
    - undated: lookup tables without dates
    
    Args:
        df: The DataFrame containing the column
        column: The column name to classify
        grain: The table's grain: "per_date", "per_event", or "undated"
        links: List of confirmed links, to check if this column is a foreign key
    """
    s = df[column]
    n = len(s)
    nunique = s.nunique(dropna=True)
    
    if n == 0:
        return {"additivity": "additive", "confidence": "sure", "why": "empty column"}
    
    if pd.api.types.is_float_dtype(s) and not pd.api.types.is_integer_dtype(s):
        return {"additivity": "additive", "confidence": "sure", 
                "why": "decimal column (floats are amounts, not identifiers)"}
    
    if pd.api.types.is_integer_dtype(s) and not pd.api.types.is_bool_dtype(s):
        unique_share = nunique / n
        unique_threshold = defaults.PARAMS["measure_id_unique_share"]["value"]
        range_ratio_threshold = defaults.PARAMS["measure_id_range_ratio"]["value"]
        smin, smax = int(s.min()), int(s.max())
        range_span = smax - smin + 1
        range_ratio = range_span / nunique if nunique > 0 else float("inf")
        shape = (f"{n:,} rows, {nunique:,} distinct ({unique_share:.1%}), "
                 f"sum {int(s.sum()):,}, (max−min+1)/nunique = {range_ratio:.2f}")

        if grain == "per_date":
            # A nearly-unique dense integer sequence in a per_date table may be a sequential id
            # (one order per day) rather than a daily total — ask instead of assuming additive.
            if unique_share >= unique_threshold and range_ratio <= range_ratio_threshold:
                return {"additivity": None, "confidence": "unsure",
                        "why": f"per_date table; {shape}: looks like a sequential id, not a sure daily total"}
            return {"additivity": "additive", "confidence": "sure",
                    "why": f"per_date table; {shape}: integer columns are daily totals, not identifiers"}

        if grain == "per_event":
            if unique_share >= unique_threshold and range_ratio <= range_ratio_threshold:
                # Dense sequence: user picks role (records/visits/skip); do not pre-set additivity.
                return {"additivity": None, "confidence": "sure",
                        "why": f"per_event table; {shape}: dense sequence, likely an identifier"}

            if links:
                for lk in links:
                    if (lk.get("left_column") == column or lk.get("right_column") == column) and lk.get("suggested") == "yes":
                        if lk.get("right_is_key"):
                            return {"additivity": None, "confidence": "sure",
                                    "why": f"column is a key reference in a confirmed link to {lk.get('right_table')}"}

            id_threshold = defaults.PARAMS["intake_id_distinct_share"]["value"]
            if unique_share >= id_threshold:
                return {"additivity": None, "confidence": "unsure",
                        "why": f"per_event table; {shape}: not dense enough for a certain identifier, "
                               f"but too unique for a typical measure"}

    return {"additivity": "additive", "confidence": "sure",
            "why": "integer column with repeated values: a typical measure"}


def count_basis(role: str, column: str, identifier: bool, key: str | None) -> dict | None:
    """What a role counts instead of adds, or None when the column is added up as usual.

    "records": each row is one record. Distinct values of the column when it is an identifier, else of the table's declared
    key, else the rows themselves ({"column": None}). "visits" on an identifier is the same count; on any other number
    (visits per day) it is a sum. An identifier is never summed."""
    if role == "records":
        return {"column": column if identifier else key}
    if role == "visits" and identifier:
        return {"column": column}
    return None


def with_count(spec: dict, df: pd.DataFrame, key: str | None = None, grain: str | None = None) -> dict:
    """`spec` with `count` set by `count_basis` and its dimensions cut to those a count can be added over: distinct keys
    add across a dimension only when each key has one value on it (a session has one channel). `spec["columns"]` maps a
    dimension to the column that holds it in `df`."""
    basis = count_basis(spec["role"], spec["column"], spec["column"] in df.columns and is_identifier(df[spec["column"]], grain=grain), key)
    if basis is None:
        return spec
    spec = {**spec, "count": basis}
    if basis["column"] is not None and basis["column"] in df.columns:
        cols = spec.get("columns") or {}
        spec["dimensions"] = [d for d in spec["dimensions"] if cols.get(d, d) not in df.columns
                              or df.groupby(basis["column"])[cols.get(d, d)].nunique().max() <= 1]
    return spec


def measure_columns(df: pd.DataFrame, number_columns: list[str]) -> list[str]:
    """Numeric columns that can be added up: not identifier-like, and with more than a flag's worth of distinct values."""
    lo = defaults.PARAMS["intake_measure_min_distinct"]["value"]
    return [c for c in number_columns if not is_identifier(df[c]) and df[c].nunique(dropna=True) >= lo]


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


def is_single_day_calendar(t: dict) -> bool:
    """True when a table chosen as calendar should be read one row per day (start == end, rows not merged).

    Both conditions must hold: exactly one date column, and every other column is name-like
    (text / category / unique — not a number, not another date, not a measure). At least one
    name-like column is required so the calendar reader has a name.
    """
    dates = t.get("date_columns") or []
    if len(dates) != 1:
        return False
    if t.get("number_columns") or t.get("measure_columns"):
        return False
    words = t.get("word_columns") or []
    if not words:
        return False
    return True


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

def _int_between(s: pd.Series, lo: int, hi: int) -> bool:
    v = s.dropna()
    return bool(len(v)) and pd.api.types.is_numeric_dtype(s) and bool((v == v.round()).all()) and bool(v.between(lo, hi).all())


def composite_dates(df: pd.DataFrame) -> list[dict]:
    """Dates written over several columns, found by the values and by neighbouring columns, never by the names:
    year + month (1..12), year + month name + day, or a yyyymmdd whole number. Returns
    [{"name", "kind", "columns"}]; the name is the columns lowercased and joined with "+"."""
    cols, out = list(df.columns), []
    taken = set()
    def name(cs):
        return "+".join(re.sub(r"\W+", "_", str(c).strip().lower()) for c in cs)
    for i, c in enumerate(cols):
        s = df[c]
        if pd.api.types.is_numeric_dtype(s) and _int_between(s, 1900, 2100) and s.nunique() >= 2 and i + 1 < len(cols):
            m = df[cols[i + 1]]
            if pd.api.types.is_object_dtype(m) or pd.api.types.is_string_dtype(m):
                if m.dropna().astype(str).str.strip().str.lower().isin(MONTH_NAMES).all() and len(m.dropna()):
                    day = next((cols[j] for j in range(i + 2, min(i + 4, len(cols))) if _int_between(df[cols[j]], 1, 31)
                                and df[cols[j]].max() > 12), None)
                    if day:
                        trio = [c, cols[i + 1], day]
                        out.append({"name": name(trio), "kind": "year_monthname_day", "columns": trio})
                        taken |= set(trio)
                        continue
            elif _int_between(m, 1, 12) and m.nunique() >= 2:
                nxt = cols[i + 2] if i + 2 < len(cols) else None
                if nxt is not None and _int_between(df[nxt], 1, 31) and df[nxt].max() > 12:
                    trio = [c, cols[i + 1], nxt]
                    out.append({"name": name(trio), "kind": "year_month_day", "columns": trio})
                    taken |= set(trio)
                else:
                    out.append({"name": name([c, cols[i + 1]]), "kind": "year_month", "columns": [c, cols[i + 1]]})
                    taken |= {c, cols[i + 1]}
    for c in cols:
        s = df[c]
        if c in taken or not pd.api.types.is_integer_dtype(s) or not _int_between(s, 19000101, 21001231):
            continue
        sample = s.dropna().astype("int64").astype(str).head(500)
        if sample.str.len().eq(8).all() and pd.to_datetime(sample, format="%Y%m%d", errors="coerce").notna().all():
            out.append({"name": name([c]), "kind": "yyyymmdd", "columns": [c]})
            taken.add(c)
    return out


def _kind(s: pd.Series, n: int) -> str:
    """Shape only: date, number, unique, category or text. Says nothing about what the column means."""
    if pd.api.types.is_datetime64_any_dtype(s):
        return "date"
    sample = s.dropna().astype(str).head(200)
    if len(sample) and not pd.api.types.is_numeric_dtype(s) and sample.str.match(ISO_DATE).all():
        return "date"
    if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
        return "number"
    nun = s.nunique(dropna=True)
    if nun == n and n > 0:
        return "unique"
    return "category" if nun <= MAX_DIM_VALUES else "text"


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


def profile(df: pd.DataFrame) -> list[dict]:
    n = len(df)
    out = []
    for col in df.columns:
        s = df[col]
        k = _kind(s, n)
        item = {"column": col, "name": readable(col), "shape": k, "distinct": int(s.nunique(dropna=True)),
                "nulls": int(s.isna().sum()), "filled": int(s.notna().sum()), "examples": [str(x) for x in s.dropna().unique()[:5]]}
        if k == "number":
            item["min"], item["max"] = float(s.min()), float(s.max())
        out.append(item)
    return out


def belongs_to_candidates(df: pd.DataFrame, cols: list[str]) -> list[dict]:
    """child -> parent when every child value sits under exactly one parent value and the parent is coarser."""
    out = []
    for c in cols:
        for p in cols:
            if c == p:
                continue
            pairs = df[[c, p]].dropna().drop_duplicates()
            if len(pairs) and pairs[c].is_unique and pairs[p].nunique() < pairs[c].nunique():
                out.append({"child": c, "parent": p, "pairs": int(len(pairs))})
    return out


def questions(prof: list[dict], fds: list[dict], lang: str = "zh", quiet: list[dict] | None = None,
              exclude: set | None = None, id_columns: set | None = None) -> list[dict]:
    """`exclude`: columns that are not amounts to add up (parts of a composite date, identifiers): no role question,
    and not offered as the number that matters most."""
    exclude = exclude or set()
    id_columns = id_columns or set()   # identifier-like whole numbers: asked about (suggested: not an amount), counted, never "the number that matters"
    zh = lang == "zh"
    qs = []
    dates = [p["column"] for p in prof if p["shape"] == "date"]
    if dates:
        qs.append({"id": "date_column", "ask": "按哪一列的日期统计？" if zh else "Which date column should the numbers be counted by?",
                   "options": [{"value": c, "label": (next(x for x in prof if x["column"] == c).get("name") or {}).get(lang) or c}
                               for c in dates]})
    def nm(item, lg):
        return (item.get("name") or {}).get(lg) or item["column"]

    for p in prof:
        if p["shape"] == "number" and p["column"] not in exclude:
            empty = p["nulls"] / max(p["nulls"] + p.get("filled", 0), 1) if "filled" in p else None
            note_zh = f"（有 {empty:.0%} 的格子是空的：空的不当 0 加，但这些单还在订单数里）" if empty else ""
            note_en = f" ({empty:.0%} of the cells are empty: they are not added as 0, yet those orders still count in the order total)" if empty else ""
            qs.append({"id": f"role:{p['column']}", "column": p["column"], **({"empty_share": empty} if empty else {}),
                       "ask": (f"「{nm(p, 'zh')}」这一列是什么？例子：{', '.join(p['examples'][:3])}{note_zh}"
                               + (ID_NEVER_ADDED["zh"] if p["column"] in id_columns else "") if zh else
                               f"What is the column \"{nm(p, 'en')}\"? Examples: {', '.join(p['examples'][:3])}{note_en}"
                               + (" " + ID_NEVER_ADDED["en"] if p["column"] in id_columns else "")),
                       "options": [{"value": k, "label": v[lang]} for k, v in ROLES.items()],
                       **({"suggested": "skip"} if p["column"] in id_columns else {})})
    rows = max((p["distinct"] + p["nulls"] for p in prof), default=0)
    ids = [p["column"] for p in prof if p["shape"] in ("unique", "text")
           or (p["shape"] == "number" and (p["column"] in id_columns
                                           or (p["distinct"] == rows and float(p.get("min", 0)).is_integer())))]
    if ids:
        qs.append({"id": "order_id", "ask": "哪一列是一笔订单（或一笔交易、一个订阅）的编号？" if zh else
                   "Which column identifies one order (or one transaction, one subscription)?",
                   "options": [{"value": c, "label": (next((x for x in prof if x["column"] == c), {}).get("name") or {}).get(lang) or c}
                               for c in ids] + ["none"]})
        qs.append({"id": "template", "ask": "这份数据按什么记？只影响叫法，不影响算法。" if zh else
                   "What does each row record? This only changes the names, not the arithmetic.",
                   "options": [{"value": "orders", "label": "订单（电商、零售、餐饮）" if zh else "Orders (e-commerce, retail, restaurants)"},
                               {"value": "subscription", "label": "订阅或会员" if zh else "Subscriptions or memberships"}]})
    nums = [p["column"] for p in prof if p["shape"] == "number" and p["column"] not in exclude | id_columns]
    if nums:
        qs.append({"id": "north_star", "ask": "这些数里，你最关心哪一个？" if zh else "Of these numbers, which matters most to you?",
                   "options": nums})
    cats = [p["column"] for p in prof if p["shape"] == "category" or (p["shape"] == "number" and p["distinct"] <= MAX_DIM_VALUES)]
    if cats:
        qs.append({"id": "dimensions", "multi": True,
                   "ask": "哪些列可以用来切分看（渠道、地区、品类这类）？" if zh else "Which columns can the numbers be cut by (channel, region, category and the like)?",
                   "options": cats})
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
    d = pd.to_datetime(df[date_col], errors="coerce").dt.normalize().dropna()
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
    cats = [p["column"] for p in prof if p["shape"] == "category" or (p["shape"] == "number" and p["distinct"] <= MAX_DIM_VALUES)]
    fds = belongs_to_candidates(df, cats)
    dates = [p["column"] for p in prof if p["shape"] == "date"]
    quiet = quiet_weekdays(df, dates[0]) if len(dates) == 1 else []
    draft = {"data": str(data_path), "source": spec, "language": lang, "rows": len(df), "profile": prof,
             "belongs_to": fds, "quiet_weekdays": quiet, "questions": questions(prof, fds, lang, quiet)}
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


def name_map(profile: list, answers: dict) -> dict:
    """Readable name per column: the answer "name:<column>" if given, else the one read from the column name."""
    out = {}
    for it in profile:
        given = answers.get(f"name:{it['column']}")
        out[it["column"]] = _as_name(given) if given else it.get("name") or readable(it["column"])
    return out


def _ratio_grain_check(num_metric: str, den_metric: str, metrics: dict, measures: dict, grain: list | None, links: list | None) -> dict:
    """Check whether the numerator and denominator of a ratio are on compatible grains.

    Returns {"ok": bool, "reason_en": str, "reason_zh": str}.
    - ok=True: same table, or denominator is from a parent table (upstream)
    - ok=False with reason: denominator is from a downstream detail table, or grain cannot be determined
    """
    num_m = metrics.get(num_metric, {})
    den_m = metrics.get(den_metric, {})
    num_measure = num_m.get("measure")
    den_measure = den_m.get("measure")
    if not num_measure or not den_measure:
        return {"ok": False, "reason_en": "grain cannot be determined", "reason_zh": "粒度无法判断"}

    num_source = measures.get(num_measure, {}).get("source")
    den_source = measures.get(den_measure, {}).get("source")
    if not num_source or not den_source:
        return {"ok": False, "reason_en": "grain cannot be determined", "reason_zh": "粒度无法判断"}

    # Same table: grain is compatible
    if num_source == den_source:
        return {"ok": True, "reason_en": "", "reason_zh": ""}

    # Different tables: need grain or links info to determine relationship
    if grain is None and links is None:
        return {"ok": False, "reason_en": "grain cannot be determined", "reason_zh": "粒度无法判断"}

    grain = grain or []
    for g in grain:
        # numerator from child, denominator from parent: OK (parent is upstream)
        if g["child"] == num_source and g["parent"] == den_source:
            return {"ok": True, "reason_en": "", "reason_zh": ""}
        # numerator from parent, denominator from child: NOT OK (child is downstream detail)
        if g["child"] == den_source and g["parent"] == num_source:
            return {"ok": False, "reason_en": "denominator is from a downstream detail table",
                    "reason_zh": "分母来自下游明细表"}

    links = links or []
    for lk in links:
        if lk.get("suggested") != "yes":
            continue
        # left_table points at right_table (right is parent/lookup)
        # numerator from left (child), denominator from right (parent): OK
        if lk["left_table"] == num_source and lk["right_table"] == den_source and lk.get("right_is_key"):
            return {"ok": True, "reason_en": "", "reason_zh": ""}
        # numerator from right (parent), denominator from left (child): NOT OK
        if lk["left_table"] == den_source and lk["right_table"] == num_source and lk.get("right_is_key"):
            return {"ok": False, "reason_en": "denominator is from a downstream detail table",
                    "reason_zh": "分母来自下游明细表"}

    return {"ok": False, "reason_en": "grain cannot be determined", "reason_zh": "粒度无法判断"}


# --------------------------------------------------------------------------- conversion denominator (visits role)

# Word stems only — never a specific business or exam column name.
_VISIT_STEMS = (
    "visit", "visits", "visitor", "visitors", "session", "sessions", "traffic", "uv", "pv",
    "page_view", "pageviews", "page_views",
    "访问", "访客", "流量", "会话", "浏览",
)
_CLICK_STEMS = (
    "click", "clicks", "ad_click", "ad_clicks", "impression", "impressions", "reach",
    "点击", "曝光", "展现", "触达",
)


def _column_name_tokens(name: str) -> set[str]:
    """Lowercased tokens from a column id: snake/kebab pieces plus the whole lower name."""
    raw = str(name or "")
    lower = raw.lower()
    parts = re.split(r"[^a-z0-9\u4e00-\u9fff]+", lower)
    tokens = {p for p in parts if p}
    tokens.add(lower)
    # Join snake pieces so page_views matches the multi-word stem.
    if "_" in lower:
        tokens.add(lower.replace("_", ""))
    return tokens


def classify_visits_column_name(column: str) -> str:
    """Classify a visits-role column name as visit / click / unclear from generic stems.

    - visit: clear traffic/visits stems, and no click/impression stems
    - click: clear mid-funnel click/impression stems, and no visit stems
    - unclear: neither, or both mixed in one name
    """
    tokens = _column_name_tokens(column)
    text = str(column or "").lower()

    def _hit(stems: tuple[str, ...]) -> bool:
        for stem in stems:
            s = stem.lower()
            if s in tokens:
                return True
            # Multi-char CJK or multi-word stems may sit inside the raw name.
            if len(s) >= 2 and s in text:
                return True
        return False

    has_visit = _hit(_VISIT_STEMS)
    has_click = _hit(_CLICK_STEMS)
    if has_visit and not has_click:
        return "visit"
    if has_click and not has_visit:
        return "click"
    return "unclear"


def _spec_metric_id(sp: dict, conflict_cols: set[str]) -> str:
    col = sp["column"]
    return f"{sp['source']}__{col}" if col in conflict_cols else col


def visits_column_total(sp: dict, frames: dict) -> float:
    """Same-grain total for a visits-role column: count/distinct when counted, else sum.

    When the column is an additive visits *measure* (daily/monthly totals) but `count` was
    attached because the values looked identifier-like, prefer the sum for magnitude checks —
    counting distinct visit-totals is not the traffic total.
    """
    df = frames.get(sp["source"])
    if df is None or len(df) == 0:
        return 0.0
    col = sp["column"]
    if sp.get("count"):
        by = sp["count"].get("column")
        # Additive visits measure tagged with count-of-itself: use sum (traffic total).
        if not (by == col and sp.get("additivity") == "additive"):
            if by and by in df.columns:
                return float(df[by].nunique(dropna=True))
            return float(len(df))
    if col in df.columns and pd.api.types.is_numeric_dtype(df[col]):
        return float(pd.to_numeric(df[col], errors="coerce").fillna(0).sum())
    return 0.0


def numerator_order_total(id_spec: dict, frames: dict) -> float:
    """Order/row count used as the conversion numerator at the same grain."""
    df = frames.get(id_spec["source"])
    if df is None:
        return 0.0
    if id_spec.get("rows_only") or not id_spec.get("column"):
        return float(len(df))
    col = id_spec["column"]
    if col not in df.columns:
        return float(len(df))
    return float(df[col].nunique(dropna=True))


def conversion_denominator_question(candidates: list[dict], lang: str, *, reason: str) -> dict:
    """Multiple-choice question listing each visits candidate (name, table, total) plus none."""
    lines_zh, lines_en = [], []
    options = []
    for c in candidates:
        mid, col, src, total, kind = c["metric_id"], c["column"], c["source"], c["total"], c["kind"]
        kind_zh = {"visit": "明确访问/流量", "click": "点击/曝光等中间环节", "unclear": "语义不明"}.get(kind, kind)
        kind_en = {"visit": "clear visits/traffic", "click": "click/impression mid-funnel",
                   "unclear": "unclear meaning"}.get(kind, kind)
        lines_zh.append(f"「{mid}」（列 {col}，表 {src}，同粒度总量 {total:g}，{kind_zh}）")
        lines_en.append(f"'{mid}' (column {col}, table {src}, same-grain total {total:g}, {kind_en})")
        options.append({
            "value": mid,
            "label": {"en": f"{mid} — {kind_en}; total {total:g}",
                      "zh": f"{mid} — {kind_zh}；总量 {total:g}"},
        })
    options.append({
        "value": "none",
        "label": {"en": "Do not build conversion rate", "zh": "暂不建转化率"},
    })
    if reason == "clicks_only":
        ask_zh = ("当前标成访问量的列都是点击/曝光等中间环节，缺少明确的访问/流量分母。"
                  "转化率 = 订单数 ÷ 分母。请选择用作分母的列，或选「暂不建转化率」。候选："
                  + "；".join(lines_zh))
        ask_en = ("Only click/impression mid-funnel columns are marked as visits; there is no clear "
                  "traffic/visits denominator. Conversion rate = orders ÷ denominator. Pick one candidate "
                  "column as the denominator, or choose 'Do not build conversion rate'. Candidates: "
                  + "; ".join(lines_en))
    elif reason == "magnitude":
        ask_zh = ("同粒度总量汇总下，候选分母总量小于订单数，不宜静默选用。转化率 = 订单数 ÷ 分母。"
                  "请选择分母列，或选「暂不建转化率」。候选：" + "；".join(lines_zh))
        ask_en = ("At the same-grain total, a candidate denominator's total is smaller than the order "
                  "count, so it must not be chosen silently. Conversion rate = orders ÷ denominator. "
                  "Pick a denominator column, or 'Do not build conversion rate'. Candidates: "
                  + "; ".join(lines_en))
    else:
        ask_zh = ("有多列访问量候选（或多个语义不明列），转化率分母不能静默取第一个。"
                  "转化率 = 订单数 ÷ 分母。请选择分母列，或选「暂不建转化率」。候选："
                  + "；".join(lines_zh))
        ask_en = ("Several visits candidates (or unclear ones) are marked; the conversion denominator "
                  "must not silently take the first. Conversion rate = orders ÷ denominator. Pick a "
                  "denominator column, or 'Do not build conversion rate'. Candidates: "
                  + "; ".join(lines_en))
    ask = ask_zh if lang == "zh" else ask_en
    # Keep the other language visible so zh/en copy stay paired in draft.json.
    return {
        "id": "conversion_denominator",
        "ask": ask,
        "ask_zh": ask_zh,
        "ask_en": ask_en,
        "options": options,
        "reason": reason,
    }


def resolve_conversion_denominator(visit_specs: list, id_spec: dict | None, frames: dict,
                                   answer: str | None = None, lang: str = "en",
                                   all_specs: list | None = None) -> dict:
    """Decide the conversion visits denominator, or return a question to ask.

    Returns one of:
      {"action": "use", "metric_id": str}
      {"action": "skip"}
      {"action": "ask", "question": dict, "message": str}
    Only runs when there is a conversion numerator (id_spec) and at least one visits-role column.
    Never reads an old model.yaml — only the current answer and the current specs/frames.
    all_specs: full metric specs (same as build_metrics) so conflicted names get source__col ids.
    """
    if not id_spec or not visit_specs:
        return {"action": "noop"}
    conflict_cols = _metric_conflict_cols(all_specs if all_specs is not None else visit_specs)

    candidates = []
    for sp in visit_specs:
        mid = _spec_metric_id(sp, conflict_cols)
        kind = classify_visits_column_name(sp["column"])
        total = visits_column_total(sp, frames)
        candidates.append({
            "metric_id": mid, "column": sp["column"], "source": sp["source"],
            "kind": kind, "total": total, "spec": sp,
        })
    by_id = {c["metric_id"]: c for c in candidates}
    num_total = numerator_order_total(id_spec, frames)

    if answer is not None:
        if isinstance(answer, str):
            if answer == "none":
                return {"action": "skip"}
            if answer in by_id:
                return {"action": "use", "metric_id": answer}
        # Unknown or non-string answer → ask again with the same candidates.
        q = conversion_denominator_question(candidates, lang, reason="ambiguous")
        msg = ("请回答 conversion_denominator（选一列作转化率分母，或 none 暂不建转化率），再运行 confirm。"
               if lang == "zh" else
               "Answer conversion_denominator (pick a denominator column, or none to skip conversion), "
               "then run confirm again.")
        return {"action": "ask", "question": q, "message": msg}

    visits = [c for c in candidates if c["kind"] == "visit"]
    clicks = [c for c in candidates if c["kind"] == "click"]
    unclear = [c for c in candidates if c["kind"] == "unclear"]

    def _ask(reason: str) -> dict:
        q = conversion_denominator_question(candidates, lang, reason=reason)
        if reason == "clicks_only":
            msg = ("当前只有点击/曝光等中间环节列标成访问量，缺少明确访问分母。"
                   "请回答 conversion_denominator，再运行 confirm。问题已写进 draft.json。"
                   if lang == "zh" else
                   "Only click/impression mid-funnel columns are marked as visits; there is no clear "
                   "traffic denominator. Answer conversion_denominator, then run confirm again. "
                   "The question is saved in draft.json.")
        elif reason == "magnitude":
            msg = ("同粒度总量下候选分母小于订单数，不能静默选用。请回答 conversion_denominator，再运行 confirm。"
                   "问题已写进 draft.json。"
                   if lang == "zh" else
                   "A candidate denominator's same-grain total is below the order count, so it cannot "
                   "be chosen silently. Answer conversion_denominator, then run confirm again. "
                   "The question is saved in draft.json.")
        else:
            msg = ("转化率分母有歧义，不能静默取第一个。请回答 conversion_denominator，再运行 confirm。"
                   "问题已写进 draft.json。"
                   if lang == "zh" else
                   "The conversion denominator is ambiguous and must not silently take the first column. "
                   "Answer conversion_denominator, then run confirm again. The question is saved in draft.json.")
        return {"action": "ask", "question": q, "message": msg}

    # (c) only click/mid-funnel columns — never auto-build conversion from them.
    if visits == [] and unclear == [] and clicks:
        return _ask("clicks_only")

    # (b) multiple clear visits, any unclear, or mixed unclear with others → ask.
    if len(visits) > 1 or unclear:
        return _ask("ambiguous")

    # (a) exactly one clear visit; remaining candidates (if any) are all clicks.
    if len(visits) == 1 and all(c["kind"] == "click" for c in candidates if c is not visits[0]):
        chosen = visits[0]
        # Magnitude only at the same-grain TOTAL — a single-day dip must not force an ask.
        if chosen["total"] < num_total:
            return _ask("magnitude")
        return {"action": "use", "metric_id": chosen["metric_id"]}

    # No clear visit and some unclear already handled; fallback ask.
    return _ask("ambiguous")


def apply_follow_up_question(draft_dict: dict, question: dict) -> dict:
    """Replace-or-append a follow-up question on draft.json content (in memory)."""
    qid = question["id"]
    draft_dict["questions"] = [x for x in draft_dict.get("questions", []) if x.get("id") != qid] + [question]
    return draft_dict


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


def build_metrics(specs: list, id_spec: dict | None, template: str, said: dict, names: dict | None = None,
                  per_unit: dict | None = None, grain: list | None = None, links: list | None = None,
                  records_as_visits: bool = False, conflicts_out: list | None = None,
                  main_source: str | None = None,
                  conversion_denominator: str | None = None,
                  skip_conversion: bool = False):
    """Measures, metrics and identities from the columns whose meaning the user confirmed.

    specs: [{column, role, source, date, dimensions[, columns]}]; id_spec: the order-id column, if any.
    The template only names formulas (arithmetic); which columns fill them comes from the user's roles.

    grain: list of {child, parent, ...} relationships from intake, used to check ratio grain compatibility.
    links: list of link dictionaries from intake, used to infer table relationships when grain is not available.
    records_as_visits: True when 'records' is used in place of 'visits' as denominator for conversion rate.
    main_source: the confirmed main table name from intake (never inferred from spec order). When missing,
      conflicted roles are not preferred for by_role / formulas.
    conflicts_out: when given, cleared and filled with one dict per conflicted column name:
      {column, entries: [{source, metric_id, label}, ...], main_source} — never silently overwrite.
    conversion_denominator: when set, force by_role['visits'] to this metric_id for the conversion formula.
    skip_conversion: when True, do not put visits into by_role (no conversion formula), but keep visit metrics.
    """
    measures, metrics, identities, by_role = {}, {}, [], {}
    nm = lambda c: (names or {}).get(c) or _as_name(c)  # noqa: E731
    conflict_cols = _metric_conflict_cols(specs)
    conflict_entries: dict[str, list] = {c: [] for c in conflict_cols}
    for sp in specs:
        if sp["role"] == "skip":
            continue
        col = sp["column"]
        source = sp["source"]
        # Same column name on two confirmed metric tables → keep both, id carries the table name.
        if col in conflict_cols:
            metric_id = f"{source}__{col}"
            measure_key = f"m_{metric_id}"
            label = sp.get("label") or _conflict_metric_label(col, source, names)
        else:
            metric_id = col
            measure_key = f"m_{col}"
            label = sp.get("label") or nm(col)
        m = {"label": nm(col), "source": source, "agg": "sum", "column": col, "date": sp["date"],
             "dimensions": list(sp["dimensions"])}
        if sp.get("count"):
            # counted, never summed: distinct values of the key, or the rows when nothing identifies one
            by = sp["count"].get("column")
            m = {**{k: v for k, v in m.items() if k != "column"}, "agg": "count_distinct" if by else "count",
                 **({"column": by, "additive_over": list(sp["dimensions"])} if by else {})}
        if sp.get("columns"):
            m["columns"] = dict(sp["columns"])
        if sp.get("additivity"):
            m["additivity"] = sp["additivity"]
        if sp.get("additivity_basis"):
            m["additivity_basis"] = sp["additivity_basis"]
        measures[measure_key] = m
        metrics[metric_id] = {"label": label, "measure": measure_key,
                              "unit": "count" if sp["role"] in ("quantity", "visits", "records") else "currency",
                              "role": sp["role"], "source": said, "status": "confirmed"}
        role = sp["role"]
        if role == "visits" and skip_conversion:
            # Keep the metric; do not fill by_role['visits'] (no conversion formula).
            if col in conflict_cols:
                conflict_entries[col].append({"source": source, "metric_id": metric_id, "label": label})
            continue
        if role == "visits" and conversion_denominator is not None:
            if metric_id == conversion_denominator:
                by_role["visits"] = metric_id
            if col in conflict_cols:
                conflict_entries[col].append({"source": source, "metric_id": metric_id, "label": label})
            continue
        if col in conflict_cols:
            # Prefer the confirmed main table explicitly — never "whoever was written first".
            if main_source and source == main_source:
                by_role[role] = metric_id
            elif main_source:
                by_role.setdefault(role, metric_id)
            # no main_source: leave by_role unset for this conflicted role (no silent preference)
            conflict_entries[col].append({"source": source, "metric_id": metric_id, "label": label})
        else:
            by_role.setdefault(role, metric_id)
    if conflicts_out is not None:
        conflicts_out.clear()
        for col, entries in conflict_entries.items():
            if len({e["source"] for e in entries}) > 1:
                conflicts_out.append({"column": col, "entries": entries, "main_source": main_source})
    if not skip_conversion and "visits" not in by_role and "records" in by_role:
        by_role["visits"] = by_role["records"]    # conversion = orders / (the records counted), when no column was called visits
    tpl = yaml.safe_load((TEMPLATES / f"{template}.yaml").read_text(encoding="utf-8"))
    tnames = dict(tpl["names"])
    rows_only = bool(id_spec and id_spec.get("rows_only"))
    if rows_only:
        # no column identifies a record: what can be counted is rows, and what a row is stays for the user to say
        tnames["id_count"] = {"en": "Rows", "zh": "行数"}
        tnames["per_id"] = {"en": "Amount per row", "zh": "每行金额"}
    if id_spec:
        d = list(id_spec["dimensions"])
        measures["m_count"] = ({"source": id_spec["source"], "agg": "count", "date": id_spec["date"], "dimensions": d}
                               if rows_only else
                               {"source": id_spec["source"], "agg": "count_distinct", "column": id_spec["column"],
                                "date": id_spec["date"], "dimensions": d, "additive_over": d})
        amount_col = next((s["column"] for s in specs if s.get("role") == "amount"), None)
        if amount_col:
            # a blank amount means the order has no amount: it is not an order of value, so it leaves the order total
            # that the average is taken over (amount / orders with an amount)
            measures["m_count"]["where_filled"] = amount_col
        metrics["id_count"] = {"label": tnames["id_count"], "measure": "m_count", "unit": "count", "source": said, "status": "confirmed"}
        by_role["id_column"] = "id_count"
    for f in tpl["formulas"]:
        if not all(n in by_role for n in f["needs"]):
            continue
        resolve = lambda x: by_role.get(x, x)  # noqa: E731
        num, den = (resolve(x) for x in f["ratio"])

        # Row-count stand-in takes precedence over the grain check when intake says so.
        is_records_as_visits = (
            records_as_visits
            and "visits" in f["needs"]
            and by_role.get("visits") == by_role.get("records")
        )
        if is_records_as_visits:
            ratio_status = "proposed"
            ratio_reason = {"en": "denominator uses row count in place of visits", "zh": "分母用行数顶替访问数"}
        else:
            grain_check = _ratio_grain_check(num, den, metrics, measures, grain, links)
            if grain_check["ok"]:
                ratio_status = "proposed"
                ratio_reason = {"en": "not yet confirmed by user", "zh": "尚未经人确认"}
            else:
                ratio_status = "proposed"
                ratio_reason = {"en": grain_check["reason_en"], "zh": grain_check["reason_zh"]}

        ratio_metric = {"label": tnames[f["metric"]], "kind": "ratio", "numerator": num, "denominator": den,
                        "unit": f.get("unit", "currency"),
                        "source": {"kind": "formula", "ref": f"templates/formulas/{tpl['id']}.yaml"},
                        "status": ratio_status, "status_reason": ratio_reason}
        metrics[f["metric"]] = ratio_metric
        identities.append({"id": f"{resolve(f['identity']['left'])}_by_{f['metric']}", "left": resolve(f["identity"]["left"]),
                           "factors": [resolve(x) for x in f["identity"]["factors"]], "operator": "multiply",
                           "source": {"kind": "formula"}, "status": ratio_status, "status_reason": ratio_reason})
    if rows_only:
        for col in [c for c, mt in list(metrics.items()) if mt.get("role") == "quantity"]:
            name = f"{col}_per_id"
            lab = nm(col)
            lab = {"en": f"({lab['en']})" if " + " in lab["en"] or " × " in lab["en"] else lab["en"],
                   "zh": f"（{lab['zh']}）" if "＋" in lab["zh"] or "×" in lab["zh"] else lab["zh"]}
            # Check grain for rows_only ratios
            grain_check = _ratio_grain_check(col, "id_count", metrics, measures, grain, links)
            if grain_check["ok"]:
                ratio_reason = {"en": "not yet confirmed by user", "zh": "尚未经人确认"}
            else:
                ratio_reason = {"en": grain_check["reason_en"], "zh": grain_check["reason_zh"]}
            metrics[name] = {"label": {"en": f"{lab['en']} per row", "zh": f"每行{lab['zh']}"}, "kind": "ratio",
                             "numerator": col, "denominator": "id_count", "unit": "count",
                             "source": {"kind": "formula"}, "status": "proposed", "status_reason": ratio_reason}
            identities.append({"id": f"{col}_by_{name}", "left": col, "factors": ["id_count", name], "operator": "multiply",
                               "source": {"kind": "formula"}, "status": "proposed", "status_reason": ratio_reason})
    if per_unit and per_unit["amount"] in metrics and per_unit["quantity"] in metrics:
        # a weighted average price (an average rate per night): amount / quantity, never the average of the rates
        # Check grain for per_unit ratio
        grain_check = _ratio_grain_check(per_unit["amount"], per_unit["quantity"], metrics, measures, grain, links)
        if grain_check["ok"]:
            ratio_reason = {"en": "not yet confirmed by user", "zh": "尚未经人确认"}
        else:
            ratio_reason = {"en": grain_check["reason_en"], "zh": grain_check["reason_zh"]}
        metrics["per_unit"] = {"label": {"en": "Average price per unit", "zh": "平均单价"}, "kind": "ratio",
                               "numerator": per_unit["amount"], "denominator": per_unit["quantity"], "unit": "currency",
                               "source": {"kind": "formula"}, "status": "proposed", "status_reason": ratio_reason}
        identities.append({"id": f"{per_unit['amount']}_by_per_unit", "left": per_unit["amount"],
                           "factors": [per_unit["quantity"], "per_unit"], "operator": "multiply",
                           "source": {"kind": "formula"}, "status": "proposed", "status_reason": ratio_reason})
    return measures, metrics, identities, by_role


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


# Confirm itself writes these keys. Anything else on the four files was recorded later.
_CONFIRM_PROJECT_KEYS = {"name", "language", "sources", "quality", "columns", "external"}
_CONFIRM_MODEL_KEYS = {"north_star", "measures", "metrics", "identities", "dimensions", "priorities", "comparisons"}
_CONFIRM_WORLD_KEYS = {"entities", "relations", "mechanisms", "events", "actions"}
_CONFIRM_WORLD_LISTS = ("mechanisms", "events", "actions", "findings", "candidates")
_NO_FILL_FROM_LAST = {"derived_dimensions", "conversion_denominator", "order_id", "_via"}
_DEFINITION_ANSWER_KEYS = (
    "north_star", "dimensions", "measure_columns", "measure_roles", "date_column",
    "order_id", "template", "main_table",
)


def _read_yaml_file(path: Path):
    if not path.is_file():
        return None
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def snapshot_four(ws) -> dict | None:
    """The four workspace files as they stand, or None when confirm has never written them."""
    ws = Path(ws)
    paths = {name: ws / name for name in ("project.yaml", "model.yaml", "rules.yaml", "world.yaml")}
    if not all(p.is_file() for p in paths.values()):
        return None
    return {name: _read_yaml_file(path) or {} for name, path in paths.items()}


def snapshot_workspace(ws) -> dict[str, bytes]:
    """Every file in the workspace, keyed by relative path."""
    ws = Path(ws)
    out = {}
    if not ws.exists():
        return out
    for path in ws.rglob("*"):
        if path.is_file():
            out[str(path.relative_to(ws))] = path.read_bytes()
    return out


def restore_workspace(ws, snapshot: dict[str, bytes], *, keep_draft: bool = False) -> None:
    """Put the workspace back to a snapshot. NeedsAnswers may keep a rewritten draft.json."""
    ws = Path(ws)
    current = {str(path.relative_to(ws)) for path in ws.rglob("*") if path.is_file()} if ws.exists() else set()
    for rel in current - set(snapshot):
        if keep_draft and rel == "draft.json":
            continue
        (ws / rel).unlink()
    for rel, data in snapshot.items():
        if keep_draft and rel == "draft.json":
            continue
        path = ws / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def confirm_with_rollback(ws, snapshot: dict[str, bytes], run):
    """Run confirm; on failure restore the workspace. NeedsAnswers may leave only draft.json changed."""
    try:
        return run()
    except Exception as exc:
        from .intake import NeedsAnswers
        restore_workspace(ws, snapshot, keep_draft=isinstance(exc, NeedsAnswers))
        raise


def _answer_present(answers: dict | None, key: str) -> bool:
    if not isinstance(answers, dict) or key not in answers:
        return False
    val = answers[key]
    return val not in (None, "")


def _answers_equal(left, right) -> bool:
    """Same answer even when the spelling differs, such as '0.5' and 0.5."""
    if left == right:
        return True
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        return list(left) == list(right)
    if isinstance(left, (dict, list, tuple)) or isinstance(right, (dict, list, tuple)):
        return False
    if left in (None, "") or right in (None, ""):
        return False
    try:
        return float(left) == float(right)
    except (TypeError, ValueError):
        return False


def load_last_confirm_answers(ws, *, old_route: bool) -> tuple[dict | None, bool]:
    """Last answered confirm input, and whether this workspace can be compared with it.

    Multi-table and the single-table new route read intake.json. The old single-table route
    reads confirm_input.json. A missing record means the workspace cannot be compared.
    """
    ws = Path(ws)
    if old_route:
        path = ws / "confirm_input.json"
        if not path.is_file():
            return None, False
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, TypeError):
            return None, False
        if isinstance(data, dict) and isinstance(data.get("answers"), dict):
            return data["answers"], True
        if isinstance(data, dict):
            return data, True
        return None, False
    path = ws / "intake.json"
    if not path.is_file():
        return None, False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return None, False
    if not isinstance(data, dict):
        return None, False
    if isinstance(data.get("last_answers"), dict):
        return data["last_answers"], True
    if isinstance(data.get("answers"), dict):
        return data["answers"], True
    return None, False


def _explicit_measure_roles(answers: dict | None) -> dict:
    """Roles this answer set named: measure_roles entries, and role:<column> answers."""
    out = {}
    if not isinstance(answers, dict):
        return out
    given = answers.get("measure_roles")
    if isinstance(given, dict):
        for col, role in given.items():
            if role not in (None, ""):
                out[col] = role
    for key, val in answers.items():
        if str(key).startswith("role:") and "." not in str(key) and val not in (None, ""):
            out[str(key)[5:]] = val
    return out


def _selected_measure_columns(this: dict | None, last: dict | None) -> list:
    """Columns chosen this time, or last time when this confirm did not answer measure_columns."""
    src = this if _answer_present(this, "measure_columns") else last
    cols = (src or {}).get("measure_columns") if isinstance(src, dict) else None
    if not isinstance(cols, list):
        return []
    return [c for c in cols if c]


def kept_measure_roles(this: dict | None, last: dict | None) -> dict:
    """This confirm's explicit roles win; unanswered selected columns keep the last role; unselected columns drop."""
    selected = _selected_measure_columns(this, last)
    explicit = _explicit_measure_roles(this)
    previous = _explicit_measure_roles(last)
    if not selected:
        out = dict(previous)
        out.update(explicit)
        return out
    out = {}
    for col in selected:
        if col in explicit:
            out[col] = explicit[col]
        elif col in previous:
            out[col] = previous[col]
    return out


def merge_last_answers(prev: dict | None, this: dict) -> dict:
    """Keep the last explicit answer for every item; this confirm only replaces items it answered."""
    out = dict(prev or {})
    for key, val in (this or {}).items():
        if key == "_via":
            out[key] = val
            continue
        if val in (None, ""):
            continue
        out[key] = val
    if prev or _answer_present(this, "measure_roles") or _explicit_measure_roles(this) or _answer_present(this, "measure_columns"):
        kept = kept_measure_roles(this, prev)
        if kept or (isinstance(prev, dict) and isinstance(prev.get("measure_roles"), dict)) or _answer_present(this, "measure_columns"):
            out["measure_roles"] = kept
    return out


def fill_unanswered_from_last(this: dict, last: dict | None, comparable: bool, old_four: dict | None) -> dict:
    """Unanswered items keep the last answer (or, when nothing can be compared, the current value)."""
    gen = dict(this or {})
    if last and comparable:
        for key, val in last.items():
            if key in _NO_FILL_FROM_LAST or str(key).startswith("role:"):
                continue
            if key not in gen or gen[key] in (None, ""):
                gen[key] = val
        kept = kept_measure_roles(this, last)
        if kept:
            gen["measure_roles"] = kept
        elif "measure_roles" in gen and not _explicit_measure_roles(this):
            gen.pop("measure_roles", None)
        return gen
    if old_four and not comparable:
        model = old_four.get("model.yaml") or {}
        if ("dimensions" not in gen or gen.get("dimensions") in (None, "")) and model.get("dimensions"):
            gen["dimensions"] = list(model["dimensions"])
        if ("north_star" not in gen or gen.get("north_star") in (None, "")) and model.get("north_star"):
            gen["north_star"] = model["north_star"]
    return gen


def _note(problems, lang, zh, en):
    problems.append(zh if lang == "zh" else en)


def _later_confirmed(entry) -> bool:
    if not isinstance(entry, dict):
        return False
    src = entry.get("source") or {}
    if entry.get("history"):
        return True
    if entry.get("status") == "confirmed" and src.get("kind") == "user" and src.get("quote"):
        return True
    return False


def _ids_of(items) -> set:
    out = set()
    for item in items or []:
        if isinstance(item, dict) and item.get("id"):
            out.add(item["id"])
    return out


def _bring_list(new_items, old_items):
    """Keep every later list entry; refresh confirm-generated ones, keep later confirmation on the same id."""
    new_items = list(new_items or [])
    old_items = list(old_items or [])
    by_id = {x.get("id"): i for i, x in enumerate(new_items) if isinstance(x, dict) and x.get("id")}
    seen = set(by_id)
    for old in old_items:
        if not isinstance(old, dict) or not old.get("id"):
            if old not in new_items:
                new_items.append(old)
            continue
        oid = old["id"]
        if oid not in seen:
            new_items.append(old)
            seen.add(oid)
        elif _later_confirmed(old):
            new_items[by_id[oid]] = old
    return new_items


def _mentioned_dims(obj, dims: set, columns: set) -> set:
    found = set()

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in dims or k in columns:
                    found.add(k)
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, str):
            if ":" in x:
                head = x.split(":", 1)[0]
                if head in dims or head in columns:
                    found.add(head)
            elif x in dims or x in columns:
                found.add(x)

    walk(obj)
    return found


def keep_later_confirm_records(ws, old_four, this_answers, last_answers, comparable, lang) -> list[str]:
    """After confirm rewrites the four files, put back what confirm itself did not generate.

    Confirm-generated items follow the answer comparison: a different answer this time wins;
    the same answer keeps a later-changed current value; an unanswered item keeps the old value.
    When the last answers cannot be compared, items present in this input win and the rest stay.
    """
    ws = Path(ws)
    problems: list[str] = []
    if not old_four:
        return problems

    project = _read_yaml_file(ws / "project.yaml") or {}
    model = _read_yaml_file(ws / "model.yaml") or {}
    rules = _read_yaml_file(ws / "rules.yaml") or {}
    world = _read_yaml_file(ws / "world.yaml") or {}
    old_project = old_four.get("project.yaml") or {}
    old_model = old_four.get("model.yaml") or {}
    old_rules = old_four.get("rules.yaml") or {}
    old_world = old_four.get("world.yaml") or {}

    this_answers = this_answers or {}
    last_answers = last_answers or {}

    def this_has(key):
        return _answer_present(this_answers, key)

    def last_has(key):
        return comparable and _answer_present(last_answers, key)

    def same_as_last(key):
        return last_has(key) and this_has(key) and _answers_equal(this_answers.get(key), last_answers.get(key))

    def this_changed(key):
        if not this_has(key):
            return False
        if not comparable:
            return True
        if not last_has(key):
            return True
        return not _answers_equal(this_answers.get(key), last_answers.get(key))

    # --- project: keys confirm does not write ---
    for key, val in old_project.items():
        if key not in _CONFIRM_PROJECT_KEYS:
            project[key] = val

    # --- model: later keys, then confirm-generated records that were confirmed later ---
    for key, val in old_model.items():
        if key not in _CONFIRM_MODEL_KEYS and key != "card_approval":
            model[key] = val

    measures_same = (not this_changed("measure_columns") and not this_changed("measure_roles")
                     and not any(this_changed(k) for k in this_answers if str(k).startswith("role:")))
    dims_same = not this_changed("dimensions")
    north_same = not this_changed("north_star")

    if measures_same:
        old_metrics = old_model.get("metrics") or {}
        new_metrics = model.get("metrics") or {}
        for name, old_m in old_metrics.items():
            if name in new_metrics and _later_confirmed(old_m):
                new_metrics[name] = old_m
        model["metrics"] = new_metrics
        if old_model.get("identities") and measures_same and dims_same:
            # identities confirmed with a metric stay with that confirmation
            old_ids = {x.get("id"): x for x in (old_model.get("identities") or []) if isinstance(x, dict)}
            merged_ids = []
            for ident in model.get("identities") or []:
                prev = old_ids.get(ident.get("id")) if isinstance(ident, dict) else None
                merged_ids.append(prev if prev and _later_confirmed(prev) else ident)
            model["identities"] = merged_ids

    if dims_same:
        old_pri = old_model.get("priorities") or {}
        new_pri = model.get("priorities") or {}
        for metric, old_p in old_pri.items():
            if metric in new_pri and _later_confirmed(old_p):
                new_pri[metric] = old_p
        model["priorities"] = new_pri
        if old_model.get("dimensions") and not this_has("dimensions"):
            model["dimensions"] = old_model["dimensions"]

    if north_same and not this_has("north_star") and old_model.get("north_star"):
        model["north_star"] = old_model["north_star"]
    elif same_as_last("north_star") and old_model.get("north_star") not in (None, model.get("north_star")):
        kept = old_model.get("north_star")
        model["north_star"] = kept
        _note(problems, lang,
              f"本次北极星答案与上次相同，但工作区现值后来改过，保留 north_star={kept}，没有盖回这次答案。",
              f"The north_star answer is the same as last time, but the workspace value was changed later, so north_star={kept} was kept and not overwritten.")
    elif (not comparable) and this_has("north_star") and old_model.get("north_star") not in (None, model.get("north_star")):
        if old_model.get("north_star") != model.get("north_star"):
            _note(problems, lang,
                  f"北极星按本次答案写成『{model.get('north_star')}』，原先工作区里是『{old_model.get('north_star')}』。",
                  f"north_star was written from this answer as '{model.get('north_star')}'; the workspace had '{old_model.get('north_star')}'.")

    # card_approval: keep only when the approved definition answers did not change
    approval = old_model.get("card_approval")
    definition_changed = any(this_changed(k) for k in _DEFINITION_ANSWER_KEYS) or any(
        this_changed(k) for k in this_answers if str(k).startswith("role:") or str(k).startswith("kind:")
    )
    if approval:
        if definition_changed:
            model.pop("card_approval", None)
            _note(problems, lang,
                  "这次 confirm 改了已批准的内容，原先的 card_approval 已作废，不能挂到新内容上。请再运行 confirm-card 重新批准。",
                  "This confirm changed the approved content, so the previous card_approval was dropped and is not attached to the new content. Run confirm-card to approve the card again.")
        else:
            model["card_approval"] = approval

    # --- rules: threshold comparison, and any later-changed param confirm does not ask ---
    new_params = (rules.get("params") or {})
    old_params = (old_rules.get("params") or {})
    thr_name = "single_point_min_share"
    old_thr = old_params.get(thr_name)
    new_thr = new_params.get(thr_name)
    if old_thr is not None:
        if not comparable:
            if this_has("single_point_share"):
                if old_thr != new_thr:
                    _note(problems, lang,
                          f"没有上次 confirm 的输入记录，阈值 single_point_min_share 按本次答案写成 {new_thr.get('value') if isinstance(new_thr, dict) else new_thr}，原先现值是 {old_thr.get('value') if isinstance(old_thr, dict) else old_thr}。",
                          f"No previous confirm input is recorded, so single_point_min_share was written from this answer as {new_thr.get('value') if isinstance(new_thr, dict) else new_thr}; the current value was {old_thr.get('value') if isinstance(old_thr, dict) else old_thr}.")
            else:
                new_params[thr_name] = old_thr
                _note(problems, lang,
                      f"没有上次 confirm 的输入记录，本次没有回答阈值，保留现值 single_point_min_share={old_thr.get('value') if isinstance(old_thr, dict) else old_thr}。",
                      f"No previous confirm input is recorded and this confirm did not answer the threshold, so the current single_point_min_share={old_thr.get('value') if isinstance(old_thr, dict) else old_thr} was kept.")
        elif not this_has("single_point_share"):
            new_params[thr_name] = old_thr
        elif not last_has("single_point_share"):
            # last never stored this item; this explicit answer wins, and both values are named
            if old_thr != new_thr:
                _note(problems, lang,
                      f"上次没有存过阈值答案，本次明确回答后按本次写成 {new_thr.get('value') if isinstance(new_thr, dict) else new_thr}，改前现值是 {old_thr.get('value') if isinstance(old_thr, dict) else old_thr}。",
                      f"The previous confirm record never stored a threshold answer, so this explicit answer wrote single_point_min_share={new_thr.get('value') if isinstance(new_thr, dict) else new_thr}; the value before this confirm was {old_thr.get('value') if isinstance(old_thr, dict) else old_thr}.")
        elif this_changed("single_point_share"):
            pass
        elif old_thr != new_thr:
            new_params[thr_name] = old_thr
            _note(problems, lang,
                  f"本次阈值答案与上次相同，但工作区现值后来改过，保留 single_point_min_share={old_thr.get('value') if isinstance(old_thr, dict) else old_thr}，没有盖回这次答案。",
                  f"The threshold answer is the same as last time, but the workspace value was changed later, so single_point_min_share={old_thr.get('value') if isinstance(old_thr, dict) else old_thr} was kept and not overwritten.")
    for name, old_p in old_params.items():
        if name == thr_name:
            continue
        if name not in new_params or old_p != new_params.get(name):
            # confirm rewrites defaults; a later correction of another param stays
            if old_p != defaults.rules()["params"].get(name):
                new_params[name] = old_p
    rules["params"] = new_params
    for key, val in old_rules.items():
        if key not in rules:
            rules[key] = val

    # --- world: later lists, aliases, extra keys ---
    for bucket in _CONFIRM_WORLD_LISTS:
        brought = _bring_list(world.get(bucket), old_world.get(bucket))
        if bucket in ("findings", "candidates") and not brought and bucket not in old_world:
            world.pop(bucket, None)
            continue
        world[bucket] = brought
    world["relations"] = _bring_list(world.get("relations"), old_world.get("relations"))
    old_ents = {e.get("id"): e for e in (old_world.get("entities") or []) if isinstance(e, dict)}
    merged_ents = []
    for ent in world.get("entities") or []:
        prev = old_ents.get(ent.get("id")) if isinstance(ent, dict) else None
        if prev:
            kept = dict(ent)
            for extra in ("aliases", "alias_sources", "history"):
                if extra in prev:
                    kept[extra] = prev[extra]
            merged_ents.append(kept)
        else:
            merged_ents.append(ent)
    # entities confirm no longer generates (a dropped dimension) stay only if they carry later records
    new_ent_ids = {e.get("id") for e in merged_ents if isinstance(e, dict)}
    for eid, prev in old_ents.items():
        if eid not in new_ent_ids and (prev.get("aliases") or prev.get("history") or _later_confirmed(prev)):
            merged_ents.append(prev)
    world["entities"] = merged_ents
    for key, val in old_world.items():
        if key not in world:
            world[key] = val

    # --- items this input did not name, when last answers cannot be compared ---
    if not comparable:
        for key, val in old_model.items():
            if key not in _CONFIRM_MODEL_KEYS and key in model:
                _note(problems, lang,
                      f"没有上次 confirm 的输入记录，本次输入没有『{key}』，保留了工作区现值。",
                      f"No previous confirm input is recorded and this input did not name '{key}', so the current value was kept.")
        if old_model.get("scopes") and "scopes" not in (this_answers or {}):
            if not any("scopes" in p or "范围" in p for p in problems):
                _note(problems, lang,
                      "没有上次 confirm 的输入记录，本次输入没有范围，保留了工作区里的 scopes。",
                      "No previous confirm input is recorded and this input did not name scopes, so the current scopes were kept.")

    # --- conflicts: brought-back records that name a dimension or column this confirm dropped ---
    current_dims = set((model.get("dimensions") or {}).keys())
    current_cols = set(current_dims)
    for spec in (model.get("measures") or {}).values():
        if isinstance(spec, dict) and spec.get("column"):
            current_cols.add(spec["column"])
    universe = current_dims | current_cols | set((old_model.get("dimensions") or {}).keys())

    def flag_conflict(label, obj):
        refs = _mentioned_dims(obj, universe, universe)
        missing = sorted(x for x in refs if x not in current_dims and x not in current_cols)
        if missing:
            _note(problems, lang,
                  f"带回的『{label}』引用了这次没有的列或维度：{', '.join(missing)}。条目原样保留。",
                  f"Brought-back '{label}' refers to a column or dimension that this confirm dropped: {', '.join(missing)}. The entry was kept as it was.")

    for sid, scope in (model.get("scopes") or {}).items():
        flag_conflict(f"scope:{sid}", scope)
    for fid, fam in (model.get("families") or {}).items():
        flag_conflict(f"family:{fid}", fam)
    for col in (model.get("dimension_fields") or {}):
        if col not in current_dims and col not in current_cols:
            flag_conflict(f"dimension_fields:{col}", {"column": col})
    for bucket in ("mechanisms", "events", "actions", "findings", "candidates"):
        for item in world.get(bucket) or []:
            if isinstance(item, dict):
                flag_conflict(f"{bucket}:{item.get('id')}", item)

    conflict_named = any("dropped" in p or "这次没有的列或维度" in p for p in problems)
    if conflict_named:
        _note(problems, lang,
              "解法：重新运行 confirm，把这次去掉的维度选回来；或用 correct 并给出用户原话，重写该条目，使它不再引用被去掉的列或维度。",
              "Solution: run confirm again and select the dropped dimension(s); or use correct with the user's own words to rewrite the entry so it no longer names the dropped column or dimension.")
        if approval and definition_changed:
            _note(problems, lang,
                  "批准已作废，解开冲突后请再运行 confirm-card 重新批准。",
                  "The previous approval was dropped; after the conflict is cleared, run confirm-card to approve the card again.")

    _dump(ws / "project.yaml", project)
    _dump(ws / "model.yaml", model)
    _dump(ws / "rules.yaml", rules)
    _dump(ws / "world.yaml", world)
    return problems


def write_confirm_input(ws, answers: dict, last: dict | None) -> None:
    """Old single-table route: store the merged last answers after a successful confirm."""
    payload = {"answers": merge_last_answers(last, answers)}
    (Path(ws) / "confirm_input.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1, default=str), encoding="utf-8")


def confirm(workspace, answers: dict, today: dt.date | None = None) -> dict:
    """Turn the user's answers into project.yaml, model.yaml, rules.yaml and world.yaml."""
    ws = Path(workspace)
    snap = snapshot_workspace(ws)
    return confirm_with_rollback(ws, snap, lambda: _confirm_unwrapped(ws, answers, today))


def _confirm_unwrapped(workspace, answers: dict, today: dt.date | None = None) -> dict:
    """Turn the user's answers into project.yaml, model.yaml, rules.yaml and world.yaml."""
    ws = Path(workspace)
    old_four = snapshot_four(ws)
    last_answers, comparable = load_last_confirm_answers(ws, old_route=True)
    raw_answers = dict(answers)
    answers = fill_unanswered_from_last(raw_answers, last_answers, comparable, old_four)
    draft = json.loads((ws / "draft.json").read_text(encoding="utf-8"))
    lang = draft["language"]
    today = (today or dt.date.today()).isoformat()
    said = {"kind": "user", "date": today}
    df, _ = load_table(Path(draft["data"]))
    date_cols = [p["column"] for p in draft["profile"] if p["shape"] == "date"]
    date_col = answers.get("date_column") or (date_cols[0] if len(date_cols) == 1 else None)
    if not date_col:
        raise ValueError("answer 'date_column' first: there is no single date column")
    dims = [d for d in answers.get("dimensions", [])]
    id_col = answers.get("order_id") if answers.get("order_id") not in (None, "none") else None
    roles = {q["column"]: answers.get(q["id"]) for q in draft["questions"] if q["id"].startswith("role:")}
    missing = [c for c, r in roles.items() if r is None]
    if missing:
        raise ValueError(f"answer what these columns are first: {', '.join(missing)}")

    source = {**draft["source"], "path": draft["data"], "date_columns": [date_col]}
    if id_col and df[id_col].notna().all() and df[id_col].is_unique:
        # the user named the column as the order id, and the data confirms one row per value: a key to check
        source["key"] = id_col
    project = {"name": Path(draft["data"]).stem, "language": lang, "sources": {"data": source}}
    q = closed_block(answers, draft.get("quiet_weekdays", []), said, today)
    if q:
        project["quality"] = q
    _dump(ws / "project.yaml", project)

    specs = [with_count({"column": col, "role": role, "source": "data", "date": date_col, "dimensions": dims}, df, source.get("key"))
             for col, role in roles.items()]
    id_spec = None
    if id_col:
        add = _additive_dims(df, id_col, dims)
        id_spec = {"column": id_col, "source": "data", "date": date_col, "dimensions": add}
    names = name_map(draft["profile"], answers)
    project["columns"] = {c: n for c, n in names.items()}
    _dump(ws / "project.yaml", project)
    has_visits_role = any(sp.get("role") == "visits" for sp in specs)
    has_records_role = any(sp.get("role") == "records" for sp in specs)
    records_as_visits = not has_visits_role and has_records_role
    visit_specs = [sp for sp in specs if sp.get("role") == "visits"]
    skip_conversion = False
    conversion_denominator = None
    if id_spec and visit_specs:
        decision = resolve_conversion_denominator(
            visit_specs, id_spec, {"data": df},
            answer=answers.get("conversion_denominator"), lang=lang, all_specs=specs)
        if decision["action"] == "ask":
            apply_follow_up_question(draft, decision["question"])
            (ws / "draft.json").write_text(json.dumps(draft, ensure_ascii=False, indent=1, default=str),
                                           encoding="utf-8")
            # Lazy import: intake imports draft at module load; NeedsAnswers lives on intake for the CLI.
            from .intake import NeedsAnswers
            raise NeedsAnswers(decision["message"], ["conversion_denominator"], [decision["question"]])
        if decision["action"] == "skip":
            skip_conversion = True
        elif decision["action"] == "use":
            conversion_denominator = decision["metric_id"]
    measures, metrics, identities, by_role = build_metrics(
        specs, id_spec, answers.get("template", "orders"), said, names,
        records_as_visits=records_as_visits,
        conversion_denominator=conversion_denominator, skip_conversion=skip_conversion)
    north = answers.get("north_star") if answers.get("north_star") in metrics else by_role.get("amount") or next(iter(metrics), None)
    model = {"north_star": north, "measures": measures, "metrics": metrics, "identities": identities,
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
        vals = df[d].dropna().unique()
        if len(vals) > MAX_DIM_VALUES:
            continue
        for v in sorted(map(str, vals)):
            entities.append({"id": f"{d}:{v}", "type": d, "dimension": d, "key": v, "label": v,
                             "source": {"kind": "data"}, "status": "confirmed"})
    ids = {e["id"] for e in entities}
    from .workspace import ACCEPT_ALL_CONFIRMS
    via_map = answers.get("_via") or {}
    for f in draft["belongs_to"]:
        qid = f"belongs:{f['child']}>{f['parent']}"
        if answers.get(qid) != "yes" or f["child"] not in dims or f["parent"] not in dims:
            continue
        bulk = via_map.get(qid) == "bulk_accept" and not ACCEPT_ALL_CONFIRMS
        rel_status = "proposed" if bulk else "confirmed"
        rel_note = "accepted in bulk" if bulk else "confirmed by the user"
        for c, p in df[[f["child"], f["parent"]]].dropna().drop_duplicates().itertuples(index=False):
            a, b = f"{f['child']}:{c}", f"{f['parent']}:{p}"
            if a in ids and b in ids:
                relations.append({"id": f"rel:{a}>{b}", "subject": a, "predicate": "belongs_to", "object": b,
                                  "source": {"kind": "data", "note": rel_note}, "status": rel_status})
    _dump(ws / "world.yaml", {"entities": entities, "relations": relations, "mechanisms": [], "events": [], "actions": []})
    problems = keep_later_confirm_records(ws, old_four, raw_answers, last_answers, comparable, lang)
    write_confirm_input(ws, raw_answers, last_answers)
    from . import explore
    out = {"north_star": north, "metrics": list(metrics), "dimensions": dims, "first_run": first_run(ws, north),
           "next": explore.next_after_intake_confirm(lang, ws)}
    if problems:
        out["problems"] = problems
    return out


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
