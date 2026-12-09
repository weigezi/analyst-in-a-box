"""Report wording: base pop vs yoy, no-cut sentence, share labels, ratio first-order headlines.

Fictional shop tables only (shop_orders, shop_visits). Built inside each test under tmp_path.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import defaults, report
from aib.run import run
from aib.workspace import Workspace

CUR = ["2026-10-19", "2026-10-25"]
# Exact first-order additive headlines rendered on 2580dc427301440888e7bf1db41664e5eb7ca3b3
# for the fictional shop workspace below (same builder, same windows, base=pop).
REVENUE_HEADLINE_EN = (
    "**Revenue** (2026-10-19~2026-10-25 vs 2026-10-12~2026-10-18) was up 960 on the base "
    "(+21.5%, 4,460 → 5,420)."
)
REVENUE_HEADLINE_ZH = (
    "**营收**（2026-10-19~2026-10-25 对比 2026-10-12~2026-10-18）比基期多了 960"
    "（+21.5%，4,460 → 5,420）。"
)
ORDERS_HEADLINE_EN = (
    "**Orders** (2026-10-19~2026-10-25 vs 2026-10-12~2026-10-18) was up 14 on the base "
    "(+16.9%, 83 → 97)."
)
ORDERS_HEADLINE_ZH = (
    "**订单**（2026-10-19~2026-10-25 对比 2026-10-12~2026-10-18）比基期多了 14"
    "（+16.9%，83 → 97）。"
)


def _dump(path: Path, obj) -> None:
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _shop_frames():
    """Made-up shop_orders / shop_visits rows. Names are fictional."""
    orders, visits = [], []
    for d in pd.date_range("2026-06-01", "2026-10-25"):
        day = str(d.date())
        in_cur = day >= "2026-10-19"
        for ch, base_n, cur_n, base_v, cur_v in (
            ("web", 8, 12, 80, 90),
            ("app", 5, 3, 50, 55),
        ):
            n = cur_n if in_cur else base_n
            v = cur_v if in_cur else base_v
            if int(d.day_of_week) >= 5:
                n = max(1, n - 2)
                v = max(5, v - 10)
            for i in range(n):
                orders.append({
                    "order_id": f"o-{day}-{ch}-{i}",
                    "date": day,
                    "region": "east" if i % 2 == 0 else "west",
                    "channel": ch,
                    "orders": 1,
                    "revenue": 50.0 + (10 if ch == "app" else 0) + (5 if in_cur and ch == "web" else 0),
                })
            for i in range(v):
                visits.append({
                    "visit_id": f"v-{day}-{ch}-{i}",
                    "date": day,
                    "region": "east" if i % 2 == 0 else "west",
                    "channel": ch,
                    "visits": 1,
                })
    return pd.DataFrame(orders), pd.DataFrame(visits)


def build_shop(root: Path, *, calendar=None, with_identity=False, with_dims=True) -> Path:
    """Minimal fictional workspace: shop_orders + shop_visits."""
    root = Path(root)
    (root / "data").mkdir(parents=True, exist_ok=True)
    orders, visits = _shop_frames()
    orders.to_csv(root / "data" / "shop_orders.csv", index=False)
    visits.to_csv(root / "data" / "shop_visits.csv", index=False)
    dims = ["region", "channel"] if with_dims else []
    project = {
        "name": "shop",
        "language": "en",
        "sources": {
            "shop_orders": {
                "type": "csv", "path": "data/shop_orders.csv",
                "date_columns": ["date"], "key": "order_id",
            },
            "shop_visits": {
                "type": "csv", "path": "data/shop_visits.csv",
                "date_columns": ["date"], "key": "visit_id",
            },
        },
    }
    if calendar is not None:
        (root / "external").mkdir(exist_ok=True)
        pd.DataFrame(calendar).to_csv(root / "external" / "calendar.csv", index=False)
        project["external"] = {
            "calendar": {"type": "csv", "path": "external/calendar.csv", "role": "calendar"},
        }
    model = {
        "measures": {
            "revenue_m": {
                "source": "shop_orders", "agg": "sum", "column": "revenue",
                "date": "date", "dimensions": dims,
            },
            "orders_m": {
                "source": "shop_orders", "agg": "count_distinct", "column": "order_id",
                "date": "date", "dimensions": dims, "additive_over": dims,
            },
            "visits_m": {
                "source": "shop_visits", "agg": "count_distinct", "column": "visit_id",
                "date": "date", "dimensions": dims, "additive_over": dims,
            },
        },
        "metrics": {
            "revenue": {"label": {"en": "Revenue", "zh": "营收"}, "measure": "revenue_m", "unit": "currency"},
            "orders": {"label": {"en": "Orders", "zh": "订单"}, "measure": "orders_m", "unit": "count"},
            "visits": {"label": {"en": "Visits", "zh": "访问"}, "measure": "visits_m", "unit": "count"},
            "conversion": {
                "label": {"en": "Conversion", "zh": "转化率"},
                "kind": "ratio", "numerator": "orders", "denominator": "visits", "unit": "ratio",
            },
            "aov": {
                "label": {"en": "AOV", "zh": "客单价"},
                "kind": "ratio", "numerator": "revenue", "denominator": "orders", "unit": "currency",
            },
        },
        "identities": [],
        "dimensions": {d: {"label": d, "column": d} for d in dims},
        "priorities": {},
        "comparisons": [],
    }
    if with_identity:
        model["identities"] = [{
            "id": "revenue_by_orders",
            "left": "revenue",
            "factors": ["orders", "aov"],
            "operator": "multiply",
            "source": {"kind": "formula"},
            "status": "confirmed",
        }]
    _dump(root / "project.yaml", project)
    _dump(root / "model.yaml", model)
    _dump(root / "rules.yaml", defaults.rules())
    _dump(root / "world.yaml", {
        "entities": [], "relations": [], "mechanisms": [], "events": [], "actions": [],
    })
    return root


def _headline_line(md: str) -> str:
    body = md.split("## ", 1)[1]
    skip = ("**Data note", "**数据说明", "**Data in doubt", "**数据存疑", "**数据提醒", "**Data warning")
    return next(x for x in body.splitlines() if x.startswith("**") and not x.startswith(skip))


def _has_yoy_words(text: str) -> bool:
    if "同比" in text:
        return True
    return re.search(r"year[\s-]+on[\s-]+year", text, re.I) is not None


def _has_pop_words(text: str, lang: str) -> bool:
    if lang == "zh":
        return "环比" in text
    return re.search(r"period[\s-]+over[\s-]+period", text, re.I) is not None


# ---------- 1. base pop wording ----------

def test_base_pop_does_not_say_year_on_year(tmp_path):
    """When config base is pop, the report must not write 同比 / year on year."""
    cal = [{
        "name": "shop_fest", "start": "2026-10-20", "end": "2026-10-22",
        "label_en": "ShopFest", "label_zh": "店庆",
    }]
    root = build_shop(tmp_path / "ws_pop", calendar=cal)
    out = tmp_path / "out_pop"
    s = run(Workspace(root), {
        "metric": "orders", "current": CUR, "base": "pop", "id": "pop_orders",
    }, out_dir=out)
    assert s["config"]["base"] == "pop"
    assert (s.get("qualify") or {}).get("holiday_misaligned")

    for lang in ("en", "zh"):
        md = (out / f"report.{lang}.md").read_text(encoding="utf-8")
        assert not _has_yoy_words(md), f"{lang} still names year-on-year under base=pop:\n{md}"
        assert _has_pop_words(md, lang), f"{lang} missing period-over-period wording under base=pop"


def test_base_yoy_still_says_year_on_year(tmp_path):
    """Control: base yoy still names 同比 / year on year when holidays misalign."""
    cal = [{
        "name": "shop_fest", "start": "2026-10-20", "end": "2026-10-22",
        "label_en": "ShopFest", "label_zh": "店庆",
    }]
    root = build_shop(tmp_path / "ws_yoy", calendar=cal)
    out = tmp_path / "out_yoy"
    s = run(Workspace(root), {
        "metric": "orders", "current": CUR, "base": "yoy", "id": "yoy_orders",
    }, out_dir=out)
    assert s["config"]["base"] == "yoy"
    zh = (out / "report.zh.md").read_text(encoding="utf-8")
    en = (out / "report.en.md").read_text(encoding="utf-8")
    assert "同比" in zh
    assert re.search(r"year[\s-]+on[\s-]+year", en, re.I)


# ---------- 2. nc_no_cut vs breakdown ----------

def test_breakdown_present_omits_no_cut_sentence(tmp_path):
    """A formula breakdown table must not coexist with the no-cut sentence."""
    root = build_shop(tmp_path / "ws_bd", with_identity=True, with_dims=False)
    out = tmp_path / "out_bd"
    s = run(Workspace(root), {
        "metric": "revenue", "current": CUR, "base": "pop", "id": "rev_bd",
    }, out_dir=out)
    assert s.get("horizontal"), "expected a formula breakdown table"
    assert not s.get("cuts"), "expected no dimension cut"

    for lang, no_cut in (("zh", "这次没有切任何维度"), ("en", "No cut was made")):
        md = (out / f"report.{lang}.md").read_text(encoding="utf-8")
        assert "|" in md, f"{lang} report should render a breakdown table"
        assert no_cut not in md, f"{lang} still says no cut while a breakdown table exists"


def test_no_breakdown_still_says_no_cut(tmp_path):
    """Control: with no cut and no formula breakdown, the no-cut sentence stays."""
    root = build_shop(tmp_path / "ws_plain", with_identity=False, with_dims=False)
    out = tmp_path / "out_plain"
    s = run(Workspace(root), {
        "metric": "orders", "current": CUR, "base": "pop", "id": "ord_plain",
    }, out_dir=out)
    assert not s.get("cuts")
    assert not s.get("horizontal")

    zh = (out / "report.zh.md").read_text(encoding="utf-8")
    en = (out / "report.en.md").read_text(encoding="utf-8")
    assert "这次没有切任何维度" in zh
    assert "No cut was made" in en


# ---------- 3. share labels ----------

def test_share_labels_one_label_per_idea(tmp_path):
    """Abs-share-of-movement and signed-share-of-net each get one clear label.

    On 2580dc4 the second-order table header still says 「占变化」 / "Share of change"
    while the lead sentence says 「占全部变动幅度」 / "of all movement" — two labels for
    ideas that need a one-to-one mapping. After the fix:
      - abs share of all movement → 「占全部变动幅度」 / "of all movement"
      - signed share of net change → 「占净变化」 / "Share of net change"
    The ambiguous table header 「占变化」 / "Share of change" must not appear.
    """
    root = build_shop(tmp_path / "ws_share")
    out = tmp_path / "out_share"
    s = run(Workspace(root), {
        "metric": "revenue", "current": CUR, "base": "pop", "previous": True,
        "dimensions": ["channel"], "id": "rev_share",
    }, out_dir=out)
    assert s["order"] == "second_time"

    zh = (out / "report.zh.md").read_text(encoding="utf-8")
    en = (out / "report.en.md").read_text(encoding="utf-8")

    # Idea A: absolute share of all movement (main_abs)
    assert "占全部变动幅度" in zh
    assert "of all movement" in en.lower()

    # Idea B: signed share of net change (table column) — unified with share_abs wording
    assert re.search(r"\|\s*占净变化\s*\|", zh)
    assert re.search(r"\|\s*Share of net change\s*\|", en)

    # Ambiguous old labels must not head the share column
    assert not re.search(r"\|\s*占变化\s*\|", zh), "ambiguous 「占变化」 still used as a column label"
    assert not re.search(r"\|\s*Share of change\s*\|", en), "ambiguous 'Share of change' still used as a column label"


# ---------- 4. first-order ratio headline uses pp ----------

def test_ratio_first_order_headline_uses_pp_not_percent(tmp_path):
    """unit=ratio first-order headline: rate difference is pp, not %."""
    root = build_shop(tmp_path / "ws_ratio")
    ws = Workspace(root)
    s = run(ws, {
        "metric": "conversion", "current": CUR, "base": "pop", "id": "conv_pp",
    }, write=False)
    s = copy.deepcopy(s)
    s["qualify"]["total_base"] = 0.10
    s["qualify"]["total_cur"] = 0.1073

    for lang in ("en", "zh"):
        md = report.render(ws, s, lang)
        line = _headline_line(md)
        assert "10.00%" in line and "10.73%" in line
        assert "pp" in line, f"{lang} headline missing pp: {line}"
        # the difference itself must not be written with a percent sign
        assert "+0.73%" not in line and "＋0.73%" not in line, f"{lang} still uses % for the rate gap: {line}"
        assert "+0.73pp" in line or "+0.73 pp" in line or "＋0.73pp" in line


# ---------- 5. regression guard: additive first-order headlines unchanged ----------

@pytest.mark.parametrize("metric,lang,expected", [
    ("revenue", "en", REVENUE_HEADLINE_EN),
    ("revenue", "zh", REVENUE_HEADLINE_ZH),
    ("orders", "en", ORDERS_HEADLINE_EN),
    ("orders", "zh", ORDERS_HEADLINE_ZH),
])
def test_additive_first_order_headline_unchanged(tmp_path, metric, lang, expected):
    """Additive first-order headlines stay byte-identical to 2580dc4 for this fictional shop."""
    root = build_shop(tmp_path / f"ws_{metric}_{lang}")
    s = run(Workspace(root), {
        "metric": metric, "current": CUR, "base": "pop", "id": f"{metric}_{lang}",
    }, write=False)
    line = _headline_line(report.render(Workspace(root), s, lang))
    assert line == expected
