"""Fixed-header calculator entry: scripts as tools.

Input is a table with a documented Chinese header. Output is numbers (or
format-error messages) only — no judgment, ranking, or suggestions.
Arithmetic is delegated to ``aib.ops``; this module only parses, maps, and
relabels.

Two kinds of "cannot proceed", kept apart on purpose:
  * The table itself is malformed (missing column, blank or not-a-number cell, an
    unknown yes/no word, two header sets at once, unknown method/mode value):
    `CalcFormatError` with a fixed Chinese sentence, CLI exit code 2. Row numbers
    count data rows from 1; the header line is not counted (same rule for every kind).
  * The table is fine but a total is zero so a ratio/growth/LMDI term has no value:
    numbers that can still be computed are returned, the rest are null, and the
    result says `已定义: false` with `未定义原因`. Exit code 0. Nothing is guessed.

Conventions: `method="auto"` for multiplicative is resolved by `aib.ops` (LMDI when
every factor is positive, otherwise Shapley) and the method actually used is
reported. In growth, 0 in 基期/当期 means "not active in that period"; a blank is an
error, never 0.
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

METHODS = ("auto", "lmdi", "shapley")
MODES = ("three_term", "two_term")
_EMPTY_MSG = "表为空：没有数据行"


def _missing_msg(missing: Iterable[str]) -> str:
    return "缺少必填列：" + "、".join(missing)


def _require_columns(rows: list[dict], required: tuple[str, ...]) -> None:
    if not rows:
        raise CalcFormatError(_EMPTY_MSG)
    present = set()
    for r in rows:
        present.update(k for k in r if k is not None and str(k) != "")
    missing = [c for c in required if c not in present]
    if missing:
        raise CalcFormatError(_missing_msg(missing))


def _pick_header(rows: list[dict], options: list[tuple[str, ...]]) -> tuple[str, ...]:
    """Return the one header set whose required columns are all present.

    If two sets are both fully present the table is ambiguous: report it, never pick silently.
    If none match, report missing columns against the best (fewest missing) option.
    """
    if not rows:
        raise CalcFormatError(_EMPTY_MSG)
    present = set()
    for r in rows:
        present.update(k for k in r if k is not None and str(k) != "")
    matched = [req for req in options if all(c in present for c in req)]
    if len(matched) > 1:
        raise CalcFormatError(
            "表头有歧义：同时满足两套表头（" + " 与 ".join("/".join(m) for m in matched[:2]) + "），请只保留其中一套"
        )
    if matched:
        return matched[0]
    best, best_missing = None, None
    for req in options:
        missing = [c for c in req if c not in present]
        if best_missing is None or len(missing) < len(best_missing):
            best, best_missing = req, missing
    raise CalcFormatError(_missing_msg(best_missing or list(options[0])))


def _is_blank(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, str) and v.strip() == "":
        return True
    return False


def _parse_number(v: Any, *, row_index: int, column: str) -> float:
    """Parse a required numeric cell. Blank or not a number -> format error naming row and column.

    ``row_index`` is the 1-based data row number (first data row is 1; the header is not counted).
    """
    if _is_blank(v):
        raise CalcFormatError(f"第 {row_index} 行 {column} 为空")
    if isinstance(v, bool):
        raise CalcFormatError(f"第 {row_index} 行 {column} 不是数字：{v}")
    if isinstance(v, (int, float)):
        if isinstance(v, float) and not math.isfinite(v):
            raise CalcFormatError(f"第 {row_index} 行 {column} 不是数字：{v}")
        return float(v)
    s = str(v).strip()
    try:
        num = float(s)
    except ValueError as exc:
        raise CalcFormatError(f"第 {row_index} 行 {column} 不是数字：{s}") from exc
    if not math.isfinite(num):
        raise CalcFormatError(f"第 {row_index} 行 {column} 不是数字：{s}")
    return num


_YES_WORDS = {"1", "true", "yes", "y", "是", "真"}
_NO_WORDS = {"0", "false", "no", "n", "否", "假"}


def _parse_boolish(v: Any, *, row_index: int, column: str) -> bool:
    """Only explicit yes/no words are accepted; anything else is a format error (never a silent False)."""
    if isinstance(v, bool):
        return v
    if _is_blank(v):
        raise CalcFormatError(f"第 {row_index} 行 {column} 为空")
    if isinstance(v, (int, float)) and v in (0, 1):
        return bool(v)
    word = str(v).strip().lower()
    if word in _YES_WORDS:
        return True
    if word in _NO_WORDS:
        return False
    raise CalcFormatError(f"第 {row_index} 行 {column} 不是明确的是/否：{str(v).strip()}")


def _row_fully_blank(row: dict, columns: tuple[str, ...]) -> bool:
    return all(_is_blank(row.get(c)) for c in columns)


def _validate_rows(rows: list[dict], columns: tuple[str, ...], numeric: tuple[str, ...]) -> list[dict]:
    """Return rows with numeric columns parsed to floats. Any blank or not-a-number required cell is a format error."""
    if not rows:
        raise CalcFormatError(_EMPTY_MSG)
    out = []
    for i, raw in enumerate(rows, start=1):
        if _row_fully_blank(raw, columns):
            raise CalcFormatError(f"第 {i} 行 整行为空")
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
    try:
        text = path.read_text(encoding="utf-8-sig")  # utf-8-sig: a BOM (Excel "CSV UTF-8") is not part of the first header
    except FileNotFoundError as exc:
        raise CalcFormatError(f"找不到输入文件：{source}") from exc
    except UnicodeDecodeError as exc:
        raise CalcFormatError(f"输入文件不是 UTF-8 文本：{source}") from exc
    if path.suffix.lower() == ".json" or text.lstrip().startswith("["):
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise CalcFormatError(f"JSON 无法解析：第 {exc.lineno} 行 第 {exc.colno} 列") from exc
        if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
            raise CalcFormatError("JSON 输入必须是行对象的列表")
        return [dict(r) for r in data]
    # CSV
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        rows = [dict(r) for r in reader]
    # DictReader files cells beyond the header under the key None. Dropping them silently could drop data.
    extra = [i for i, r in enumerate(rows, start=1) if None in r]
    if extra:
        raise CalcFormatError("；".join(f"第 {i} 行 列数多于表头" for i in extra))
    return rows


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
            "contribution_defined": contrib is not None,  # False when the total change is 0: a share of nothing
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
    if mode not in MODES:
        raise CalcFormatError(_unknown_value_msg("mode", mode, MODES))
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

    D0 = math.fsum(v[1] for v in segments.values())
    D1 = math.fsum(v[3] for v in segments.values())
    if D0 == 0 or D1 == 0:
        return _ratio_undefined(meta, segments, D0, D1, mode=mode, relative=relative)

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
        "已定义": True,
        "未定义原因": None,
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


def _period_words(zero_base: bool, zero_cur: bool) -> str:
    return "、".join(w for w, z in (("基期", zero_base), ("当期", zero_cur)) if z)


def _ratio_undefined(meta: list[dict], segments: dict, D0: float, D1: float, *, mode: str, relative: bool) -> dict:
    """A period's denominators sum to zero: the total rate and every split term have no value.

    What is still plain arithmetic (the other period's total rate, each segment's own rate and weight)
    is returned; the rest is null. Nothing is substituted.
    """
    N0 = math.fsum(v[0] for v in segments.values())
    N1 = math.fsum(v[2] for v in segments.values())
    both = D0 == 0 and D1 == 0
    words = _period_words(D0 == 0, D1 == 0)
    reason = f"{words}分母合计{'均' if both else ''}为 0，比率无定义"
    out_rows = []
    for i, m in enumerate(meta):
        n0, d0, n1, d1 = segments[i]
        w0 = safe_div(d0, D0)
        w1 = safe_div(d1, D1)
        out_rows.append({
            **m,
            "基期比率": safe_div(n0, d0),
            "当期比率": safe_div(n1, d1),
            "基期权重": w0,
            "当期权重": w1,
            "结构项": None,
            "比率项": None,
            "交互项": None,
            "合计": None,
            "占总变化的比例": None,
            "超额倍数": None,
            "占比变化": (w1 - w0) if (w0 is not None and w1 is not None) else None,
            "绝对变动占比": None,
            "share_defined": False,
        })
    return {
        "已定义": False,
        "未定义原因": reason,
        "基期总比率": safe_div(N0, D0),
        "当期总比率": safe_div(N1, D1),
        "总变化": None,
        "结构合计": None,
        "比率合计": None,
        "交互合计": None,
        "mode": mode,
        "relative": relative,
        "closed": None,
        "closure_gap": None,
        "rows": out_rows,
    }


def _unknown_value_msg(name: str, value: Any, allowed: tuple[str, ...]) -> str:
    return f"{name} 值不认识：{value}，可选：" + "、".join(allowed)


def multiplicative(rows: list[dict], *, method: str | None = None) -> dict:
    if method is None:
        raise CalcFormatError("缺少必填参数：method")
    if method not in METHODS:
        raise CalcFormatError(_unknown_value_msg("method", method, METHODS))
    _require_columns(rows, MUL_COLS)
    rows = _validate_rows(rows, MUL_COLS, ("基期", "当期"))
    base, cur = {}, {}
    for i, r in enumerate(rows, start=1):
        name = r.get("因子名称")
        if _is_blank(name):
            raise CalcFormatError(f"第 {i} 行 因子名称 为空")
        key = str(name)
        if key in base:
            raise CalcFormatError(f"因子名称 重复：{key}")
        base[key] = r["基期"]
        cur[key] = r["当期"]

    if method == "lmdi":
        for col, values in (("基期", base), ("当期", cur)):
            bad = next((k for k, v in values.items() if v <= 0), None)
            if bad is not None:
                return _multiplicative_lmdi_undefined(base, cur, bad, col)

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
        "已定义": True,
        "未定义原因": None,
        "基期总值": raw["y_base"],
        "当期总值": raw["y_cur"],
        "总变化": raw["y_delta"],
        "总增速": raw["y_growth"],
        "method": raw["method"],
        "closed": raw["closed"],
        "closure_gap": raw["closure_gap"],
        "factors": factors,
    }


def _multiplicative_lmdi_undefined(base: dict, cur: dict, factor: str, column: str) -> dict:
    """method=lmdi was asked for but a factor is not positive: the log-mean split has no value.

    Totals and each factor's own growth are plain arithmetic and are returned; contributions are null.
    The script does not switch to another method on its own (the caller chose lmdi).
    """
    y0 = math.prod(base.values())
    y1 = math.prod(cur.values())
    factors = [
        {
            "因子名称": k,
            "基期": base[k],
            "当期": cur[k],
            "contribution": None,
            "share": None,
            "growth": safe_div(cur[k] - base[k], base[k]),
        }
        for k in base
    ]
    return {
        "已定义": False,
        "未定义原因": f"method=lmdi 要求所有因子为正数，因子 {factor} 的 {column} 为 0 或负数",
        "基期总值": y0,
        "当期总值": y1,
        "总变化": y1 - y0,
        "总增速": safe_div(y1 - y0, y0),
        "method": "lmdi",
        "closed": None,
        "closure_gap": None,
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


def _second_time_undefined(meta: list[dict], w1: dict, w2: dict, t1: float, t2: float) -> dict:
    """A window's base total is zero: its growth contributions have no value; the other window's still do."""
    zero = [name for name, t in (("窗口1", t1), ("窗口2", t2)) if t == 0]
    out_rows = []
    for i, m in enumerate(meta):
        c1 = (w1[i][1] - w1[i][0]) / t1 if t1 else None
        c2 = (w2[i][1] - w2[i][0]) / t2 if t2 else None
        out_rows.append({**m, "contrib_w1": c1, "contrib_w2": c2, "change": None, "share": None})
    g1 = math.fsum(r["contrib_w1"] for r in out_rows) if t1 else None
    g2 = math.fsum(r["contrib_w2"] for r in out_rows) if t2 else None
    return {
        "已定义": False,
        "未定义原因": "、".join(zero) + "基期合计为 0，增速无定义",
        "kind": "time",
        "growth_w1": g1,
        "growth_w2": g2,
        "growth_change": None,
        "closed": None,
        "closure_gap": None,
        "rows": out_rows,
    }


def _second_sides_undefined(meta: list[dict], side_a: dict, side_b: dict, ta: float, tb: float) -> dict:
    """A side's base total is zero: its weights/growth have no value; the other side's still do."""
    zero = [name for name, t in (("A侧", ta), ("B侧", tb)) if t == 0]
    out_rows = []
    for i, m in enumerate(meta):
        a0, a1 = side_a[i]
        b0, b1 = side_b[i]
        out_rows.append({
            **m,
            "weight_a": a0 / ta if ta else None,
            "weight_b": b0 / tb if tb else None,
            "growth_a": safe_div(a1 - a0, a0),
            "growth_b": safe_div(b1 - b0, b0),
            "mix": None,
            "performance": None,
            "unmatched": None,
            "total": None,
            "share": None,
        })
    ga = math.fsum((side_a[i][1] - side_a[i][0]) / ta for i in range(len(meta))) if ta else None
    gb = math.fsum((side_b[i][1] - side_b[i][0]) / tb for i in range(len(meta))) if tb else None
    return {
        "已定义": False,
        "未定义原因": "、".join(zero) + "基期合计为 0，增速无定义",
        "kind": "sides",
        "growth_a": ga,
        "growth_b": gb,
        "gap": None,
        "mix_total": None,
        "performance_total": None,
        "unmatched_total": None,
        "closed": None,
        "closure_gap": None,
        "rows": out_rows,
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
        t1 = math.fsum(v[0] for v in w1.values())
        t2 = math.fsum(v[0] for v in w2.values())
        if t1 == 0 or t2 == 0:
            return _second_time_undefined(meta, w1, w2, t1, t2)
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
            "已定义": True,
            "未定义原因": None,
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
    ta = math.fsum(v[0] for v in side_a.values())
    tb = math.fsum(v[0] for v in side_b.values())
    if ta == 0 or tb == 0:
        return _second_sides_undefined(meta, side_a, side_b, ta, tb)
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
        "已定义": True,
        "未定义原因": None,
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
    # Column present at table level if any row carries the key.
    earlier_col_present = any("更早是否活跃" in r for r in rows)
    parsed = []
    for i, raw in enumerate(rows, start=1):
        if _row_fully_blank(raw, GROWTH_REQ):
            raise CalcFormatError(f"第 {i} 行 整行为空")
        b = _parse_number(raw.get("基期"), row_index=i, column="基期")
        c = _parse_number(raw.get("当期"), row_index=i, column="当期")
        eid = raw.get("实体编号")
        if _is_blank(eid):
            raise CalcFormatError(f"第 {i} 行 实体编号 为空")
        earlier = False
        if earlier_col_present:
            earlier = _parse_boolish(raw.get("更早是否活跃"), row_index=i, column="更早是否活跃")
        parsed.append({"实体编号": str(eid), "基期": b, "当期": c, "更早是否活跃": earlier})

    # A repeated entity id: never merge or pick a row for the caller. List every row that carries a repeated id.
    seen: dict[str, int] = {}
    for r in parsed:
        seen[r["实体编号"]] = seen.get(r["实体编号"], 0) + 1
    dup_rows = [f"第 {i} 行 实体编号 {r['实体编号']} 重复" for i, r in enumerate(parsed, start=1) if seen[r["实体编号"]] > 1]
    if dup_rows:
        raise CalcFormatError("；".join(dup_rows))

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


# --- reconcile: set a computed comparison against a target the caller states -----
# Only numbers. No verdict word anywhere: with a tolerance given by the caller the result carries
# `within_tolerance` (pure arithmetic: abs(gap) <= tolerance, or abs(relative_gap) <= tolerance);
# without one it carries the gap and stops.

# Every output name is in this one block (rename = change a value here). Tests and docs read it too.
RECONCILE_FIELDS = {
    "basis": "computed_basis",        # what `computed` is: yoy_rate | yoy_diff | pop_rate | pop_diff
    "base": "base",                   # base-period value (sum of 基期 over the rows)
    "current": "current",             # current-period value (sum of 当期 over the rows)
    "computed": "computed",           # rate: (current - base) / base ; diff: current - base
    "target": "target",               # the value the caller states
    "gap": "gap",                     # computed - target  (positive: computed is above the target)
    "relative_gap": "relative_gap",   # gap / target  (null with a reason when target is 0)
    "tolerance": "tolerance",         # the caller's tolerance, null when none was given
    "tolerance_kind": "tolerance_kind",  # absolute: compare abs(gap) | relative_gap: compare abs(relative_gap)
    "within_tolerance": "within_tolerance",  # null when no tolerance was given or the compared number is undefined
    "reasons": "undefined_reasons",   # {output name: fixed Chinese sentence} for each null that is "undefined"
    "rows_used": "rows_used",         # number of data rows read
    "rows": "rows",                   # scan only: one entry per input row, same names as above plus row / label
    "row": "row",                     # 1-based data row number (header not counted)
    "label": "label",                 # the optional 标识 cell of that row
    "beyond": "beyond_tolerance_rows",  # scan with a tolerance: row numbers whose within_tolerance is false
    "unchecked": "unchecked_rows",    # scan with a tolerance: row numbers whose within_tolerance is null (undefined)
}

RECONCILE_BASES = ("yoy_rate", "yoy_diff", "pop_rate", "pop_diff")
RECONCILE_COLS = ("基期", "当期")
RECONCILE_TARGET_COL = "目标值"   # optional; read only with scan, then every row needs it
RECONCILE_LABEL_COL = "标识"      # optional; echoed as label
TOL_ABSOLUTE = "absolute"
TOL_RELATIVE = "relative_gap"

_R_BASE_ZERO = "基期为 0，变化率没有值"
_R_NO_TARGET = "没给目标值"
_R_NO_COMPUTED = "算出值没有值"
_R_TARGET_ZERO = "目标值为 0，相对差没有值"
_R_GAP_NONE_TOL = "差没有值，无法和容差比较"
_R_RGAP_NONE_TOL = "相对差没有值，无法按相对容差比较"


def _param_number(v: Any, name: str) -> float:
    if isinstance(v, bool) or v is None:
        raise CalcFormatError(f"参数 {name} 不是数字：{v}")
    if isinstance(v, (int, float)):
        num = float(v)
        s = str(v)
    else:
        s = str(v).strip()
        try:
            num = float(s)
        except ValueError as exc:
            raise CalcFormatError(f"参数 {name} 不是数字：{s}") from exc
    if not math.isfinite(num):
        raise CalcFormatError(f"参数 {name} 不是数字：{s}")
    return num


def _reconcile_one(base: float, cur: float, target: float | None, basis: str,
                   tol: float | None, tol_kind: str | None) -> dict:
    """Numbers for one base/current pair. Keys are logical names (RECONCILE_FIELDS keys); reasons keyed the same way."""
    reasons: dict[str, str] = {}
    if basis.endswith("_diff"):
        computed = cur - base
    elif base == 0:
        computed = None
        reasons["computed"] = _R_BASE_ZERO
    else:
        computed = (cur - base) / base

    gap = None
    if target is None:
        reasons["gap"] = f"{_R_NO_TARGET}，差没有值"
    elif computed is None:
        reasons["gap"] = f"{_R_NO_COMPUTED}，差没有值"
    else:
        gap = computed - target

    rel = None
    if target is None:
        reasons["relative_gap"] = f"{_R_NO_TARGET}，相对差没有值"
    elif computed is None:
        reasons["relative_gap"] = f"{_R_NO_COMPUTED}，相对差没有值"
    elif target == 0:
        reasons["relative_gap"] = _R_TARGET_ZERO
    else:
        rel = gap / target

    within = None
    if tol is not None:
        if tol_kind == TOL_ABSOLUTE:
            if gap is None:
                reasons["within_tolerance"] = _R_GAP_NONE_TOL
            else:
                within = abs(gap) <= tol
        else:
            if rel is None:
                reasons["within_tolerance"] = _R_RGAP_NONE_TOL
            else:
                within = abs(rel) <= tol
    return {"base": base, "current": cur, "computed": computed, "target": target,
            "gap": gap, "relative_gap": rel, "within_tolerance": within, "reasons": reasons}


def _named(values: dict, keys: Iterable[str]) -> dict:
    F = RECONCILE_FIELDS
    out = {}
    for k in keys:
        if k == "reasons":
            out[F["reasons"]] = {F[rk]: msg for rk, msg in values["reasons"].items()}
        else:
            out[F[k]] = values[k]
    return out


def reconcile(rows: list[dict], *, basis: str | None = None, target: Any = None,
              tolerance_abs: Any = None, tolerance_rel: Any = None, scan: bool = False) -> dict:
    """Set a period comparison against a target the caller states; return raw numbers, no verdict.

    Rows need 基期 and 当期. The aggregate uses the sums over all rows. With `scan`, every row is
    also reconciled on its own against its 目标值 cell (the column is optional; if present it must be filled).
    """
    F = RECONCILE_FIELDS
    if basis is None:
        raise CalcFormatError("缺少必填参数：basis")
    if basis not in RECONCILE_BASES:
        raise CalcFormatError(_unknown_value_msg("basis", basis, RECONCILE_BASES))
    if tolerance_abs is not None and tolerance_rel is not None:
        raise CalcFormatError("--tolerance-abs 和 --tolerance-rel 只能给一个")
    if target is None and not scan:
        raise CalcFormatError("缺少必填参数：target")
    target_v = None if target is None else _param_number(target, "target")
    tol, tol_kind = None, None
    for name, val, kind in (("tolerance-abs", tolerance_abs, TOL_ABSOLUTE), ("tolerance-rel", tolerance_rel, TOL_RELATIVE)):
        if val is not None:
            tol = _param_number(val, name)
            if tol < 0:
                raise CalcFormatError(f"参数 {name} 不能为负：{val}")
            tol_kind = kind

    _require_columns(rows, RECONCILE_COLS)
    has_target_col = any(RECONCILE_TARGET_COL in r for r in rows)
    parsed = _validate_rows(rows, RECONCILE_COLS, RECONCILE_COLS)
    row_targets: list[float | None] = [None] * len(parsed)
    if scan and has_target_col:
        row_targets = [_parse_number(r.get(RECONCILE_TARGET_COL), row_index=i, column=RECONCILE_TARGET_COL)
                       for i, r in enumerate(parsed, start=1)]

    agg = _reconcile_one(math.fsum(r["基期"] for r in parsed), math.fsum(r["当期"] for r in parsed),
                         target_v, basis, tol, tol_kind)
    out = {F["basis"]: basis}
    out.update(_named(agg, ("base", "current", "computed", "target", "gap", "relative_gap")))
    out[F["tolerance"]] = tol
    out[F["tolerance_kind"]] = tol_kind
    out.update(_named(agg, ("within_tolerance", "reasons")))
    out[F["rows_used"]] = len(parsed)
    if scan:
        entries = []
        for i, (r, t) in enumerate(zip(parsed, row_targets), start=1):
            v = _reconcile_one(r["基期"], r["当期"], t, basis, tol, tol_kind)
            label = r.get(RECONCILE_LABEL_COL)
            v["row"] = i
            v["label"] = None if _is_blank(label) else label
            entries.append(_named(v, ("row", "label", "base", "current", "computed", "target", "gap",
                                      "relative_gap", "within_tolerance", "reasons")) | {"_w": v["within_tolerance"]})
        beyond = unchecked = None
        if tol is not None:
            beyond = [e[F["row"]] for e in entries if e["_w"] is False]
            unchecked = [e[F["row"]] for e in entries if e["_w"] is None]
        for e in entries:
            del e["_w"]
        out[F["rows"]] = entries
        out[F["beyond"]] = beyond
        out[F["unchecked"]] = unchecked
    return out


# --- CLI helpers -------------------------------------------------------------

KIND_FUNCS = {
    "add": "additive",
    "ratio": "ratio",
    "multiply": "multiplicative",
    "pvm": "pvm",
    "second-order": "second_order",
    "growth": "growth",
    "reconcile": "reconcile",
}


def run_kind(kind: str, rows: list[dict], **params) -> dict:
    if kind == "add":
        return additive(rows)
    if kind == "ratio":
        mode = params.get("mode")
        relative = params.get("relative")
        if mode is None:
            raise CalcFormatError("缺少必填参数：mode")
        if relative is None:
            raise CalcFormatError("缺少必填参数：relative 或 absolute")
        return ratio(rows, mode=mode, relative=relative)
    if kind == "multiply":
        method = params.get("method")
        return multiplicative(rows, method=method)
    if kind == "pvm":
        return pvm(rows)
    if kind == "second-order":
        return second_order(rows)
    if kind == "growth":
        return growth(rows)
    if kind == "reconcile":
        return reconcile(
            rows, basis=params.get("basis"), target=params.get("target"),
            tolerance_abs=params.get("tolerance_abs"), tolerance_rel=params.get("tolerance_rel"),
            scan=bool(params.get("scan")),
        )
    raise CalcFormatError(f"计算类型 值不认识：{kind}，可选：" + "、".join(KIND_FUNCS))


def run_from_path(kind: str, path: str | Path, **params) -> dict:
    return run_kind(kind, _load_table(path), **params)
