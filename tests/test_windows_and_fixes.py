"""v0.2 items 5, 6 and 7: windows that line up, the bugs found in the 0.1 audit, and a metric tree expanded to its leaves."""

import datetime as dt
import shutil
import sys
from pathlib import Path

import pandas as pd
import pytest

from aib import qualify, windows
from aib.run import run
from aib.workspace import Workspace

ROOT = Path(__file__).absolute().parent.parent
DEMO = ROOT / "demo" / "store" / "workspace"
sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402

D = dt.date.fromisoformat


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    dst = tmp_path_factory.mktemp("demo") / "ws"
    shutil.copytree(DEMO, dst, ignore=shutil.ignore_patterns("runs", "regressions", "corrections.jsonl", "docs"))
    return Workspace(dst)


# ---------- 5. windows ----------

def test_explicit_month_base_gives_a_comparable_z(demo):
    s = run(demo, {"metric": "revenue", "current": ["2026-10-01", "2026-10-25"], "base": ["2026-09-01", "2026-09-25"]}, write=False)
    q = s["qualify"]
    # the history is month-to-date against the month before, like the question (0.1 used weekly year-on-year)
    assert q["history_basis"]["kind"] == "month_to_date"
    newest = q["history"][0]
    assert newest["window"][0].endswith("-01") and newest["window"][1].endswith("-25") and newest["base"][1].endswith("-25")
    # September against August holds Mid-Autumn on one side only: it is left out of the history, and named
    assert {"window": ["2026-09-01", "2026-09-25"], "base": ["2026-08-01", "2026-08-25"], "holidays": ["mid_autumn"]} \
        in q["history_basis"]["left_out_for_holidays"]
    assert q["robust_z"] is not None


def test_unequal_months_are_compared_per_day(demo):
    s = run(demo, {"metric": "revenue", "current": ["2026-10-01", "2026-10-25"], "base": ["2026-09-01", "2026-09-30"],
                   "per_day": True}, write=False)
    assert not s["blocked"], [c for c in s["checks"] if not c["pass"]]
    assert s["window_days"] == [25, 30] and s["per_day"]
    full = demo.total("revenue", (D("2026-09-01"), D("2026-09-30")))
    assert s["qualify"]["total_base"] == pytest.approx(full / 30)


def test_unequal_windows_automatically_use_per_day(demo):
    """Unequal windows now automatically set per_day=true instead of blocking."""
    s = run(demo, {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": ["2025-10-20", "2025-10-27"]}, write=False)
    c = next(c for c in s["checks"] if c["check"] == "windows_same_length")
    assert c["pass"]  # passes because per_day is automatically set
    assert s.get("per_day")
    assert any("automatic" in str(n) for n in s.get("notes", []))


def test_single_day_run_notes_the_weekday_alignment(demo):
    s = run(demo, {"metric": "revenue", "current": ["2026-10-22", "2026-10-22"], "base": "pop"}, write=False)
    assert s["base"] == (D("2026-10-15"), D("2026-10-15"))
    assert any(n.get("window") == "same_weekday_last_week" for n in s["notes"])


def test_holiday_in_one_period_offers_and_applies_an_exclusion(demo):
    cfg = {"metric": "revenue", "current": ["2026-09-21", "2026-09-27"], "base": "yoy"}
    s = run(demo, cfg, write=False)
    assert s["qualify"]["holiday_misaligned"]
    plans = s["qualify"]["holiday_plans"]
    assert {p["kind"] for p in plans} >= {"exclude", "shift_base"}
    ex = run(demo, {**cfg, "holiday": "exclude"}, write=False)
    assert ex["excluded_days"] and "2026-09-21" in ex["excluded_days"]
    g0 = s["qualify"]["total_cur"] / s["qualify"]["total_base"] - 1
    g1 = ex["qualify"]["total_cur"] / ex["qualify"]["total_base"] - 1
    assert abs(g1 - 0.08) < abs(g0 - 0.08)


# ---------- 6. bugs from the audit ----------

def test_flat_history_is_not_called_too_short():
    q = qualify.unusualness([0.1, 0.1, 0.1, 0.1, 0.2], 0.5)
    assert q["history_mad"] == 0 and q["robust_z"] is not None and q["z_method"] == "mean_absolute_deviation"
    q = qualify.unusualness([0.1] * 6, 0.5)
    assert q["robust_z"] is None and q["z_missing_reason"] == "flat_history"
    q = qualify.unusualness([0.1], 0.5)
    assert q["z_missing_reason"] == "short_history"




def test_new_category_with_no_base_flags_data_suspect(tmp_path, demo):
    """New category with no base now flags data_suspect but doesn't block (data tier)."""
    root = tmp_path / "ws"
    shutil.copytree(demo.root, root, ignore=shutil.ignore_patterns("runs", "regressions", "corrections.jsonl", "docs"))
    o = pd.read_csv(root / "data" / "orders.csv.gz")
    new = o[o["order_date"] >= "2026-10-19"].sample(150, random_state=1).copy()
    new["order_id"] = new["order_id"].astype(str) + "N"
    new["category"] = "candle"
    pd.concat([o, new]).to_csv(root / "data" / "orders.csv.gz", index=False)
    s = run(Workspace(root), {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": "yoy",
                              "compare": "app_vs_web", "filters": {"category": "candle"}}, write=False)
    assert not s["blocked"]  # data tier doesn't block
    assert s.get("data_suspect", False) and any(c["check"] == "base_has_data" and not c["pass"] for c in s["checks"])


# ---------- 7. metric tree ----------

def test_tree_expands_to_leaves_and_closes(demo):
    s = run(demo, {"metric": "gross_profit", "current": ["2026-10-19", "2026-10-25"], "base": "yoy"}, write=False)
    t = s["tree"]
    leaves = {f["factor"] for f in t["leaves"]}
    assert leaves == {"visits", "cr", "aov", "margin_rate"}
    assert t["closed"]
    assert {i["identity"] for i in s["horizontal"]} == {"profit_by_margin", "revenue_by_orders", "orders_by_traffic"}
    assert set(t["ratio_splits"]) >= {"aov", "margin_rate"}
    for split in t["ratio_splits"].values():
        assert split["closed"] and "larger_effect" not in split


def test_tree_stops_where_a_factor_cannot_be_filtered(demo):
    s = run(demo, {"metric": "gross_profit", "current": ["2026-10-19", "2026-10-25"], "base": "yoy",
                   "filters": {"region": "east"}}, write=False)
    leaves = {f["factor"] for f in s["tree"]["leaves"]}
    assert leaves == {"orders", "aov", "margin_rate"}


# ---------- display-only replacement ----------

def test_a_failed_check_adds_no_banner_or_gate_text_and_changes_no_section(tmp_path):
    # Whether a base is empty and what that means is the AI's wording and calc/check's numbers.
    # Layout must show the failed row as given, put checks last, and add no lead line, banner or gate text.
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    import reporttext_support as rs

    row = rs.check("base_has_data", 1, 0, -1, False)
    zh = rs.blocks("某店", [rs.section("结论", "AI 写的结论。"), rs.section("为什么", "AI 写的原因。")], [row])
    en = rs.blocks("Shop", [rs.section("Conclusion", "Lead by the AI."), rs.section("Why", "Reason by the AI.")], [row])
    out = rs.draw(tmp_path, zh=zh, en=en)
    banned = ["⚠", "阻断", "不能用", "存疑", "交付前自检", "没通过", "blocked", "Blocked", "pre-delivery", "failed", "cannot compare"]
    for lang, lead, why, checks_head in (("zh", "AI 写的结论。", "AI 写的原因。", "核对"), ("en", "Lead by the AI.", "Reason by the AI.", "Checks")):
        md = out["md"][lang]
        heads = [ln for ln in md.splitlines() if ln.startswith("## ")]
        assert heads[-1] == f"## {checks_head}" and len(heads) == 3
        assert "- base_has_data: want=1; got=0; gap=-1; closed=False" in md.splitlines()
        assert lead in md and why in md
        for word in banned:
            assert word not in md and word not in out["html"][lang], word
