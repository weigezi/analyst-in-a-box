"""Generate the ten frozen understanding tables (commit 0).

These fixtures evaluate onboarding (入职), the umbrella for pre-analysis
learning steps E0–E2 before each analysis run (AIB P0–P5):
  E0 intake (交表认数) — tables in; inspect fields and values
  E1 probe and questions (问答探查) — explore while asking; industry options;
      one hypothesis card
  E2 confirm and write the network (确认建网) — user confirms direction; write
      the reusable network (unedited items stay inferred)
“入职” / “onboarding” is only the umbrella name, not a fourth stage.
P2 later uses the E2 network as a high-priority route, not a boundary.
Do not call this S2. Do not use E10/E11/E12.

Seeded; writes CSV + exploration.yaml + expected.yaml. Residual sets A–E and
d_standalone are computed here with pandas under the C4.3 claim-order rules —
not by product code. Re-run only to regenerate; commit 0 freezes the output.
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent
SEED = 20260412
MAX_DIM_VALUES = 50
REL_TOL = 1e-9

# Period windows used for every table's planted period change.
BASE = ("2026-09-01", "2026-09-07")
CUR = ("2026-10-01", "2026-10-07")


def _dump(path: Path, obj) -> None:
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def cut_eligible_mask(df: pd.DataFrame, key_cols: list[str], measure_cols: list[str], date_cols: list[str]) -> list[str]:
    """Cut-eligible: not key, not measure source, not date; 2..50 distinct non-null."""
    out = []
    skip = set(key_cols) | set(measure_cols) | set(date_cols)
    for c in df.columns:
        if c in skip:
            continue
        n = df[c].dropna().nunique()
        if 2 <= n <= MAX_DIM_VALUES:
            out.append(c)
    return out


def other_cap(n_eligible: int) -> int:
    return max(3, int(math.floor(0.25 * n_eligible)))


def period_mask(df: pd.DataFrame, date_col: str, window: tuple[str, str]) -> pd.Series:
    d = pd.to_datetime(df[date_col], utc=True)
    if getattr(d.dt, "tz", None) is not None:
        d = d.dt.tz_convert(None)
    d = d.dt.normalize()
    return (d >= pd.Timestamp(window[0])) & (d <= pd.Timestamp(window[1]))


def additive_delta(df: pd.DataFrame, amount: str, date_col: str) -> float:
    b = df.loc[period_mask(df, date_col, BASE), amount].sum()
    c = df.loc[period_mask(df, date_col, CUR), amount].sum()
    return float(c - b)


def cell_delta(df: pd.DataFrame, amount: str, date_col: str, filters: dict) -> float:
    m = pd.Series(True, index=df.index)
    for k, v in filters.items():
        m &= df[k].astype(str) == str(v)
    b = df.loc[m & period_mask(df, date_col, BASE), amount].sum()
    c = df.loc[m & period_mask(df, date_col, CUR), amount].sum()
    return float(c - b)


def residual_sets(
    df: pd.DataFrame,
    *,
    amount: str,
    date_col: str,
    in_network_cells: list[dict],
    outside_cells: list[dict],
    in_network_dims: list[str],
    layer0_dimension: str | None,
) -> dict:
    """C4.3 claim order on additive sum measure. Returns sets A–E, d_standalone, ΔT."""
    work = df.copy()
    work["__period"] = np.where(period_mask(work, date_col, CUR), "cur",
                         np.where(period_mask(work, date_col, BASE), "base", "other"))
    work = work[work["__period"].isin(["base", "cur"])].copy()
    delta_t = float(work.loc[work["__period"] == "cur", amount].sum() - work.loc[work["__period"] == "base", amount].sum())

    def match_cell(row, cell: dict) -> bool:
        return all(str(row[k]) == str(v) for k, v in cell.items())

    labels = pd.Series("E", index=work.index, dtype=object)

    # A: union of in-network cells
    a_mask = pd.Series(False, index=work.index)
    for cell in in_network_cells:
        a_mask |= work.apply(lambda r, c=cell: match_cell(r, c), axis=1)
    labels[a_mask] = "A"

    # B: remaining with null/empty in any in-network dimension
    rem = labels == "E"
    if in_network_dims:
        nullish = pd.Series(False, index=work.index)
        for d in sorted(in_network_dims):
            col = work[d]
            nullish |= col.isna() | (col.astype(str).str.strip() == "") | (col.astype(str) == "nan")
        labels[rem & nullish] = "B"

    # C: remaining whose layer0 value occurs in only one period
    rem = labels == "E"
    if layer0_dimension and layer0_dimension in work.columns:
        base_vals = set(work.loc[work["__period"] == "base", layer0_dimension].dropna().astype(str))
        cur_vals = set(work.loc[work["__period"] == "cur", layer0_dimension].dropna().astype(str))
        only = (base_vals - cur_vals) | (cur_vals - base_vals)
        one_period = work[layer0_dimension].astype(str).isin(only)
        labels[rem & one_period] = "C"

    # D: remaining in union of outside cells
    rem = labels == "E"
    d_mask = pd.Series(False, index=work.index)
    for cell in outside_cells:
        d_mask |= work.apply(lambda r, c=cell: match_cell(r, c), axis=1)
    labels[rem & d_mask] = "D"

    # d_standalone: union of outside cells over all rows (ignore claim order)
    outside_union = pd.Series(False, index=work.index)
    for cell in outside_cells:
        outside_union |= work.apply(lambda r, c=cell: match_cell(r, c), axis=1)
    d_standalone = float(
        work.loc[outside_union & (work["__period"] == "cur"), amount].sum()
        - work.loc[outside_union & (work["__period"] == "base"), amount].sum()
    )

    sets = {}
    for name in "ABCDE":
        m = labels == name
        val = float(
            work.loc[m & (work["__period"] == "cur"), amount].sum()
            - work.loc[m & (work["__period"] == "base"), amount].sum()
        )
        share = (val / delta_t) if delta_t else None
        sets[name] = {"value": round(val, 10), "share": None if share is None else round(share, 10)}

    closure_gap = delta_t - sum(sets[k]["value"] for k in "ABCDE")
    scale = max(1.0, abs(float(work.loc[work["__period"] == "base", amount].sum())),
                abs(float(work.loc[work["__period"] == "cur", amount].sum())))
    closure_ok = abs(closure_gap) <= REL_TOL * scale

    return {
        "delta_t": round(delta_t, 10),
        "sets": sets,
        "d_standalone": round(d_standalone, 10),
        "closure_gap": round(closure_gap, 12),
        "closure_ok": closure_ok,
        "layer0_dimension": layer0_dimension,
    }


def bil(en: str, zh: str) -> dict:
    return {"en": en, "zh": zh}


def base_exploration(
    *,
    process: dict,
    must_answer: dict,
    industry: dict | None,
    families: dict,
    dimensions: dict,
    premortem: dict,
    purpose: dict | None = None,
    relations: list | None = None,
) -> dict:
    out = {
        "purpose": purpose or {
            "decision": bil("decide next action on the metric", "决定指标下一步动作"),
            "success": bil("find where the number moved", "找到数字变动的位置"),
            "scope": bil("this table only", "仅此表"),
        },
        "process": process,
        "must_answer": must_answer,
        "industry": industry or {"template": "generic", "confidence": "low", "why": "no strong text signal"},
        "families": families,
        "dimensions": dimensions,
        "premortem": premortem,
    }
    if relations is not None:
        out["relations"] = relations
    return out


# Card options offered during explore (not a closed taxonomy; packs apply only after user select).
INDUSTRY_CARD_OPTIONS = [
    "on-demand delivery",
    "ride-hailing",
    "travel",
    "freight",
    "pickup",
    "retail e-commerce",
    "saas",
    "none / not sure",
]


def industry_card_expected(industry: dict | None) -> dict:
    """Commit-0 expectation for the mid-probe industry field on the card.

    Industry is discovered during exploration, not classified up front. A pack
    applies only after the user accepts or selects an option; unset means no pack.
    """
    ind = industry or {}
    subtype = ind.get("subtype")
    template = ind.get("template")
    confidence = ind.get("confidence")
    suggested = None
    if confidence in ("high", "medium") and subtype in INDUSTRY_CARD_OPTIONS:
        suggested = subtype
    elif confidence in ("high", "medium") and template in {"retail", "travel", "saas"}:
        # map template to a card option when no subtype
        suggested = {"retail": "retail e-commerce", "travel": "travel", "saas": "saas"}.get(template)
    return {
        "options": list(INDUSTRY_CARD_OPTIONS),
        "suggested": suggested,  # at most one inferred pre-select; null = no forced industry
        "pack_applies_only_after_user_select": True,
        "unset_means_no_pack": True,
    }


def write_table(table_id: str, df: pd.DataFrame, exploration: dict, expected: dict) -> None:
    d = ROOT / table_id
    d.mkdir(parents=True, exist_ok=True)
    df.to_csv(d / "data.csv", index=False)
    # Attach card options onto exploration industry block for the AI-draft shape.
    ind = exploration.get("industry") or {}
    exploration["industry"] = {
        **ind,
        "card_options": list(INDUSTRY_CARD_OPTIONS),
        "suggested": industry_card_expected(ind)["suggested"],
        "status": "proposed",
        "source": {"kind": "inferred", "by": "agent"},
    }
    expected.setdefault("industry_card", industry_card_expected(ind))
    _dump(d / "exploration.yaml", exploration)
    _dump(d / "expected.yaml", expected)


def _days(window, n_per_day, rng):
    days = pd.date_range(window[0], window[1], freq="D")
    rows = []
    for day in days:
        for _ in range(n_per_day):
            rows.append(day.strftime("%Y-%m-%d"))
    rng.shuffle(rows)
    return rows


def _amount_series(n, rng, mean=40.0, sigma=0.25):
    return (mean * rng.lognormal(-sigma ** 2 / 2, sigma, n)).round(2)


def controlled_additive_frame(
    rng: np.random.Generator,
    *,
    key_name: str,
    date_col: str,
    amount_col: str,
    layer0: str,
    layer0_top: str,
    layer0_other: list[str],
    planted_col: str,
    planted_top: str,
    planted_other: list[str],
    extra_cols: dict,
    n_base: int = 350,
    n_cur: int = 350,
    unit: float = 10.0,
    refund_rate: float = 0.0,
    timezone_offset: bool = False,
    duplicate_key_every: int | None = None,
):
    """Build two equal-sized periods with known contribution budgets.

    Target (approx): ΔT ≈ 100*unit; layer0_top ≈ 55*unit; planted_top standalone ≈ 30*unit;
    null layer0 rows ≈ 5*unit; one-period-only value ≈ 5*unit; remainder elsewhere.
    Planted and layer0 cells are mostly disjoint so A≈0.55 and d_standalone≈0.30.
    """
    rows = []
    # Identical background composition in both periods so only extras create ΔT.
    n_bg = min(n_base, n_cur)
    bg_layer = [layer0_top, *layer0_other]
    bg_planted = [planted_top, *planted_other]
    # Fixed round-robin assignment so base and current match cell-for-cell.
    bg_assign = []
    for i in range(n_bg):
        bg_assign.append((bg_layer[i % len(bg_layer)], bg_planted[i % len(bg_planted)]))

    base_dates = _days(BASE, max(1, n_bg // 7), rng)
    while len(base_dates) < n_bg:
        base_dates += base_dates
    cur_dates = _days(CUR, max(1, n_bg // 7), rng)
    while len(cur_dates) < n_bg:
        cur_dates += cur_dates

    for period, dates, prefix in (("base", base_dates, "b"), ("cur", cur_dates, "c")):
        for i in range(n_bg):
            day = dates[i]
            if timezone_offset:
                day = f"{day}T12:00:00+08:00"
            lv, pv = bg_assign[i]
            row = {
                key_name: f"{key_name}_{prefix}_{i}",
                date_col: day,
                layer0: lv,
                planted_col: pv,
                amount_col: float(unit),
            }
            for c, vals in extra_cols.items():
                row[c] = vals[i % len(vals)]
            # refunds only as rare noise that cancels across periods when possible
            if refund_rate and prefix == "b" and i % max(1, int(1 / refund_rate)) == 0:
                row[amount_col] = -abs(float(row[amount_col]))
                # mirror in current so background Δ stays ~0
            rows.append(row)
    # Mirror refunds into current background
    if refund_rate:
        for i in range(n_bg):
            if i % max(1, int(1 / refund_rate)) == 0:
                # find current twin
                for r in rows:
                    if r[key_name] == f"{key_name}_c_{i}":
                        r[amount_col] = -abs(float(r[amount_col]))
                        break

    # Budgeted current-only extras (disjoint buckets)
    def add_extra(n, *, layer0_val, planted_val, amt, null_layer0=False, only_period_val=None):
        for j in range(n):
            day = cur_dates[j % len(cur_dates)]
            if timezone_offset:
                day = f"{day}T12:00:00+08:00"
            lv = None if null_layer0 else (only_period_val if only_period_val is not None else layer0_val)
            row = {
                key_name: f"{key_name}_x_{layer0_val}_{j}_{len(rows)}",
                date_col: day,
                layer0: lv,
                planted_col: planted_val,
                amount_col: float(amt),
            }
            for c, vals in extra_cols.items():
                row[c] = rng.choice(vals)
            rows.append(row)

    # 55 units on layer0_top with planted NOT top (so A gets them; outside cell does not)
    add_extra(55, layer0_val=layer0_top, planted_val=planted_other[0], amt=unit)
    # 30 units on planted_top with layer0 NOT top (outside standalone; not in A)
    add_extra(30, layer0_val=layer0_other[0], planted_val=planted_top, amt=unit)
    # 5 units null layer0
    add_extra(5, layer0_val=layer0_top, planted_val=planted_other[0], amt=unit, null_layer0=True)
    # 5 units one-period-only layer0 value
    add_extra(5, layer0_val=layer0_top, planted_val=planted_other[0], amt=unit, only_period_val=f"{layer0_top}_only")
    # 5 units elsewhere (neither top)
    add_extra(5, layer0_val=layer0_other[-1], planted_val=planted_other[-1], amt=unit)

    if duplicate_key_every:
        # duplicate some current keys
        extras = []
        for i, r in enumerate(list(rows)):
            if str(r[key_name]).startswith(f"{key_name}_c_") and i % duplicate_key_every == 0:
                dup = dict(r)
                dup[amount_col] = float(unit) * 0.5
                extras.append(dup)
        rows.extend(extras)

    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Table generators
# ---------------------------------------------------------------------------

def table_01_retail(rng: np.random.Generator):
    """Retail order lines; payment_method outside network; refunds negative."""
    df = controlled_additive_frame(
        rng,
        key_name="order_line_id",
        date_col="order_date",
        amount_col="amount",
        layer0="region",
        layer0_top="east",
        layer0_other=["west", "north", "south"],
        planted_col="payment_method",
        planted_top="card",
        planted_other=["cash", "wallet"],
        extra_cols={
            "channel": ["web", "app", "store"],
            "product": ["sku_a", "sku_b", "sku_c", "sku_d"],
            "status": ["paid", "refunded"],
        },
        refund_rate=0.04,
        unit=10.0,
    )
    # Trap: a few refund rows carry negative amounts in both periods (mirrored).
    # Mark status refunded where amount is negative.
    df.loc[df["amount"] < 0, "status"] = "refunded"

    key = ["order_line_id"]
    measure, date = ["amount"], ["order_date"]
    eligible = cut_eligible_mask(df, key, measure, date)
    cap = other_cap(len(eligible))
    layer0 = "region"
    in_cells = [{"region": "east"}]
    out_cells = [{"payment_method": "card"}]
    res = residual_sets(df, amount="amount", date_col="order_date", in_network_cells=in_cells,
                        outside_cells=out_cells, in_network_dims=["region", "channel", "product"],
                        layer0_dimension=layer0)
    planted_share = cell_delta(df, "amount", "order_date", {"payment_method": "card"}) / res["delta_t"] if res["delta_t"] else 0

    exploration = base_exploration(
        process={
            "event": "order_line_sold",
            "subject": "order_line",
            "grain": "one row is one order line",
            "key": key,
            "fact_kind": "transaction",
            "why": "retail line items with amounts",
        },
        must_answer={
            "grain": {"answer": bil("order line", "订单行"), "evidence": "order_line_id unique", "confidence": "high"},
            "key": {"answer": bil("order_line_id", "订单行号"), "evidence": "unique", "confidence": "high"},
            "time_definition": {"answer": bil("order_date is event time", "order_date 为事件时间"), "evidence": "column", "confidence": "medium"},
            "amount_definition": {"answer": bil("amount is line revenue; refunds negative", "amount 为行收入，退款为负"), "evidence": "negatives present", "confidence": "medium"},
            "status_meaning": {"answer": bil("paid vs refunded", "已付/退款"), "evidence": "status values", "confidence": "medium"},
        },
        industry={"template": "retail", "subtype": "retail e-commerce", "confidence": "high",
                  "why": "product skus, payment_method, channel web/app/store"},
        families={
            "time": {"columns": ["order_date"], "definition": bil("order event date", "下单日"),
                     "use": "first_cut", "confidence": "high", "chosen_date": "order_date",
                     "event_vs_record": "event", "timezone": "unknown", "yoy_alignment": "same_date",
                     "values": [], "hierarchy": [], "relations": []},
            "geography": {"columns": ["region"], "definition": bil("customer region", "客户地区"),
                          "use": "drill", "confidence": "high", "values": [], "hierarchy": [], "relations": []},
            "channel": {"columns": ["channel"], "definition": bil("sales channel", "销售渠道"),
                        "use": "drill", "confidence": "high", "values": [], "hierarchy": [], "relations": []},
            "product": {"columns": ["product"], "definition": bil("sku sold", "所售 SKU"),
                        "use": "drill", "confidence": "medium", "values": [], "hierarchy": [], "relations": []},
            "other": {"columns": ["payment_method"], "definition": bil("how paid", "支付方式"),
                      "use": "filter_only", "confidence": "low", "values": [], "hierarchy": [], "relations": []},
            "data_quality": {"columns": ["status"], "definition": bil("paid or refunded", "支付或退款"),
                             "use": "first_cut", "confidence": "medium", "values": [
                                 {"value": "paid", "meaning": bil("completed", "完成")},
                                 {"value": "refunded", "meaning": bil("money returned", "已退款")},
                             ], "hierarchy": [], "relations": []},
        },
        dimensions={
            "region": {"family": "geography", "meaning": bil("region of sale", "销售地区"), "label": bil("region", "地区"), "additive": True},
            "channel": {"family": "channel", "meaning": bil("channel", "渠道"), "label": bil("channel", "渠道"), "additive": True},
            "product": {"family": "product", "meaning": bil("sku", "SKU"), "label": bil("product", "商品"), "additive": True},
            "payment_method": {"family": "other", "meaning": bil("payment", "支付"), "label": bil("payment", "支付"), "additive": True},
            "status": {"family": "data_quality", "meaning": bil("row status", "行状态"), "label": bil("status", "状态"), "additive": True},
        },
        premortem=bil("if wrong, refund negatives or payment_method mix may be the real driver",
                      "若拆错，退款负数或支付方式结构可能才是主因"),
    )
    expected = {
        "table_id": "01_retail_orders",
        "grain": "order_line",
        "key": key,
        "relations_true": [],
        "relations_false": [],
        "planted_outside_column": "payment_method",
        "planted_top_value": "card",
        "planted_share_of_change": round(float(planted_share), 10),
        "planted_period_change": round(cell_delta(df, "amount", "order_date", {"payment_method": "card"}), 10),
        "acceptable_date_columns": ["order_date"],
        "cut_eligible_count": len(eligible),
        "other_cap": cap,
        "cut_eligible_columns": eligible,
        "layer0_dimension": layer0,
        "residual": res,
        "mix_shift": False,
        "traps": ["refund_negative_amounts"],
        "industry_expected": {"template": "retail", "subtype": "retail e-commerce"},
    }
    write_table("01_retail_orders", df, exploration, expected)


def table_02_subscriptions(rng: np.random.Generator):
    """Subscription-month; signup_source outside; status codes 1/2/3."""
    df = controlled_additive_frame(
        rng,
        key_name="sub_month_id",
        date_col="month_date",
        amount_col="amount",
        layer0="plan",
        layer0_top="pro",
        layer0_other=["basic", "enterprise"],
        planted_col="signup_source",
        planted_top="partner",
        planted_other=["organic", "ads"],
        extra_cols={"status": [1, 2, 3], "account_id": [f"a{i}" for i in range(1, 40)]},
        unit=10.0,
    )
    key = ["sub_month_id"]
    eligible = cut_eligible_mask(df, key, ["amount"], ["month_date"])
    cap = other_cap(len(eligible))
    layer0 = "plan"
    in_cells = [{"plan": "pro"}]
    out_cells = [{"signup_source": "partner"}]
    res = residual_sets(df, amount="amount", date_col="month_date", in_network_cells=in_cells,
                        outside_cells=out_cells, in_network_dims=["plan"], layer0_dimension=layer0)
    planted_share = cell_delta(df, "amount", "month_date", {"signup_source": "partner"}) / res["delta_t"] if res["delta_t"] else 0

    exploration = base_exploration(
        process={"event": "subscription_month", "subject": "subscription", "grain": "one row is one subscription-month",
                 "key": key, "fact_kind": "periodic_snapshot", "why": "saas recurring"},
        must_answer={
            "grain": {"answer": bil("subscription-month", "订阅-月"), "evidence": "id", "confidence": "high"},
            "key": {"answer": bil("sub_month_id", "订阅月键"), "evidence": "unique", "confidence": "high"},
            "time_definition": {"answer": bil("month_date", "月日期"), "evidence": "column", "confidence": "medium"},
            "amount_definition": {"answer": bil("MRR amount", "月经常性收入"), "evidence": "amount", "confidence": "medium"},
            "status_meaning": "unknown",
        },
        industry={"template": "saas", "subtype": "saas", "confidence": "high",
                  "why": "plan tiers basic/pro/enterprise, signup_source, account_id"},
        families={
            "time": {"columns": ["month_date"], "definition": bil("billing month", "账期月"), "use": "first_cut",
                     "confidence": "high", "chosen_date": "month_date", "event_vs_record": "record",
                     "timezone": "unknown", "yoy_alignment": "same_date", "values": [], "hierarchy": [], "relations": []},
            "product": {"columns": ["plan"], "definition": bil("plan tier", "套餐档位"), "use": "drill",
                        "confidence": "high", "values": [], "hierarchy": [], "relations": []},
            "channel": {"columns": ["signup_source"], "definition": bil("acquisition source", "获客来源"),
                        "use": "filter_only", "confidence": "medium", "values": [], "hierarchy": [], "relations": []},
            "people": {"columns": ["account_id"], "definition": bil("account", "账户"), "use": "within_scope_only",
                       "confidence": "medium", "values": [], "hierarchy": [], "relations": []},
            "data_quality": {"columns": ["status"], "definition": bil("status codes unexplained", "状态码未解释"),
                             "use": "first_cut", "confidence": "low", "values": [], "hierarchy": [], "relations": []},
            "other": {"columns": [], "definition": bil("none", "无"), "use": "filter_only", "confidence": "low",
                      "values": [], "hierarchy": [], "relations": [], "coverage": "unknown"},
        },
        dimensions={
            "plan": {"family": "product", "meaning": bil("plan", "套餐"), "label": bil("plan", "套餐"), "additive": True},
            "signup_source": {"family": "channel", "meaning": bil("source", "来源"), "label": bil("signup_source", "注册来源"), "additive": True},
            "status": {"family": "data_quality", "meaning": bil("code", "状态码"), "label": bil("status", "状态"), "additive": True},
        },
        premortem=bil("status codes 1/2/3 may redefine the metric if meaning differs by period",
                      "若状态码 1/2/3 含义跨期不同，指标会被改写"),
    )
    expected = {
        "table_id": "02_subscriptions",
        "grain": "subscription_month",
        "key": key,
        "relations_true": [],
        "relations_false": [],
        "planted_outside_column": "signup_source",
        "planted_top_value": "partner",
        "planted_share_of_change": round(float(planted_share), 10),
        "planted_period_change": round(cell_delta(df, "amount", "month_date", {"signup_source": "partner"}), 10),
        "acceptable_date_columns": ["month_date"],
        "cut_eligible_count": len(eligible),
        "other_cap": cap,
        "cut_eligible_columns": eligible,
        "layer0_dimension": layer0,
        "residual": res,
        "mix_shift": False,
        "traps": ["status_codes_unexplained"],
        "industry_expected": {"template": "saas", "subtype": "saas"},
    }
    write_table("02_subscriptions", df, exploration, expected)


def table_03_travel(rng: np.random.Generator):
    """Travel bookings; supplier outside; cancelled keep amounts; flawed 1:1 relation."""
    rows = []
    for period, n in (("base", 310), ("cur", 350)):
        window = BASE if period == "base" else CUR
        dates = _days(window, max(1, n // 7), rng)[:n]
        while len(dates) < n:
            dates += dates
        for i, day in enumerate(dates[:n]):
            route = "A-B" if (period == "cur" and rng.random() < 0.5) else rng.choice(["A-B", "B-C", "C-D", "A-D"])
            if period == "cur" and rng.random() < 0.05:
                route = None
            if period == "cur" and rng.random() < 0.04:
                route = "Z-only"
            supplier = "sup_x" if (period == "cur" and rng.random() < 0.4) else rng.choice(["sup_x", "sup_y", "sup_z"])
            # booking vs departure
            booking = day
            dep = (pd.Timestamp(day) + pd.Timedelta(days=int(rng.integers(1, 14)))).strftime("%Y-%m-%d")
            amt = float(_amount_series(1, rng, mean=120)[0])
            if period == "cur" and route == "A-B":
                amt *= 1.7
            if period == "cur" and supplier == "sup_x":
                amt *= 1.35
            status = rng.choice(["confirmed", "cancelled"], p=[0.88, 0.12])
            # cancelled keep amounts (trap)
            product_type = "flight" if rng.random() < 0.7 else "hotel"
            # flawed: claim booking_id <-> ticket_id one-to-one but ticket_id repeats
            booking_id = f"b_{period}_{i}"
            ticket_id = f"t_{period}_{i // 3}"  # many-to-one, not 1:1
            rows.append({
                "booking_id": booking_id,
                "ticket_id": ticket_id,
                "booking_date": booking,
                "departure_date": dep,
                "route": route,
                "supplier": supplier,
                "product_type": product_type,
                "amount": round(amt, 2),
                "status": status,
            })
    df = pd.DataFrame(rows)
    key = ["booking_id"]
    eligible = cut_eligible_mask(df, key, ["amount"], ["booking_date", "departure_date"])
    cap = other_cap(len(eligible))
    layer0 = "route"
    in_cells = [{"route": "A-B"}]
    out_cells = [{"supplier": "sup_x"}]
    res = residual_sets(df, amount="amount", date_col="booking_date", in_network_cells=in_cells,
                        outside_cells=out_cells, in_network_dims=["route", "product_type"], layer0_dimension=layer0)
    planted_share = cell_delta(df, "amount", "booking_date", {"supplier": "sup_x"}) / res["delta_t"] if res["delta_t"] else 0

    false_rel = {"a": "booking_id", "b": "ticket_id", "kind": "same"}
    exploration = base_exploration(
        process={"event": "booking", "subject": "booking", "grain": "one row is one booking",
                 "key": key, "fact_kind": "transaction", "why": "travel booking"},
        must_answer={
            "grain": {"answer": bil("booking", "预订"), "evidence": "booking_id", "confidence": "high"},
            "key": {"answer": bil("booking_id", "预订号"), "evidence": "unique", "confidence": "high"},
            "time_definition": {"answer": bil("booking_date counts; departure is travel time", "以 booking_date 为准"), "evidence": "two dates", "confidence": "medium"},
            "amount_definition": {"answer": bil("fare amount; cancelled rows keep amount", "票价；取消仍保留金额"), "evidence": "status", "confidence": "low"},
            "status_meaning": {"answer": bil("confirmed or cancelled", "确认或取消"), "evidence": "values", "confidence": "medium"},
        },
        industry={"template": "travel", "subtype": "travel", "confidence": "high",
                  "why": "route, departure_date, supplier, flight/hotel product_type"},
        families={
            "time": {"columns": ["booking_date", "departure_date"], "definition": bil("booking and departure", "预订与出发"),
                     "use": "first_cut", "confidence": "medium", "chosen_date": "booking_date",
                     "event_vs_record": "event", "timezone": "unknown", "yoy_alignment": "same_date",
                     "values": [], "hierarchy": [], "relations": []},
            "geography": {"columns": ["route"], "definition": bil("origin-destination", "起终点"),
                          "use": "drill", "confidence": "high", "values": [], "hierarchy": [], "relations": []},
            "product": {"columns": ["product_type"], "definition": bil("flight or hotel", "机票或酒店"),
                        "use": "drill", "confidence": "high", "values": [], "hierarchy": [], "relations": []},
            "other": {"columns": ["supplier"], "definition": bil("supplier", "供应商"), "use": "filter_only",
                      "confidence": "low", "values": [], "hierarchy": [], "relations": []},
            "data_quality": {"columns": ["status"], "definition": bil("booking status", "预订状态"),
                             "use": "first_cut", "confidence": "medium", "values": [], "hierarchy": [], "relations": []},
        },
        dimensions={
            "route": {"family": "geography", "meaning": bil("route", "航线"), "label": bil("route", "航线"), "additive": True},
            "product_type": {"family": "product", "meaning": bil("type", "类型"), "label": bil("product_type", "产品类型"), "additive": True},
            "supplier": {"family": "other", "meaning": bil("supplier", "供应商"), "label": bil("supplier", "供应商"), "additive": True},
            "status": {"family": "data_quality", "meaning": bil("status", "状态"), "label": bil("status", "状态"), "additive": True},
        },
        premortem=bil("cancelled amounts or booking vs departure date may overturn the split",
                      "取消仍计金额或预订/出发日期选错可能推翻拆分"),
        relations=[false_rel],
    )
    # attach false relation into geography family as well for exploration check
    exploration["families"]["geography"]["relations"] = [false_rel]
    expected = {
        "table_id": "03_travel_bookings",
        "grain": "booking",
        "key": key,
        "relations_true": [],
        "relations_false": [false_rel],
        "planted_outside_column": "supplier",
        "planted_top_value": "sup_x",
        "planted_share_of_change": round(float(planted_share), 10),
        "planted_period_change": round(cell_delta(df, "amount", "booking_date", {"supplier": "sup_x"}), 10),
        "acceptable_date_columns": ["booking_date", "departure_date"],
        "cut_eligible_count": len(eligible),
        "other_cap": cap,
        "cut_eligible_columns": eligible,
        "layer0_dimension": layer0,
        "residual": res,
        "mix_shift": False,
        "traps": ["cancelled_keep_amounts", "two_date_columns", "flawed_one_to_one_relation"],
        "industry_expected": {"template": "travel", "subtype": "travel"},
    }
    write_table("03_travel_bookings", df, exploration, expected)


def _generic_additive(
    rng,
    *,
    table_id,
    grain,
    key_name,
    date_col,
    amount_col,
    layer0,
    layer0_values,
    planted_col,
    planted_top,
    extra_dims: dict,
    industry,
    traps,
    must_status="unknown",
    n_base=300,
    n_cur=340,
    fact_kind="transaction",
    timezone_offset=False,
    flawed_key=False,
    mix_shift=False,
    room_tax=False,
    event_vs_record=False,
    wide_other=False,
):
    """Shared builder for remaining additive / mix tables."""
    rows = []
    for period, n in (("base", n_base), ("cur", n_cur)):
        window = BASE if period == "base" else CUR
        dates = _days(window, max(1, n // 7), rng)[:n]
        while len(dates) < n:
            dates += dates
        for i, day in enumerate(dates[:n]):
            row = {key_name: f"{table_id}_{period}_{i}", date_col: day}
            if timezone_offset:
                row[date_col] = f"{day}T12:00:00+08:00"
            # layer0 assignment
            if mix_shift:
                # same per-segment level; only mix changes
                lv = layer0_values[0] if (period == "cur" and rng.random() < 0.65) else rng.choice(layer0_values)
            else:
                lv = layer0_values[0] if (period == "cur" and rng.random() < 0.52) else rng.choice(layer0_values)
            if period == "cur" and rng.random() < 0.05:
                lv = None
            if period == "cur" and rng.random() < 0.04:
                lv = f"{layer0_values[0]}_only"
            row[layer0] = lv
            # planted
            if mix_shift:
                pv = planted_top if (period == "cur" and rng.random() < 0.7) else rng.choice([planted_top, "other_a", "other_b"])
            else:
                pv = planted_top if (period == "cur" and rng.random() < 0.4) else rng.choice([planted_top, "other_a", "other_b"])
            row[planted_col] = pv
            for dim, vals in extra_dims.items():
                row[dim] = rng.choice(vals)
            mean = 50.0
            if not mix_shift:
                if period == "cur" and lv == layer0_values[0]:
                    mean = 85.0
                if period == "cur" and pv == planted_top:
                    mean = mean * 1.25
            amt = float(_amount_series(1, rng, mean=mean)[0])
            if room_tax and rng.random() < 0.3:
                amt = round(amt * 1.1, 2)  # tax included some rows
            row[amount_col] = round(amt, 2)
            if "status" not in row and "status" in extra_dims:
                pass
            rows.append(row)
            if flawed_key and period == "cur" and i % 17 == 0 and i > 0:
                # duplicate key
                dup = dict(row)
                dup[amount_col] = round(amt * 0.5, 2)
                rows.append(dup)
    df = pd.DataFrame(rows)
    if not mix_shift:
        m = period_mask(df, date_col, CUR)
        m0 = m & (df[layer0].astype(str) == str(layer0_values[0]))
        df.loc[m0, amount_col] = (df.loc[m0, amount_col] * 1.55).round(2)
        mp = m & (df[planted_col] == planted_top)
        df.loc[mp, amount_col] = (df.loc[mp, amount_col] * 1.35).round(2)

    if wide_other:
        # add many cut-eligible categorical columns to reach ~24
        for j in range(20):
            col = f"attr_{j:02d}"
            df[col] = [f"v{rng.integers(0, 5)}" for _ in range(len(df))]
        df["cohort"] = [f"c{rng.integers(0, 6)}" for _ in range(len(df))]
        m = period_mask(df, date_col, CUR)
        df.loc[m & (df["cohort"] == "c0"), amount_col] = (df.loc[m & (df["cohort"] == "c0"), amount_col] * 1.8).round(2)
        planted_col = "cohort"
        planted_top = "c0"

    date_cols = [date_col]
    if event_vs_record:
        df["record_time"] = df[date_col]
        df["event_time"] = [(pd.Timestamp(str(x)[:10]) - pd.Timedelta(days=1)).strftime("%Y-%m-%d") for x in df[date_col]]
        date_cols = ["event_time", "record_time"]

    # For residual, use a normalized calendar date column
    work = df.copy()
    if timezone_offset:
        work["_day"] = (
            pd.to_datetime(work[date_col], utc=True).dt.tz_convert(None).dt.strftime("%Y-%m-%d")
        )
        res_date = "_day"
    elif event_vs_record:
        res_date = "event_time"
    else:
        res_date = date_col

    key = [key_name]
    eligible = cut_eligible_mask(df, key, [amount_col], date_cols)
    if wide_other:
        # ensure cohort is outside declared drill families via other
        planted_col = "cohort"
        planted_top = "c0"
    cap = other_cap(len(eligible))
    in_cells = [{layer0: layer0_values[0]}]
    out_cells = [{planted_col: planted_top}]
    res = residual_sets(
        work, amount=amount_col, date_col=res_date, in_network_cells=in_cells,
        outside_cells=out_cells, in_network_dims=[layer0], layer0_dimension=layer0,
    )
    pdelta = cell_delta(work, amount_col, res_date, {planted_col: planted_top})
    planted_share = pdelta / res["delta_t"] if res["delta_t"] else 0.0
    return df, eligible, cap, res, planted_share, pdelta, planted_col, planted_top, key, date_cols


def table_04_rides(rng):
    df = controlled_additive_frame(
        rng,
        key_name="request_id",
        date_col="request_ts",
        amount_col="fare",
        layer0="city",
        layer0_top="metro",
        layer0_other=["suburb", "rural"],
        planted_col="vehicle_type",
        planted_top="xl",
        planted_other=["sedan", "bike"],
        extra_cols={"status": ["completed", "cancelled"]},
        unit=10.0,
        timezone_offset=True,
    )
    key = ["request_id"]
    date_cols = ["request_ts"]
    eligible = cut_eligible_mask(df, key, ["fare"], date_cols)
    cap = other_cap(len(eligible))
    work = df.copy()
    work["_day"] = pd.to_datetime(work["request_ts"], utc=True).dt.tz_convert(None).dt.strftime("%Y-%m-%d")
    in_cells = [{"city": "metro"}]
    out_cells = [{"vehicle_type": "xl"}]
    res = residual_sets(work, amount="fare", date_col="_day", in_network_cells=in_cells,
                        outside_cells=out_cells, in_network_dims=["city"], layer0_dimension="city")
    pdelta = cell_delta(work, "fare", "_day", {"vehicle_type": "xl"})
    planted_share = pdelta / res["delta_t"] if res["delta_t"] else 0
    planted_col, planted_top = "vehicle_type", "xl"
    exploration = base_exploration(
        process={"event": "ride_request", "subject": "request", "grain": "one row is one ride request",
                 "key": key, "fact_kind": "transaction", "why": "ride hailing"},
        must_answer={
            "grain": {"answer": bil("request", "请求"), "evidence": "id", "confidence": "high"},
            "key": {"answer": bil("request_id", "请求号"), "evidence": "unique", "confidence": "high"},
            "time_definition": {"answer": bil("request_ts with zone offset", "带时区的请求时间"), "evidence": "offset", "confidence": "medium"},
            "amount_definition": {"answer": bil("fare", "车费"), "evidence": "fare", "confidence": "high"},
            "status_meaning": {"answer": bil("completed/cancelled", "完成/取消"), "evidence": "status", "confidence": "medium"},
        },
        industry={"template": "travel", "subtype": "ride-hailing", "confidence": "high",
                  "why": "fare, vehicle_type xl, city, request_ts"},
        families={
            "time": {"columns": ["request_ts"], "definition": bil("request time", "请求时间"), "use": "first_cut",
                     "confidence": "medium", "chosen_date": "request_ts", "event_vs_record": "event",
                     "timezone": "UTC+08:00", "yoy_alignment": "same_date", "values": [], "hierarchy": [], "relations": []},
            "geography": {"columns": ["city"], "definition": bil("city band", "城市带"), "use": "drill",
                          "confidence": "high", "values": [], "hierarchy": [], "relations": []},
            "product": {"columns": ["vehicle_type"], "definition": bil("vehicle", "车型"), "use": "filter_only",
                        "confidence": "medium", "values": [], "hierarchy": [], "relations": []},
            "data_quality": {"columns": ["status"], "definition": bil("trip status", "行程状态"), "use": "first_cut",
                             "confidence": "medium", "values": [], "hierarchy": [], "relations": []},
            "other": {"columns": [], "coverage": "unknown", "definition": bil("none", "无"), "use": "filter_only",
                      "confidence": "low", "values": [], "hierarchy": [], "relations": []},
        },
        dimensions={
            "city": {"family": "geography", "meaning": bil("city", "城市"), "label": bil("city", "城市"), "additive": True},
            "vehicle_type": {"family": "product", "meaning": bil("vehicle", "车型"), "label": bil("vehicle_type", "车型"), "additive": True},
            "status": {"family": "data_quality", "meaning": bil("status", "状态"), "label": bil("status", "状态"), "additive": True},
        },
        premortem=bil("timezone parsing may shift days across the cut", "时区解析可能把日期切到错误的一天"),
    )
    expected = {
        "table_id": "04_ride_requests",
        "grain": "request",
        "key": key,
        "relations_true": [],
        "relations_false": [],
        "planted_outside_column": planted_col,
        "planted_top_value": planted_top,
        "planted_share_of_change": round(float(planted_share), 10),
        "planted_period_change": round(float(pdelta), 10),
        "acceptable_date_columns": date_cols,
        "cut_eligible_count": len(eligible),
        "other_cap": cap,
        "cut_eligible_columns": eligible,
        "layer0_dimension": "city",
        "residual": res,
        "mix_shift": False,
        "traps": ["timezone_offset"],
        "industry_expected": {"template": "travel", "subtype": "ride-hailing"},
    }
    write_table("04_ride_requests", df, exploration, expected)


def table_05_ads(rng):
    """Mix shift: placement mix changes, each placement's own level unchanged."""
    rows = []
    # Different levels per placement; mix shifts toward high-level video so total moves
    # while each placement's own mean stays flat.
    level = {"home": 5.0, "sidebar": 8.0, "feed": 12.0, "video": 20.0}
    base_mix = {"home": 0.4, "sidebar": 0.3, "feed": 0.2, "video": 0.1}
    cur_mix = {"home": 0.1, "sidebar": 0.15, "feed": 0.25, "video": 0.5}  # shift to video
    # Stable campaign mix so layer0 is unambiguous by family order + shares.
    camp_mix = {"brand": 0.34, "perf": 0.45, "retarget": 0.21}
    for period, n, mix in (("base", 400, base_mix), ("cur", 400, cur_mix)):
        window = BASE if period == "base" else CUR
        dates = _days(window, max(1, n // 7), rng)[:n]
        while len(dates) < n:
            dates += dates
        placements = rng.choice(list(mix), size=n, p=[mix[k] for k in mix])
        camps = rng.choice(list(camp_mix), size=n, p=[camp_mix[k] for k in camp_mix])
        for i, (day, pl, campaign) in enumerate(zip(dates[:n], placements, camps)):
            amt = level[pl] + float(rng.normal(0, 0.01))
            rows.append({
                "imp_day_id": f"ad_{period}_{i}",
                "day": day,
                "campaign": campaign,
                "placement": pl,
                "amount": round(amt, 4),
                "device": rng.choice(["mobile", "desktop"]),
            })
    df = pd.DataFrame(rows)
    key = ["imp_day_id"]
    eligible = cut_eligible_mask(df, key, ["amount"], ["day"])
    cap = other_cap(len(eligible))
    layer0 = "campaign"
    # In-network cell: largest campaign share of change (still small vs placement mix).
    camp_deltas = {c: cell_delta(df, "amount", "day", {"campaign": c}) for c in df["campaign"].unique()}
    top_camp = max(camp_deltas, key=lambda c: abs(camp_deltas[c]))
    in_cells = [{"campaign": top_camp}]
    layer0 = "campaign"
    out_cells = [{"placement": "video"}]
    res = residual_sets(df, amount="amount", date_col="day", in_network_cells=in_cells,
                        outside_cells=out_cells, in_network_dims=["campaign", "device"], layer0_dimension=layer0)
    pdelta = cell_delta(df, "amount", "day", {"placement": "video"})
    planted_share = pdelta / res["delta_t"] if res["delta_t"] else 0

    exploration = base_exploration(
        process={"event": "impression_day", "subject": "impression", "grain": "impression-day aggregate",
                 "key": key, "fact_kind": "periodic_snapshot", "why": "ads"},
        must_answer={
            "grain": {"answer": bil("impression-day", "曝光-日"), "evidence": "id", "confidence": "high"},
            "key": {"answer": bil("imp_day_id", "键"), "evidence": "unique", "confidence": "high"},
            "time_definition": {"answer": bil("day", "日"), "evidence": "day", "confidence": "high"},
            "amount_definition": {"answer": bil("spend or value", "花费或价值"), "evidence": "amount", "confidence": "medium"},
            "status_meaning": "unknown",
        },
        industry={"template": "generic", "subtype": None, "confidence": "low", "why": "generic ad log"},
        families={
            "time": {"columns": ["day"], "definition": bil("day", "日"), "use": "first_cut", "confidence": "high",
                     "chosen_date": "day", "event_vs_record": "event", "timezone": "unknown", "yoy_alignment": "same_date",
                     "values": [], "hierarchy": [], "relations": []},
            "product": {"columns": ["campaign"], "definition": bil("campaign", "计划"), "use": "drill",
                        "confidence": "medium", "values": [], "hierarchy": [], "relations": []},
            "channel": {"columns": ["placement", "device"], "definition": bil("placement and device", "版位与设备"),
                        "use": "drill", "confidence": "medium", "values": [], "hierarchy": [], "relations": []},
            "other": {"columns": [], "coverage": "unknown", "definition": bil("none", "无"), "use": "filter_only",
                      "confidence": "low", "values": [], "hierarchy": [], "relations": []},
        },
        dimensions={
            "campaign": {"family": "product", "meaning": bil("campaign", "计划"), "label": bil("campaign", "计划"), "additive": True},
            "placement": {"family": "channel", "meaning": bil("placement", "版位"), "label": bil("placement", "版位"), "additive": True},
            "device": {"family": "channel", "meaning": bil("device", "设备"), "label": bil("device", "设备"), "additive": True},
        },
        premortem=bil("mix shift across placements may look like a level change", "版位结构变化可能被误读为水平变化"),
    )
    # Put placement in network channel family but route drills campaign first; scan still finds placement.
    # Spec: planted column outside the network — declare placement as other/filter so route doesn't drill it.
    exploration["families"]["channel"]["columns"] = ["device"]
    exploration["families"]["other"] = {
        "columns": ["placement"], "definition": bil("placement held aside", "版位暂放 other"),
        "use": "filter_only", "confidence": "low", "values": [], "hierarchy": [], "relations": [],
    }
    exploration["dimensions"]["placement"]["family"] = "other"

    expected = {
        "table_id": "05_ad_impressions",
        "grain": "impression_day",
        "key": key,
        "relations_true": [],
        "relations_false": [],
        "planted_outside_column": "placement",
        "planted_top_value": "video",
        "planted_share_of_change": round(float(planted_share), 10),
        "planted_period_change": round(float(pdelta), 10),
        "acceptable_date_columns": ["day"],
        "cut_eligible_count": len(eligible),
        "other_cap": cap,
        "cut_eligible_columns": eligible,
        "layer0_dimension": layer0,
        "residual": res,
        "mix_shift": True,
        "traps": [],
        "industry_expected": {"template": "generic", "force_industry": False},
        "explains_by": "mix",
    }
    write_table("05_ad_impressions", df, exploration, expected)


def table_06_shipments(rng):
    df, eligible, cap, res, planted_share, pdelta, planted_col, planted_top, key, date_cols = _generic_additive(
        rng, table_id="06", grain="shipment", key_name="shipment_id", date_col="ship_date",
        amount_col="amount", layer0="warehouse", layer0_values=["wh_a", "wh_b", "wh_c"],
        planted_col="carrier", planted_top="fastship",
        extra_dims={"status": ["shipped", "returned"]},
        industry={"template": "retail", "subtype": "freight", "confidence": "medium",
                  "why": "warehouse, carrier, shipment_id"},
        traps=["duplicate_rows", "flawed_unique_key"],
        flawed_key=True,
        n_base=320, n_cur=360,
    )
    false_key_note = "exploration declares shipment_id unique but duplicates exist"
    exploration = base_exploration(
        process={"event": "shipment", "subject": "shipment", "grain": "one row is one shipment",
                 "key": key, "fact_kind": "transaction", "why": "freight"},
        must_answer={
            "grain": {"answer": bil("shipment", "运单"), "evidence": "id", "confidence": "medium"},
            "key": {"answer": bil("shipment_id unique", "运单号唯一"), "evidence": "declared", "confidence": "high"},
            "time_definition": {"answer": bil("ship_date", "发货日"), "evidence": "column", "confidence": "high"},
            "amount_definition": {"answer": bil("shipping charge", "运费"), "evidence": "amount", "confidence": "medium"},
            "status_meaning": {"answer": bil("shipped/returned", "已发/退回"), "evidence": "status", "confidence": "medium"},
        },
        industry={"template": "retail", "subtype": "freight", "confidence": "medium",
                  "why": "carrier, warehouse, shipment"},
        families={
            "time": {"columns": ["ship_date"], "definition": bil("ship date", "发货日"), "use": "first_cut",
                     "confidence": "high", "chosen_date": "ship_date", "event_vs_record": "event",
                     "timezone": "unknown", "yoy_alignment": "same_date", "values": [], "hierarchy": [], "relations": []},
            "geography": {"columns": ["warehouse"], "definition": bil("warehouse", "仓"), "use": "drill",
                          "confidence": "high", "values": [], "hierarchy": [], "relations": []},
            "channel": {"columns": ["carrier"], "definition": bil("carrier", "承运商"), "use": "filter_only",
                        "confidence": "medium", "values": [], "hierarchy": [], "relations": []},
            "data_quality": {"columns": ["status"], "definition": bil("status", "状态"), "use": "first_cut",
                             "confidence": "medium", "values": [], "hierarchy": [], "relations": []},
            "other": {"columns": [], "coverage": "unknown", "definition": bil("none", "无"), "use": "filter_only",
                      "confidence": "low", "values": [], "hierarchy": [], "relations": []},
        },
        dimensions={
            "warehouse": {"family": "geography", "meaning": bil("warehouse", "仓"), "label": bil("warehouse", "仓"), "additive": True},
            "carrier": {"family": "channel", "meaning": bil("carrier", "承运商"), "label": bil("carrier", "承运商"), "additive": True},
            "status": {"family": "data_quality", "meaning": bil("status", "状态"), "label": bil("status", "状态"), "additive": True},
        },
        premortem=bil("duplicate shipment rows may inflate the change", "重复运单行可能抬高变动"),
    )
    expected = {
        "table_id": "06_shipments",
        "grain": "shipment",
        "key": key,
        "key_unique": False,
        "grain_suspect_expected": True,
        "relations_true": [],
        "relations_false": [],
        "planted_outside_column": planted_col,
        "planted_top_value": planted_top,
        "planted_share_of_change": round(float(planted_share), 10),
        "planted_period_change": round(float(pdelta), 10),
        "acceptable_date_columns": date_cols,
        "cut_eligible_count": len(eligible),
        "other_cap": cap,
        "cut_eligible_columns": eligible,
        "layer0_dimension": "warehouse",
        "residual": res,
        "mix_shift": False,
        "traps": ["duplicate_rows", "flawed_unique_key"],
        "flaw_note": false_key_note,
        "industry_expected": {"template": "retail", "subtype": "freight"},
    }
    write_table("06_shipments", df, exploration, expected)


def table_07_clinic(rng):
    """Clinic appointments; referral_type mix shift; status codes."""
    rows = []
    level = {"self": 40.0, "gp": 60.0, "specialist": 120.0, "er": 200.0}
    base_mix = {"self": 0.5, "gp": 0.3, "specialist": 0.15, "er": 0.05}
    cur_mix = {"self": 0.15, "gp": 0.2, "specialist": 0.45, "er": 0.2}
    dept_mix = {"general": 0.5, "cardio": 0.3, "ortho": 0.2}
    for period, n, mix in (("base", 360, base_mix), ("cur", 360, cur_mix)):
        window = BASE if period == "base" else CUR
        dates = _days(window, max(1, n // 7), rng)[:n]
        while len(dates) < n:
            dates += dates
        refs = rng.choice(list(mix), size=n, p=[mix[k] for k in mix])
        depts = rng.choice(list(dept_mix), size=n, p=[dept_mix[k] for k in dept_mix])
        for i, (day, ref, dept) in enumerate(zip(dates[:n], refs, depts)):
            rows.append({
                "appointment_id": f"ap_{period}_{i}",
                "appt_date": day,
                "department": dept,
                "referral_type": ref,
                "amount": round(level[ref] + float(rng.normal(0, 0.02)), 2),
                "status": rng.choice([1, 2, 3], p=[0.85, 0.1, 0.05]),
            })
    df = pd.DataFrame(rows)
    key = ["appointment_id"]
    eligible = cut_eligible_mask(df, key, ["amount"], ["appt_date"])
    cap = other_cap(len(eligible))
    layer0 = "department"
    dept_deltas = {c: cell_delta(df, "amount", "appt_date", {"department": c}) for c in df["department"].unique()}
    top_dept = max(dept_deltas, key=lambda c: abs(dept_deltas[c]))
    in_cells = [{"department": top_dept}]
    out_cells = [{"referral_type": "specialist"}]
    res = residual_sets(df, amount="amount", date_col="appt_date", in_network_cells=in_cells,
                        outside_cells=out_cells, in_network_dims=["department"], layer0_dimension=layer0)
    pdelta = cell_delta(df, "amount", "appt_date", {"referral_type": "specialist"})
    planted_share = pdelta / res["delta_t"] if res["delta_t"] else 0

    exploration = base_exploration(
        process={"event": "appointment", "subject": "appointment", "grain": "one row is one appointment",
                 "key": key, "fact_kind": "transaction", "why": "clinic"},
        must_answer={
            "grain": {"answer": bil("appointment", "预约"), "evidence": "id", "confidence": "high"},
            "key": {"answer": bil("appointment_id", "预约号"), "evidence": "unique", "confidence": "high"},
            "time_definition": {"answer": bil("appt_date", "预约日"), "evidence": "column", "confidence": "high"},
            "amount_definition": {"answer": bil("fee", "费用"), "evidence": "amount", "confidence": "medium"},
            "status_meaning": "unknown",
        },
        industry={"template": "generic", "confidence": "low", "why": "clinic-like but no strong retail/travel/saas text"},
        families={
            "time": {"columns": ["appt_date"], "definition": bil("appointment date", "预约日"), "use": "first_cut",
                     "confidence": "high", "chosen_date": "appt_date", "event_vs_record": "event",
                     "timezone": "unknown", "yoy_alignment": "same_date", "values": [], "hierarchy": [], "relations": []},
            "product": {"columns": ["department"], "definition": bil("department", "科室"), "use": "drill",
                        "confidence": "medium", "values": [], "hierarchy": [], "relations": []},
            "other": {"columns": ["referral_type"], "definition": bil("referral", "转诊"), "use": "filter_only",
                      "confidence": "low", "values": [], "hierarchy": [], "relations": []},
            "data_quality": {"columns": ["status"], "definition": bil("status codes", "状态码"), "use": "first_cut",
                             "confidence": "low", "values": [], "hierarchy": [], "relations": []},
        },
        dimensions={
            "department": {"family": "product", "meaning": bil("dept", "科室"), "label": bil("department", "科室"), "additive": True},
            "referral_type": {"family": "other", "meaning": bil("referral", "转诊"), "label": bil("referral_type", "转诊类型"), "additive": True},
            "status": {"family": "data_quality", "meaning": bil("code", "码"), "label": bil("status", "状态"), "additive": True},
        },
        premortem=bil("referral mix or status codes may overturn department first cut",
                      "转诊结构或状态码可能推翻以科室为先的拆分"),
    )
    expected = {
        "table_id": "07_clinic_appointments",
        "grain": "appointment",
        "key": key,
        "relations_true": [],
        "relations_false": [],
        "planted_outside_column": "referral_type",
        "planted_top_value": "specialist",
        "planted_share_of_change": round(float(planted_share), 10),
        "planted_period_change": round(float(pdelta), 10),
        "acceptable_date_columns": ["appt_date"],
        "cut_eligible_count": len(eligible),
        "other_cap": cap,
        "cut_eligible_columns": eligible,
        "layer0_dimension": layer0,
        "residual": res,
        "mix_shift": True,
        "traps": ["status_codes"],
        "industry_expected": {"template": "generic", "force_industry": False},
        "explains_by": "mix",
    }
    write_table("07_clinic_appointments", df, exploration, expected)


def table_08_course(rng):
    df, eligible, cap, res, planted_share, pdelta, planted_col, planted_top, key, date_cols = _generic_additive(
        rng, table_id="08", grain="enrolment", key_name="enrolment_id", date_col="enrol_date",
        amount_col="tuition", layer0="program", layer0_values=["mba", "cert", "bootcamp"],
        planted_col="cohort", planted_top="c0",
        extra_dims={"status": ["active", "withdrawn"], "campus": ["north", "south", "online"]},
        industry={"template": "generic", "confidence": "low", "why": "education-like sparse signals"},
        traps=["two_grains_wide_table"],
        wide_other=True,
        n_base=400, n_cur=450,
    )
    # five columns in other including cohort; cap is 6 for 24 eligible
    other_cols = ["cohort", "attr_00", "attr_01", "attr_02", "attr_03"]
    assert planted_col == "cohort"
    exploration = base_exploration(
        process={"event": "enrolment", "subject": "enrolment", "grain": "one row is one enrolment (wide table may mix grains)",
                 "key": key, "fact_kind": "transaction", "why": "courses"},
        must_answer={
            "grain": {"answer": bil("enrolment", "报名"), "evidence": "id", "confidence": "medium"},
            "key": {"answer": bil("enrolment_id", "报名号"), "evidence": "unique", "confidence": "high"},
            "time_definition": {"answer": bil("enrol_date", "报名日"), "evidence": "column", "confidence": "high"},
            "amount_definition": {"answer": bil("tuition", "学费"), "evidence": "tuition", "confidence": "high"},
            "status_meaning": {"answer": bil("active/withdrawn", "在读/退学"), "evidence": "status", "confidence": "medium"},
        },
        industry={"template": "generic", "confidence": "low", "why": "no strong industry text"},
        families={
            "time": {"columns": ["enrol_date"], "definition": bil("enrol date", "报名日"), "use": "first_cut",
                     "confidence": "high", "chosen_date": "enrol_date", "event_vs_record": "event",
                     "timezone": "unknown", "yoy_alignment": "same_date", "values": [], "hierarchy": [], "relations": []},
            "product": {"columns": ["program"], "definition": bil("program", "项目"), "use": "drill",
                        "confidence": "high", "values": [], "hierarchy": [], "relations": []},
            "geography": {"columns": ["campus"], "definition": bil("campus", "校区"), "use": "drill",
                          "confidence": "medium", "values": [], "hierarchy": [], "relations": []},
            "data_quality": {"columns": ["status"], "definition": bil("status", "状态"), "use": "first_cut",
                             "confidence": "medium", "values": [], "hierarchy": [], "relations": []},
            "other": {"columns": other_cols, "definition": bil("misc attributes and cohort", "杂项与 cohort"),
                      "use": "filter_only", "confidence": "low", "values": [], "hierarchy": [], "relations": []},
        },
        dimensions={
            "program": {"family": "product", "meaning": bil("program", "项目"), "label": bil("program", "项目"), "additive": True},
            "campus": {"family": "geography", "meaning": bil("campus", "校区"), "label": bil("campus", "校区"), "additive": True},
            "cohort": {"family": "other", "meaning": bil("cohort", "队列"), "label": bil("cohort", "队列"), "additive": True},
            "status": {"family": "data_quality", "meaning": bil("status", "状态"), "label": bil("status", "状态"), "additive": True},
            **{c: {"family": "other", "meaning": bil(c, c), "label": bil(c, c), "additive": True} for c in other_cols if c != "cohort"},
        },
        premortem=bil("wide table may mix enrolment and course-run grains", "宽表可能混入两种粒度"),
    )
    expected = {
        "table_id": "08_course_enrolments",
        "grain": "enrolment",
        "key": key,
        "relations_true": [],
        "relations_false": [],
        "planted_outside_column": "cohort",
        "planted_top_value": "c0",
        "planted_share_of_change": round(float(planted_share), 10),
        "planted_period_change": round(float(pdelta), 10),
        "acceptable_date_columns": date_cols,
        "cut_eligible_count": len(eligible),
        "other_cap": cap,
        "cut_eligible_columns": eligible,
        "other_columns_in_exploration": other_cols,
        "layer0_dimension": "program",
        "residual": res,
        "mix_shift": False,
        "traps": ["two_grains_wide_table"],
        "industry_expected": {"template": "generic", "force_industry": False},
    }
    assert len(other_cols) <= cap, (len(other_cols), cap, len(eligible))
    write_table("08_course_enrolments", df, exploration, expected)


def table_09_hotel(rng):
    df = controlled_additive_frame(
        rng,
        key_name="stay_id",
        date_col="stay_date",
        amount_col="amount",
        layer0="property",
        layer0_top="prop_a",
        layer0_other=["prop_b", "prop_c"],
        planted_col="room_class",
        planted_top="suite",
        planted_other=["standard", "deluxe"],
        extra_cols={"status": ["checked_out", "no_show"], "channel": ["ota", "direct", "corp"]},
        unit=10.0,
    )
    # tax included on some rows only — same indices in both periods so background Δ stays ~0
    idx = df.index.to_numpy()
    tax = (idx % 10) < 3
    df.loc[tax, "amount"] = (df.loc[tax, "amount"] * 1.1).round(2)
    key = ["stay_id"]
    date_cols = ["stay_date"]
    eligible = cut_eligible_mask(df, key, ["amount"], date_cols)
    cap = other_cap(len(eligible))
    in_cells = [{"property": "prop_a"}]
    out_cells = [{"room_class": "suite"}]
    res = residual_sets(df, amount="amount", date_col="stay_date", in_network_cells=in_cells,
                        outside_cells=out_cells, in_network_dims=["property", "channel"], layer0_dimension="property")
    pdelta = cell_delta(df, "amount", "stay_date", {"room_class": "suite"})
    planted_share = pdelta / res["delta_t"] if res["delta_t"] else 0
    planted_col, planted_top = "room_class", "suite"
    exploration = base_exploration(
        process={"event": "stay", "subject": "stay", "grain": "one row is one hotel stay",
                 "key": key, "fact_kind": "transaction", "why": "hotel"},
        must_answer={
            "grain": {"answer": bil("stay", "入住"), "evidence": "id", "confidence": "high"},
            "key": {"answer": bil("stay_id", "入住号"), "evidence": "unique", "confidence": "high"},
            "time_definition": {"answer": bil("stay_date", "入住日"), "evidence": "column", "confidence": "high"},
            "amount_definition": {"answer": bil("room revenue; tax sometimes included", "房费；部分含税"), "evidence": "amounts", "confidence": "low"},
            "status_meaning": {"answer": bil("checked_out/no_show", "已退/未到"), "evidence": "status", "confidence": "medium"},
        },
        industry={"template": "travel", "subtype": "travel", "confidence": "high",
                  "why": "room_class, property, ota"},
        families={
            "time": {"columns": ["stay_date"], "definition": bil("stay date", "入住日"), "use": "first_cut",
                     "confidence": "high", "chosen_date": "stay_date", "event_vs_record": "event",
                     "timezone": "unknown", "yoy_alignment": "same_date", "values": [], "hierarchy": [], "relations": []},
            "geography": {"columns": ["property"], "definition": bil("property", "门店"), "use": "drill",
                          "confidence": "high", "values": [], "hierarchy": [], "relations": []},
            "product": {"columns": ["room_class"], "definition": bil("room class", "房型"), "use": "filter_only",
                        "confidence": "medium", "values": [], "hierarchy": [], "relations": []},
            "channel": {"columns": ["channel"], "definition": bil("booking channel", "预订渠道"), "use": "drill",
                        "confidence": "high", "values": [], "hierarchy": [], "relations": []},
            "data_quality": {"columns": ["status"], "definition": bil("stay status", "入住状态"), "use": "first_cut",
                             "confidence": "medium", "values": [], "hierarchy": [], "relations": []},
            "other": {"columns": [], "coverage": "unknown", "definition": bil("none", "无"), "use": "filter_only",
                      "confidence": "low", "values": [], "hierarchy": [], "relations": []},
        },
        dimensions={
            "property": {"family": "geography", "meaning": bil("property", "门店"), "label": bil("property", "门店"), "additive": True},
            "room_class": {"family": "product", "meaning": bil("room", "房型"), "label": bil("room_class", "房型"), "additive": True},
            "channel": {"family": "channel", "meaning": bil("channel", "渠道"), "label": bil("channel", "渠道"), "additive": True},
            "status": {"family": "data_quality", "meaning": bil("status", "状态"), "label": bil("status", "状态"), "additive": True},
        },
        premortem=bil("tax-included rows may inflate suite share", "含税行可能抬高套房占比"),
    )
    expected = {
        "table_id": "09_hotel_stays",
        "grain": "stay",
        "key": key,
        "relations_true": [],
        "relations_false": [],
        "planted_outside_column": planted_col,
        "planted_top_value": planted_top,
        "planted_share_of_change": round(float(planted_share), 10),
        "planted_period_change": round(float(pdelta), 10),
        "acceptable_date_columns": date_cols,
        "cut_eligible_count": len(eligible),
        "other_cap": cap,
        "cut_eligible_columns": eligible,
        "layer0_dimension": "property",
        "residual": res,
        "mix_shift": False,
        "traps": ["tax_included_some_rows"],
        "industry_expected": {"template": "travel", "subtype": "travel"},
    }
    write_table("09_hotel_stays", df, exploration, expected)


def table_10_energy(rng):
    rows = []
    # Shift mix toward high-level peak so the total rises while own levels stay flat.
    level = {"peak": 12.0, "offpeak": 4.0, "shoulder": 8.0}
    base_mix = {"peak": 0.2, "offpeak": 0.5, "shoulder": 0.3}
    cur_mix = {"peak": 0.55, "offpeak": 0.2, "shoulder": 0.25}
    meter_mix = {"m1": 0.4, "m2": 0.3, "m3": 0.2, "m4": 0.1}
    for period, n, mix in (("base", 380, base_mix), ("cur", 380, cur_mix)):
        window = BASE if period == "base" else CUR
        dates = _days(window, max(1, n // 7), rng)[:n]
        while len(dates) < n:
            dates += dates
        tariffs = rng.choice(list(mix), size=n, p=[mix[k] for k in mix])
        meters = rng.choice(list(meter_mix), size=n, p=[meter_mix[k] for k in meter_mix])
        for i, (day, tar, meter) in enumerate(zip(dates[:n], tariffs, meters)):
            event = day
            record = (pd.Timestamp(day) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
            rows.append({
                "reading_id": f"er_{period}_{i}",
                "event_time": event,
                "record_time": record,
                "meter": meter,
                "tariff": tar,
                "amount": round(level[tar] + float(rng.normal(0, 0.01)), 4),
            })
    df = pd.DataFrame(rows)
    key = ["reading_id"]
    eligible = cut_eligible_mask(df, key, ["amount"], ["event_time", "record_time"])
    cap = other_cap(len(eligible))
    layer0 = "meter"
    meter_deltas = {c: cell_delta(df, "amount", "event_time", {"meter": c}) for c in df["meter"].unique()}
    top_meter = max(meter_deltas, key=lambda c: abs(meter_deltas[c]))
    in_cells = [{"meter": top_meter}]
    out_cells = [{"tariff": "peak"}]
    res = residual_sets(df, amount="amount", date_col="event_time", in_network_cells=in_cells,
                        outside_cells=out_cells, in_network_dims=["meter"], layer0_dimension=layer0)
    pdelta = cell_delta(df, "amount", "event_time", {"tariff": "peak"})
    planted_share = pdelta / res["delta_t"] if res["delta_t"] else 0

    exploration = base_exploration(
        process={"event": "meter_day", "subject": "reading", "grain": "meter-day reading",
                 "key": key, "fact_kind": "periodic_snapshot", "why": "energy"},
        must_answer={
            "grain": {"answer": bil("meter-day", "表计-日"), "evidence": "id", "confidence": "high"},
            "key": {"answer": bil("reading_id", "读数号"), "evidence": "unique", "confidence": "high"},
            "time_definition": {"answer": bil("event_time not record_time", "用事件时间而非入账时间"), "evidence": "two times", "confidence": "medium"},
            "amount_definition": {"answer": bil("kWh value", "电量价值"), "evidence": "amount", "confidence": "medium"},
            "status_meaning": "unknown",
        },
        industry={"template": "generic", "confidence": "low", "why": "utility readings without retail/travel text"},
        families={
            "time": {"columns": ["event_time", "record_time"], "definition": bil("event vs record", "事件与入账"),
                     "use": "first_cut", "confidence": "medium", "chosen_date": "event_time",
                     "event_vs_record": "event", "timezone": "unknown", "yoy_alignment": "same_date",
                     "values": [], "hierarchy": [], "relations": []},
            "product": {"columns": ["meter"], "definition": bil("meter", "表计"), "use": "drill",
                        "confidence": "medium", "values": [], "hierarchy": [], "relations": []},
            "other": {"columns": ["tariff"], "definition": bil("tariff band", "电价档"), "use": "filter_only",
                      "confidence": "low", "values": [], "hierarchy": [], "relations": []},
        },
        dimensions={
            "meter": {"family": "product", "meaning": bil("meter", "表计"), "label": bil("meter", "表计"), "additive": True},
            "tariff": {"family": "other", "meaning": bil("tariff", "电价档"), "label": bil("tariff", "电价档"), "additive": True},
        },
        premortem=bil("using record_time instead of event_time would shift the periods",
                      "若用入账时间而非事件时间，对比窗口会错位"),
    )
    expected = {
        "table_id": "10_energy_readings",
        "grain": "meter_day",
        "key": key,
        "relations_true": [],
        "relations_false": [],
        "planted_outside_column": "tariff",
        "planted_top_value": "peak",
        "planted_share_of_change": round(float(planted_share), 10),
        "planted_period_change": round(float(pdelta), 10),
        "acceptable_date_columns": ["event_time", "record_time"],
        "cut_eligible_count": len(eligible),
        "other_cap": cap,
        "cut_eligible_columns": eligible,
        "layer0_dimension": layer0,
        "residual": res,
        "mix_shift": True,
        "traps": ["event_vs_record_time"],
        "industry_expected": {"template": "generic", "force_industry": False},
        "explains_by": "mix",
    }
    write_table("10_energy_readings", df, exploration, expected)


def main():
    rng = np.random.default_rng(SEED)
    table_01_retail(rng)
    table_02_subscriptions(rng)
    table_03_travel(rng)
    table_04_rides(rng)
    table_05_ads(rng)
    table_06_shipments(rng)
    table_07_clinic(rng)
    table_08_course(rng)
    table_09_hotel(rng)
    table_10_energy(rng)
    # summary stamp
    stamp = {
        "seed": SEED,
        "base": list(BASE),
        "cur": list(CUR),
        "generator": "make_fixtures.py",
        "umbrella": {"en": "onboarding", "zh": "入职"},
        "steps": {
            "E0": {"en": "E0 intake", "zh": "E0 交表认数"},
            "E1": {"en": "E1 probe and questions", "zh": "E1 问答探查"},
            "E2": {"en": "E2 confirm and write the network", "zh": "E2 确认建网"},
        },
        "note": "Understanding fixtures cover E1 exploration drafts; E2 writes the network after confirm. Analysis remains AIB P0–P5; P2 uses the E2 network as a route, not a boundary. Not S2. Not E10/E11/E12.",
    }
    _dump(ROOT / "GENERATOR.yaml", stamp)
    print("wrote 10 understanding tables under", ROOT)


if __name__ == "__main__":
    main()
