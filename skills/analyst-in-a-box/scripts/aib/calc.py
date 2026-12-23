"""Fixed-header calculator entry: scripts as tools.

Input is a table with a documented Chinese header. Output is numbers (or
format-error messages) only — no judgment, ranking, or suggestions.
Arithmetic is delegated to ``aib.ops``; this module only parses, maps, and
relabels.
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any, Iterable

from .ops import additive as op_additive
from .ops import divisive as op_divisive
from .ops import growth_accounting as op_growth
from .ops import multiplicative as op_multiplicative
from .ops import pvm as op_pvm
from .ops import second_order as op_second
from .ops.common import safe_div, share


class CalcFormatError(Exception):
    """Input table does not match the fixed header or cell rules."""

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


# --- header sets (exact Chinese names) ---------------------------------------

ADD_ONE = ("维度", "维度值", "基期", "当期")
ADD_TWO = ("维度1", "维度值1", "维度2", "维度值2", "基期", "当期")
RATIO_ONE = ("维度", "维度值", "基期分子", "基期分母", "当期分子", "当期分母")
RATIO_TWO = ("维度1", "维度值1", "维度2", "维度值2", "基期分子", "基期分母", "当期分子", "当期分母")
MUL_COLS = ("因子名称", "基期", "当期")
PVM_COLS = ("品项", "基期数量", "基期金额", "当期数量", "当期金额")
SO_TIME = ("维度", "维度值", "窗口1基期", "窗口1当期", "窗口2基期", "窗口2当期")
SO_SIDES = ("维度", "维度值", "A侧基期", "A侧当期", "B侧基期", "B侧当期")
GROWTH_REQ = ("实体编号", "基期", "当期")
GROWTH_OPT = ("更早是否活跃",)

# Keys stripped from operator output (judgment / ranking — forbidden here).
_STRIP = {
    "top1_key", "top1_share", "top1_abs_share", "top2_cum_abs_share",
    "same_direction_share", "larger_effect", "dominant_factor", "dominant_share",
    "structure_share", "rate_share", "interaction_share", "mix_share",
    "performance_share", "top_price_key",
}


def _missing_msg(missing: Iterable[str]) -> str:
    return "missing required column(s): " + ", ".join(missing)


def _require_columns(rows: list[dict], required: tuple[str, ...]) -> None:
    if not rows:
        raise CalcFormatError("empty table: no data rows")
    present = set()
    for r in rows:
        present.update(k for k in r if k is not None and str(k) != "")
    missing = [c for c in required if c not in present]
    if missing:
        raise CalcFormatError(_missing_msg(missing))


def _pick_header(rows: list[dict], options: list[tuple[str, ...]]) -> tuple[str, ...]:
    """Choose the first header set whose required columns are all present.

    If none match, report missing columns against the best (fewest missing) option.
    """
    if not rows:
        raise CalcFormatError("empty table: no data rows")
    present = set()
    for r in rows:
        present.update(k for k in r if k is not None and str(k) != "")
    best = None
    best_missing = None
    for req in options:
        missing = [c for c in req if c not in present]
        if not missing:
            return req
        if best_missing is None or len(missing) < len(best_missing):
            best, best_missing = req, missing
    raise CalcFormatError(_missing_msg(best_missing or list(options[0])))


def _is_blank(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, str) and v.strip() == "":
        return True
    return False


def _parse_number(v: Any, *, row_index: int, column: str) -> float | None:
    """Parse a numeric cell. Blank -> None. Non-numeric string -> format error.

    ``row_index`` is 1-based data row number (first data row is 1).
    """
    if _is_blank(v):
        return None
    if isinstance(v, bool):
        raise CalcFormatError(f"row {row_index} column {column}: non-numeric value {v!r}")
    if isinstance(v, (int, float)):
        if isinstance(v, float) and not math.isfinite(v):
            raise CalcFormatError(f"row {row_index} column {column}: non-numeric value {v!r}")
        return float(v)
    s = str(v).strip()
    try:
        return float(s)
    except ValueError as exc:
        raise CalcFormatError(f"row {row_index} column {column}: non-numeric value {v!r}") from exc


def _parse_boolish(v: Any) -> bool:
    if v is True or v is False:
        return bool(v)
    if _is_blank(v):
        return False
    s = str(v).strip().lower()
    return s in ("1", "true", "yes", "y", "是", "真")


def _row_fully_blank(row: dict, columns: tuple[str, ...]) -> bool:
    return all(_is_blank(row.get(c)) for c in columns)


def _validate_rows(rows: list[dict], columns: tuple[str, ...], numeric: tuple[str, ...]) -> list[dict]:
    """Return rows with numeric columns parsed (blank -> None). Reject empty / bad cells."""
    if not rows:
        raise CalcFormatError("empty table: no data rows")
    out = []
    for i, raw in enumerate(rows, start=1):
        if _row_fully_blank(raw, columns):
            # name the first required column for the message
            raise CalcFormatError(f"row {i} column {columns[0]}: fully blank row")
        parsed = dict(raw)
        for col in numeric:
            parsed[col] = _parse_number(raw.get(col), row_index=i, column=col)
        out.append(parsed)
    return out


def _excess_multiple(contrib_abs: float | None, base_share: float | None) -> tuple[float | None, bool]:
    """Same definition as explanation_cells.cell_numbers: contrib / base_share when base_share > 0."""
    if contrib_abs is not None and base_share is not None and base_share > 0:
        return contrib_abs / base_share, True
    return None, False


def _load_table(source: str | Path | list[dict]) -> list[dict]:
    if isinstance(source, list):
        return [dict(r) for r in source]
    path = Path(source)
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json" or text.lstrip().startswith("["):
        data = json.loads(text)
        if not isinstance(data, list):
            raise CalcFormatError("JSON input must be a list of row objects")
        return [dict(r) for r in data]
    # CSV
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        return [dict(r) for r in reader]


# --- public calculators ------------------------------------------------------

def additive(rows: list[dict]) -> dict:
    header = _pick_header(rows, [ADD_TWO, ADD_ONE])
    two = header is ADD_TWO
    numeric = ("基期", "当期")
    rows = _validate_rows(rows, header, numeric)

    meta = []
    segments: dict[Any, tuple] = {}
    for i, r in enumerate(rows):
        if two:
            meta.append({
                "维度1": r.get("维度1"), "维度值1": r.get("维度值1"),
                "维度2": r.get("维度2"), "维度值2": r.get("维度值2"),
            })
        else:
            meta.append({"维度": r.get("维度"), "维度值": r.get("维度值")})
        segments[i] = (r["基期"], r["当期"])

    raw = op_additive.decompose(segments)
    by_key = {int(s["key"]): s for s in raw["segments"]}
    total_delta = raw["total_delta"]
    total_base = raw["total_base"]
    total_cur = raw["total_cur"]
    abs_sum = math.fsum(abs(by_key[i]["delta"]) for i in range(len(rows)))

    out_rows = []
    for i, m in enumerate(meta):
        s = by_key[i]
        delta = s["delta"]
        contrib = share(delta, total_delta)  # signed
        abs_share = safe_div(abs(delta), abs_sum)
        base_share = safe_div(s["base"], total_base) if total_base else None
        cur_share = safe_div(s["cur"], total_cur) if total_cur else None
        share_change = None
        if base_share is not None and cur_share is not None:
            share_change = cur_share - base_share
        excess, share_defined = _excess_multiple(abs_share, base_share)
        row = {
            **m,
            "变化量": delta,
            "贡献度": contrib,
            "绝对变动占比": abs_share,
            "基期占比": base_share,
            "当期占比": cur_share,
            "占比变化": share_change,
            "超额倍数": excess,
            "share_defined": share_defined,
        }
        out_rows.append(row)

    return {
        "总基期": total_base,
        "总当期": total_cur,
        "总变化量": total_delta,
        "总增速": raw["total_growth"],
        "行数": len(out_rows),
        "closed": raw["closed"],
        "closure_gap": raw["closure_gap"],
        "rows": out_rows,
    }


def ratio(rows: list[dict], *, mode: str, relative: bool) -> dict:
    if mode not in ("three_term", "two_term"):
        raise CalcFormatError("mode must be three_term or two_term")
    header = _pick_header(rows, [RATIO_TWO, RATIO_ONE])
    two = header is RATIO_TWO
    numeric = ("基期分子", "基期分母", "当期分子", "当期分母")
    rows = _validate_rows(rows, header, numeric)

    meta = []
    segments: dict[Any, tuple] = {}
    for i, r in enumerate(rows):
        if two:
            meta.append({
                "维度1": r.get("维度1"), "维度值1": r.get("维度值1"),
                "维度2": r.get("维度2"), "维度值2": r.get("维度值2"),
            })
        else:
            meta.append({"维度": r.get("维度"), "维度值": r.get("维度值")})
        segments[i] = (r["基期分子"], r["基期分母"], r["当期分子"], r["当期分母"])

    raw = op_divisive.decompose(segments, mode=mode, relative=relative)
    by_key = {int(s["key"]): s for s in raw["segments"]}
    dR = raw["rate_delta"]
    abs_sum = math.fsum(abs(by_key[i]["total"]) for i in range(len(rows)))

    out_rows = []
    for i, m in enumerate(meta):
        s = by_key[i]
        total = s["total"]
        abs_share = safe_div(abs(total), abs_sum)
        base_share = s.get("weight_base")
        cur_share = s.get("weight_cur")
        share_change = None
        if base_share is not None and cur_share is not None:
            share_change = cur_share - base_share
        excess, share_defined = _excess_multiple(abs_share, base_share)
        out_rows.append({
            **m,
            "基期比率": s.get("rate_base"),
            "当期比率": s.get("rate_cur"),
            "基期权重": base_share,
            "当期权重": cur_share,
            "结构项": s["structure"],
            "比率项": s["rate"],
            "交互项": s["interaction"],
            "合计": total,
            "占总变化的比例": share(total, dR),
            "超额倍数": excess,
            "占比变化": share_change,
            "绝对变动占比": abs_share,
            "share_defined": share_defined,
        })

    return {
        "基期总比率": raw["rate_base"],
        "当期总比率": raw["rate_cur"],
        "总变化": dR,
        "结构合计": raw["structure_total"],
        "比率合计": raw["rate_total"],
        "交互合计": raw["interaction_total"],
        "mode": mode,
        "relative": relative,
        "closed": raw["closed"],
        "closure_gap": raw["closure_gap"],
        "rows": out_rows,
    }


def multiplicative(rows: list[dict], *, method: str | None = None) -> dict:
    if method is None or method not in ("auto", "lmdi", "shapley"):
        raise CalcFormatError("missing required parameter: method")
    _require_columns(rows, MUL_COLS)
    rows = _validate_rows(rows, MUL_COLS, ("基期", "当期"))
    base, cur = {}, {}
    for r in rows:
        name = r.get("因子名称")
        if _is_blank(name):
            raise CalcFormatError("row missing 因子名称")
        key = str(name)
        if key in base:
            raise CalcFormatError(f"duplicate 因子名称: {key}")
        # Blank stays None in the parsed table; ops decide how to treat nulls (Card 13).
        base[key] = r["基期"]
        cur[key] = r["当期"]

    raw = op_multiplicative.decompose(base, cur, method=method)
    factors = [
        {
            "因子名称": f["factor"],
            "基期": f["base"],
            "当期": f["cur"],
            "contribution": f["contribution"],
            "share": f["share"],
            "growth": f["growth"],
        }
        for f in raw["factors"]
    ]
    return {
        "基期总值": raw["y_base"],
        "当期总值": raw["y_cur"],
        "总变化": raw["y_delta"],
        "总增速": raw["y_growth"],
        "method": raw["method"],
        "closed": raw["closed"],
        "closure_gap": raw["closure_gap"],
        "factors": factors,
    }


def pvm(rows: list[dict]) -> dict:
    _require_columns(rows, PVM_COLS)
    rows = _validate_rows(rows, PVM_COLS, ("基期数量", "基期金额", "当期数量", "当期金额"))
    meta = []
    segments: dict[Any, tuple] = {}
    for i, r in enumerate(rows):
        meta.append({"品项": r.get("品项")})
        segments[i] = (r["基期数量"], r["基期金额"], r["当期数量"], r["当期金额"])
    raw = op_pvm.decompose(segments)
    by_key = {int(s["key"]): s for s in raw["segments"]}
    detail = []
    for i, m in enumerate(meta):
        s = by_key[i]
        detail.append({
            **m,
            "volume": s["volume"],
            "mix": s["mix"],
            "price": s["price"],
            "new": s["new"],
            "gone": s["gone"],
            "total": s["total"],
            "share": s["share"],
        })
    return {
        "销量效应合计": raw["volume_total"],
        "结构效应合计": raw["mix_total"],
        "价格效应合计": raw["price_total"],
        "新增合计": raw["new_total"],
        "消失合计": raw["gone_total"],
        "closed": raw["closed"],
        "closure_gap": raw["closure_gap"],
        "rows": detail,
    }


def second_order(rows: list[dict]) -> dict:
    header = _pick_header(rows, [SO_TIME, SO_SIDES])
    if header is SO_TIME:
        numeric = ("窗口1基期", "窗口1当期", "窗口2基期", "窗口2当期")
        rows = _validate_rows(rows, header, numeric)
        w1, w2, meta = {}, {}, []
        for i, r in enumerate(rows):
            meta.append({"维度": r.get("维度"), "维度值": r.get("维度值")})
            w1[i] = (r["窗口1基期"], r["窗口1当期"])
            w2[i] = (r["窗口2基期"], r["窗口2当期"])
        raw = op_second.across_time(w1, w2)
        by_key = {int(s["key"]): s for s in raw["segments"]}
        out_rows = []
        for i, m in enumerate(meta):
            s = by_key[i]
            out_rows.append({
                **m,
                "contrib_w1": s["contrib_w1"],
                "contrib_w2": s["contrib_w2"],
                "change": s["change"],
                "share": s["share"],
            })
        return {
            "kind": "time",
            "growth_w1": raw["growth_w1"],
            "growth_w2": raw["growth_w2"],
            "growth_change": raw["growth_change"],
            "closed": raw["closed"],
            "closure_gap": raw["closure_gap"],
            "rows": out_rows,
        }

    numeric = ("A侧基期", "A侧当期", "B侧基期", "B侧当期")
    rows = _validate_rows(rows, header, numeric)
    side_a, side_b, meta = {}, {}, []
    for i, r in enumerate(rows):
        meta.append({"维度": r.get("维度"), "维度值": r.get("维度值")})
        side_a[i] = (r["A侧基期"], r["A侧当期"])
        side_b[i] = (r["B侧基期"], r["B侧当期"])
    raw = op_second.across_sides(side_a, side_b)
    by_key = {int(s["key"]): s for s in raw["segments"]}
    out_rows = []
    for i, m in enumerate(meta):
        s = by_key[i]
        out_rows.append({
            **m,
            "weight_a": s["weight_a"],
            "weight_b": s["weight_b"],
            "growth_a": s["growth_a"],
            "growth_b": s["growth_b"],
            "mix": s["mix"],
            "performance": s["performance"],
            "unmatched": s["unmatched"],
            "total": s["total"],
            "share": s["share"],
        })
    return {
        "kind": "sides",
        "growth_a": raw["growth_a"],
        "growth_b": raw["growth_b"],
        "gap": raw["gap"],
        "mix_total": raw["mix_total"],
        "performance_total": raw["performance_total"],
        "unmatched_total": raw["unmatched_total"],
        "closed": raw["closed"],
        "closure_gap": raw["closure_gap"],
        "rows": out_rows,
    }


def growth(rows: list[dict]) -> dict:
    _require_columns(rows, GROWTH_REQ)
    rows_in = rows
    if not rows_in:
        raise CalcFormatError("empty table: no data rows")
    # Column present at table level if any row carries the key.
    earlier_col_present = any("更早是否活跃" in r for r in rows_in)
    parsed = []
    for i, raw in enumerate(rows_in, start=1):
        if _row_fully_blank(raw, GROWTH_REQ):
            raise CalcFormatError(f"row {i} column 实体编号: fully blank row")
        if _is_blank(raw.get("基期")):
            raise CalcFormatError(f"row {i} column 基期: blank cell")
        if _is_blank(raw.get("当期")):
            raise CalcFormatError(f"row {i} column 当期: blank cell")
        b = _parse_number(raw.get("基期"), row_index=i, column="基期")
        c = _parse_number(raw.get("当期"), row_index=i, column="当期")
        eid = raw.get("实体编号")
        if _is_blank(eid):
            raise CalcFormatError(f"row {i} column 实体编号: missing value")
        earlier = False
        if earlier_col_present:
            if "更早是否活跃" not in raw or _is_blank(raw.get("更早是否活跃")):
                raise CalcFormatError(f"row {i} column 更早是否活跃: blank cell")
            earlier = _parse_boolish(raw.get("更早是否活跃"))
        parsed.append({"实体编号": str(eid), "基期": b, "当期": c, "更早是否活跃": earlier})

    base, cur, earlier_set = {}, {}, set()
    for r in parsed:
        k = r["实体编号"]
        # 0 means inactive (omit from the active set); blanks already rejected above.
        if r["基期"] != 0:
            base[k] = r["基期"]
        if r["当期"] != 0:
            cur[k] = r["当期"]
        if earlier_col_present and r["更早是否活跃"]:
            earlier_set.add(k)

    raw = op_growth.decompose(base, cur, earlier_set if earlier_col_present else None)
    out = {
        "新增": raw["new"],
        "留存": raw["retained"],
        "扩张": raw["expansion"],
        "收缩": raw["contraction"],
        "流失": raw["churned"],
        "快速比率": raw["quick_ratio"],
        "毛留存": raw["gross_retention"],
        "closed": raw["closed"],
        "closure_gap": raw["closure_gap"],
    }
    if earlier_col_present:
        out["回流"] = raw["resurrected"]
        out["回流_defined"] = True
    else:
        out["回流"] = None
        out["回流_defined"] = False
    return out


# --- CLI helpers -------------------------------------------------------------

KIND_FUNCS = {
    "add": "additive",
    "ratio": "ratio",
    "multiply": "multiplicative",
    "pvm": "pvm",
    "second-order": "second_order",
    "growth": "growth",
}


def run_kind(kind: str, rows: list[dict], **params) -> dict:
    if kind == "add":
        return additive(rows)
    if kind == "ratio":
        mode = params.get("mode")
        relative = params.get("relative")
        if mode is None:
            raise CalcFormatError("ratio requires --mode three_term|two_term")
        if relative is None:
            raise CalcFormatError("ratio requires --relative or --absolute")
        return ratio(rows, mode=mode, relative=relative)
    if kind == "multiply":
        method = params.get("method")
        if method is None:
            raise CalcFormatError("missing required parameter: method")
        return multiplicative(rows, method=method)
    if kind == "pvm":
        return pvm(rows)
    if kind == "second-order":
        return second_order(rows)
    if kind == "growth":
        return growth(rows)
    raise CalcFormatError(f"unknown calc kind: {kind}")


def run_from_path(kind: str, path: str | Path, **params) -> dict:
    return run_kind(kind, _load_table(path), **params)
