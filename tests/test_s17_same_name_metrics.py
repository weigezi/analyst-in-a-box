"""S-17: same-named metric columns on two confirmed tables must not silently overwrite.

When the user picks the same column name as a metric on both the main table and a
business/detail table, both metrics are kept with table-qualified ids. When only
one side is chosen, the plain column id is unchanged.

All tables are invented here (seed 17); nothing is read from outside tmp_path.
"""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from aib import intake


def _rng():
    return np.random.default_rng(17)


def _shop_frames(extra_item_col=False, with_cogs=False):
    """orders (main) + order_items (detail), both with price_usd; item prices sum to the order total."""
    rng = _rng()
    n_orders = 180
    oid = np.arange(1, n_orders + 1)
    placed = pd.Timestamp("2025-01-01") + pd.to_timedelta(rng.integers(0, 45 * 24 * 60, n_orders), unit="m")
    per = rng.choice([1, 2, 3], n_orders, p=[0.65, 0.25, 0.10])
    items = pd.DataFrame({
        "item_id": np.arange(1, int(per.sum()) + 1),
        "order_id": np.repeat(oid, per),
        "created_at": np.repeat(placed, per),
        "price_usd": rng.uniform(5, 80, int(per.sum())).round(2),
        "sku": rng.choice(list("WXYZ"), int(per.sum())),
    })
    if with_cogs:
        items["cogs_usd"] = rng.uniform(1, 40, int(per.sum())).round(2)
    if extra_item_col:
        items["line_fee"] = rng.uniform(1, 9, int(per.sum())).round(2)
    amount = items.groupby("order_id").price_usd.sum().round(2).reindex(oid).values
    orders = pd.DataFrame({
        "order_id": oid,
        "created_at": placed,
        "price_usd": amount,
        "channel": rng.choice(["search", "social", "direct"], n_orders),
        "device": rng.choice(["mobile", "desktop"], n_orders),
    })
    if with_cogs:
        orders["cogs_usd"] = items.groupby("order_id").cogs_usd.sum().round(2).reindex(oid).values
    return {"orders": orders, "order_items": items}


def _init(tmp_path, frames, lang="en"):
    folder = tmp_path / "tables"
    folder.mkdir(exist_ok=True)
    for name, df in frames.items():
        df.to_csv(folder / f"{name}.csv", index=False)
    return intake.init([folder], tmp_path / "ws", lang=lang)


def _base_answers(d, *, main_price="amount", items_price="amount", north_star="price_usd",
                  items_kind="business", extra_item_roles=None):
    """Answers for the shop shape. Follow-up role answers for detail number columns are included."""
    ans = {}
    for q in d["questions"]:
        i = q["id"]
        if i.startswith(("kind:", "link:")):
            if i == "kind:order_items":
                ans[i] = items_kind
            else:
                ans[i] = q["suggested"]
        elif i.startswith("role:"):
            ans[i] = "skip"
        elif i == "measure_columns":
            opts = [o["value"] for o in q["options"]]
            picked = [c for c in opts if c == "price_usd"] if main_price != "skip" else []
            ans[i] = picked
            ans["measure_roles"] = {c: main_price for c in picked}
    ans["role:order_items.price_usd"] = items_price
    ans["role:order_items.item_id"] = "skip"
    ans["role:order_items.order_id"] = "skip"
    for k, v in (extra_item_roles or {}).items():
        ans[k] = v
    ans.update({
        "main_table": d["main"],
        "date_column": "created_at",
        "order_id": "order_id",
        "template": "orders",
        "north_star": north_star,
        "dimensions": ["channel", "device"],
        "unit_price": "none",
        "sum_columns": [],
        "reversal_column": "none",
        "single_point_share": 0.5,
    })
    for q in d["questions"]:
        if q["id"] not in ans and "suggested" in q:
            ans[q["id"]] = q["suggested"]
    return ans


def _confirm(ws, answers, rounds=3):
    """confirm, answering any NeedsAnswers follow-ups with skip (unless already set)."""
    ans = dict(answers)
    last = None
    for _ in range(rounds):
        try:
            return intake.confirm(ws, ans)
        except intake.NeedsAnswers as e:
            last = e
            for q in e.questions:
                if q["id"] not in ans:
                    if q["id"].startswith("role:"):
                        ans[q["id"]] = "skip"
                    elif "suggested" in q:
                        ans[q["id"]] = q["suggested"]
                    else:
                        ans[q["id"]] = "skip"
    raise last


def _model(ws):
    return yaml.safe_load((Path(ws) / "model.yaml").read_text(encoding="utf-8"))


# ---------- conflict: both tables pick price_usd ----------

def test_same_name_amount_on_main_and_detail_keeps_both_with_table_ids(tmp_path):
    d = _init(tmp_path, _shop_frames())
    assert d["main"] == "orders"
    # system already recognised the detail relationship
    assert any(g.get("child") == "order_items" and g.get("parent") == "orders" for g in d.get("grain", []))

    out = _confirm(tmp_path / "ws", _base_answers(d, main_price="amount", items_price="amount"))
    model = _model(tmp_path / "ws")
    metrics, measures = model["metrics"], model["measures"]

    assert "orders__price_usd" in metrics
    assert "order_items__price_usd" in metrics
    assert "price_usd" not in metrics  # conflict renamed both; bare id must not silently mean one of them

    assert "m_orders__price_usd" in measures
    assert "m_order_items__price_usd" in measures
    assert "m_price_usd" not in measures

    assert measures["m_orders__price_usd"]["source"] == "orders"
    assert measures["m_order_items__price_usd"]["source"] == "order_items"
    assert metrics["orders__price_usd"]["measure"] == "m_orders__price_usd"
    assert metrics["order_items__price_usd"]["measure"] == "m_order_items__price_usd"

    # main-table metric keeps cut dimensions; detail one must not overwrite it away
    assert set(measures["m_orders__price_usd"].get("dimensions") or []) >= {"channel", "device"}

    # labels distinguish the two using column name + table name (no role-based business guess)
    lab_main = metrics["orders__price_usd"]["label"]
    lab_items = metrics["order_items__price_usd"]["label"]
    assert lab_main != lab_items
    assert "orders" in lab_main["en"] and "orders" in lab_main["zh"]
    assert "order_items" in lab_items["en"] and "order_items" in lab_items["zh"]

    # bilingual plain-language note in problems (no silent overwrite)
    joined = "\n".join(str(p) for p in out["problems"])
    assert "price_usd" in joined and "orders" in joined and "order_items" in joined
    assert lab_main["zh"] in joined and lab_items["zh"] in joined
    assert lab_main["en"] in joined and lab_items["en"] in joined
    assert ("都有" in joined and "两个都保留" in joined) or ("both" in joined.lower() and "kept" in joined.lower())
    # main-vs-detail: north star and 客单价 each named with the actual id (both languages)
    assert "北极星按『orders__price_usd』算" in joined and "the north star uses 'orders__price_usd'" in joined
    assert "客单价按『orders__price_usd』算" in joined and "average order value uses 'orders__price_usd'" in joined
    assert "比率和北极星按" not in joined and "Ratios and the north star use" not in joined


def test_conflict_north_star_bare_name_maps_to_main_table_id(tmp_path):
    d = _init(tmp_path, _shop_frames())
    out = _confirm(tmp_path / "ws", _base_answers(d, north_star="price_usd"))
    model = _model(tmp_path / "ws")

    assert model["north_star"] == "orders__price_usd"
    assert out["north_star"] == "orders__price_usd"

    # by_role / ratio / identity point at the main table's qualified id
    amount_id = "orders__price_usd"
    assert amount_id in model["metrics"]
    per_id = model["metrics"].get("per_id")
    assert per_id is not None
    assert per_id["numerator"] == amount_id
    assert any(i.get("left") == amount_id for i in model.get("identities") or [])


def test_conflict_north_star_already_qualified_is_respected(tmp_path):
    d = _init(tmp_path, _shop_frames())
    out = _confirm(tmp_path / "ws", _base_answers(d, north_star="order_items__price_usd"))
    model = _model(tmp_path / "ws")
    assert model["north_star"] == "order_items__price_usd"
    assert out["north_star"] == "order_items__price_usd"


# ---------- legal: main skips, detail keeps plain id ----------

def test_main_skip_detail_amount_keeps_plain_price_usd_id(tmp_path):
    d = _init(tmp_path, _shop_frames())
    out = _confirm(tmp_path / "ws", _base_answers(d, main_price="skip", items_price="amount",
                                                 north_star="price_usd"))
    model = _model(tmp_path / "ws")
    metrics, measures = model["metrics"], model["measures"]

    assert "price_usd" in metrics
    assert "orders__price_usd" not in metrics
    assert "order_items__price_usd" not in metrics
    assert measures["m_price_usd"]["source"] == "order_items"
    assert metrics["price_usd"]["measure"] == "m_price_usd"
    assert model["north_star"] == "price_usd"
    # no conflict note when only one side was chosen
    joined = "\n".join(str(p) for p in out["problems"])
    assert "两个都保留" not in joined
    assert "Both are kept" not in joined


# ---------- non-conflict: column only on one table ----------

def test_column_only_on_detail_keeps_plain_id(tmp_path):
    d = _init(tmp_path, _shop_frames(extra_item_col=True))
    ans = _base_answers(d, main_price="amount", items_price="skip",
                        extra_item_roles={"role:order_items.line_fee": "amount",
                                          "role:order_items.price_usd": "skip"})
    out = _confirm(tmp_path / "ws", ans)
    model = _model(tmp_path / "ws")
    metrics, measures = model["metrics"], model["measures"]

    # main's price_usd alone → plain id; detail-only line_fee → plain id
    assert "price_usd" in metrics
    assert measures["m_price_usd"]["source"] == "orders"
    assert "line_fee" in metrics
    assert measures["m_line_fee"]["source"] == "order_items"
    assert "orders__price_usd" not in metrics
    assert "order_items__line_fee" not in metrics
    joined = "\n".join(str(p) for p in out["problems"])
    assert "两个都保留" not in joined
    assert "Both are kept" not in joined


# ---------- order independence: detail specs / files first ----------

def test_detail_specs_before_main_still_prefers_confirmed_main_for_by_role():
    """build_metrics must prefer main_source explicitly, not whoever appears first in specs."""
    from aib import draft

    said = {"kind": "user", "date": "2025-01-01"}
    names = {"price_usd": draft.readable("price_usd")}
    detail_first = [
        {"column": "price_usd", "role": "amount", "source": "order_items", "date": "created_at",
         "dimensions": []},
        {"column": "price_usd", "role": "amount", "source": "orders", "date": "created_at",
         "dimensions": ["channel", "device"]},
    ]
    main_first = list(reversed(detail_first))
    id_spec = {"column": "order_id", "source": "orders", "date": "created_at",
               "dimensions": ["channel", "device"]}

    for specs in (detail_first, main_first):
        conflicts = []
        measures, metrics, identities, by_role = draft.build_metrics(
            specs, id_spec, "orders", said, names, conflicts_out=conflicts, main_source="orders")
        assert "orders__price_usd" in metrics and "order_items__price_usd" in metrics
        assert measures["m_orders__price_usd"]["source"] == "orders"
        assert measures["m_order_items__price_usd"]["source"] == "order_items"
        assert by_role["amount"] == "orders__price_usd"
        assert metrics["per_id"]["numerator"] == "orders__price_usd"
        assert any(i.get("left") == "orders__price_usd" for i in identities)
        lab_o, lab_i = metrics["orders__price_usd"]["label"], metrics["order_items__price_usd"]["label"]
        assert lab_o != lab_i and "orders" in lab_o["en"] and "order_items" in lab_i["en"]
        assert conflicts and conflicts[0]["main_source"] == "orders"


@pytest.mark.parametrize("detail_name", ["aa_items", "zz_items"])
def test_detail_table_name_sort_before_or_after_main_same_conflict_result(tmp_path, detail_name):
    """intake lists tables via sorted(); renaming the detail so it sorts before or after
    'orders' must not change main preference for conflict ids / north_star."""
    frames = _shop_frames()
    frames = {"orders": frames["orders"], detail_name: frames["order_items"]}
    d = _init(tmp_path, frames)
    assert d["main"] == "orders"
    # answers helper hard-codes order_items role keys — build answers for the renamed detail
    ans = _base_answers(d, north_star="price_usd")
    # rewrite kind/role keys from order_items → detail_name when the helper used the old name
    if "kind:order_items" in ans:
        ans[f"kind:{detail_name}"] = ans.pop("kind:order_items")
    for old in list(ans):
        if old.startswith("role:order_items."):
            ans[old.replace("role:order_items.", f"role:{detail_name}.", 1)] = ans.pop(old)
        if old.startswith("link:") and "order_items" in old:
            ans[old.replace("order_items", detail_name)] = ans.pop(old)
    ans[f"kind:{detail_name}"] = "business"
    ans[f"role:{detail_name}.price_usd"] = "amount"
    ans[f"role:{detail_name}.item_id"] = "skip"
    ans[f"role:{detail_name}.order_id"] = "skip"
    out = _confirm(tmp_path / "ws", ans)
    model = _model(tmp_path / "ws")
    detail_id = f"{detail_name}__price_usd"
    assert "orders__price_usd" in model["metrics"] and detail_id in model["metrics"]
    assert model["north_star"] == "orders__price_usd"
    assert out["north_star"] == "orders__price_usd"
    assert model["metrics"]["per_id"]["numerator"] == "orders__price_usd"
    lab_o = model["metrics"]["orders__price_usd"]["label"]
    lab_d = model["metrics"][detail_id]["label"]
    assert lab_o != lab_d and "orders" in lab_o["en"] and detail_name in lab_d["en"]
    joined = "\n".join(str(p) for p in out["problems"])
    assert "北极星按『orders__price_usd』算" in joined and "the north star uses 'orders__price_usd'" in joined
    assert "客单价按『orders__price_usd』算" in joined and "average order value uses 'orders__price_usd'" in joined
    assert "比率和北极星按" not in joined and "Ratios and the north star use" not in joined


def test_main_detail_conflict_north_star_detail_splits_north_and_aov_tips(tmp_path):
    """north_star = detail id: tip must split — north star says detail, 客单价 says main; never bundle them."""
    d = _init(tmp_path, _shop_frames())
    out = _confirm(tmp_path / "ws", _base_answers(d, north_star="order_items__price_usd"))
    model = _model(tmp_path / "ws")
    assert model["north_star"] == "order_items__price_usd"
    assert model["metrics"]["per_id"]["numerator"] == "orders__price_usd"
    joined = "\n".join(str(p) for p in out["problems"])
    assert "北极星按『order_items__price_usd』算" in joined and "the north star uses 'order_items__price_usd'" in joined
    assert "客单价按『orders__price_usd』算" in joined and "average order value uses 'orders__price_usd'" in joined
    assert "比率和北极星按『order_items__price_usd』" not in joined
    assert "Ratios and the north star use 'order_items__price_usd'" not in joined
    assert "客单价按『order_items__price_usd』" not in joined
    assert "average order value uses 'order_items__price_usd'" not in joined


def test_two_column_conflicts_only_north_star_column_claims_north_star(tmp_path):
    """price_usd + cogs_usd both conflict: only the north-star column may say 北极星按…"""
    d = _init(tmp_path, _shop_frames(with_cogs=True))
    ans = _base_answers(d, north_star="price_usd")
    # both amount columns on main; both on detail
    ans["measure_columns"] = ["price_usd", "cogs_usd"]
    ans["measure_roles"] = {"price_usd": "amount", "cogs_usd": "cost"}
    ans["role:order_items.price_usd"] = "amount"
    ans["role:order_items.cogs_usd"] = "cost"
    out = _confirm(tmp_path / "ws", ans)
    model = _model(tmp_path / "ws")
    assert model["north_star"] == "orders__price_usd"
    joined = "\n".join(str(p) for p in out["problems"])
    price_msgs = "\n".join(p for p in out["problems"] if "price_usd" in p and "cogs_usd" not in p)
    cogs_msgs = "\n".join(p for p in out["problems"] if "cogs_usd" in p)
    assert "北极星按『orders__price_usd』算" in price_msgs and "the north star uses 'orders__price_usd'" in price_msgs
    assert "北极星按" not in cogs_msgs and "the north star uses" not in cogs_msgs
    assert "比率和北极星按" not in joined and "Ratios and the north star use" not in joined
