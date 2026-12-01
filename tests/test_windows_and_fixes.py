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

def test_month_to_date_aligns_by_calendar():
    b, note = windows.base((D("2026-10-01"), D("2026-10-25")), "pop")
    assert b == (D("2026-09-01"), D("2026-09-25")) and note == "month_to_date"
    b, note = windows.base((D("2026-02-01"), D("2026-02-28")), "pop")
    assert b == (D("2026-01-01"), D("2026-01-31")) and note == "calendar_month"
    b, _ = windows.base((D("2026-06-01"), D("2026-06-30")), "yoy")
    assert b == (D("2025-06-01"), D("2025-06-30"))


def test_single_day_pop_aligns_weekday():
    b, note = windows.base((D("2026-10-22"), D("2026-10-22")), "pop")
    assert b == (D("2026-10-15"), D("2026-10-15")) and note == "same_weekday_last_week"


def test_week_yoy_stays_weekday_aligned():
    b, note = windows.base((D("2026-10-19"), D("2026-10-25")), "yoy")
    assert b == (D("2025-10-20"), D("2025-10-26")) and note == "same_weekdays_364_days"


def test_history_matches_the_base_kind():
    cur, base = (D("2026-10-01"), D("2026-10-25")), (D("2026-09-01"), D("2026-09-25"))
    h = windows.history(cur, base, "pop", 3)
    assert h[0] == ((D("2026-09-01"), D("2026-09-25")), (D("2026-08-01"), D("2026-08-25")))
    cur, base = (D("2026-10-19"), D("2026-10-25")), (D("2026-09-21"), D("2026-09-27"))
    h = windows.history(cur, base, None, 2)
    assert h[0] == ((D("2026-10-12"), D("2026-10-18")), (D("2026-09-14"), D("2026-09-20")))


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


def test_flat_history_report_says_flat(tmp_path):
    from aib import report
    ws = Workspace(DEMO)
    s = run(ws, {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": "yoy"}, write=False)
    s["qualify"].update(robust_z=None, z_missing_reason="flat_history", history_n=10)
    for lang, word in (("zh", "一模一样"), ("en", "flat")):
        assert word in report.render(ws, s, lang)


def test_second_order_without_a_base_flags_data_suspect(tmp_path):
    """Missing base data flags data_suspect but doesn't block; report uses empty-base wording."""
    from aib import report

    df = synth.orders(seed=2, start="2026-09-01")
    ws = Workspace(synth.workspace(tmp_path, df))
    s = run(ws, {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": "yoy", "previous": True}, write=False)
    assert not s["blocked"]  # data tier doesn't block
    assert s.get("data_suspect", False)  # but it does flag data_suspect
    assert any(c["check"] == "base_has_data" and not c["pass"] for c in s["checks"])
    zh = report.render(ws, s, "zh")
    en = report.render(ws, s, "en")
    assert "基期没有数据，无法比较" in zh
    assert "交付前自检没通过" not in zh
    assert "Base period has no data; cannot compare" in en
    assert "pre-delivery check failed" not in en
    # No headline change line under the conclusion.
    after_zh = zh.split("## 结论", 1)[1].split("## ", 1)[0]
    assert "→" not in after_zh and "多了" not in after_zh and "少了" not in after_zh
    after_en = en.split("## Conclusion", 1)[1].split("## ", 1)[0]
    assert "→" not in after_en
    # Appendix: 9 delivery gates listed separately from evidence-tier checks; names are localized.
    assert "证据类检查（不挡报告）" in zh
    assert "Evidence checks (do not stop the report)" in en
    gate_line = next(line for line in zh.splitlines() if line.startswith("- 交付前自检"))
    evid_line = next(line for line in zh.splitlines() if line.startswith("- 证据类检查"))
    assert "基期没有数据" in gate_line and "标存疑（不挡报告）" in gate_line
    assert "未通过" not in gate_line.split("基期没有数据", 1)[1].split("；", 1)[0]
    for phrase in ("每个变化集中的地方", "引用的原因能解释这次的变化", "外部事件没有被当成事实写",
                   "每一步拆还是停"):
        assert phrase not in gate_line
        assert phrase in evid_line
    # Full empty-base sentence once; later sections only point back.
    assert zh.count("基期没有数据，无法比较") == 1
    assert zh.count("见结论：基期没有数据") >= 1
    # Non-blocked: "checks ran" uses flagged wording, not hard-fail wording.
    assert "标存疑的：" in zh and "没通过的：" not in zh
    assert "flagged (does not block):" in en and "failed:" not in en.split("pre-delivery checks ran", 1)[-1].split("\n", 1)[0]
    # No English leftovers in the zh empty-base report.
    assert "base total is zero" not in zh
    assert "dimension_values_stable" not in zh and "calendar_complete" not in zh and "row_ratio" not in zh
    assert "verdict=" not in zh and "within_usual_range" not in zh


def test_normal_report_appendix_uses_neutral_check_labels(demo):
    """Passing checks use neutral labels, not failure wording, in the appendix."""
    from aib import report

    s = run(demo, {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": "yoy"}, write=False)
    assert not s["blocked"]
    zh = report.render(demo, s, "zh")
    en = report.render(demo, s, "en")
    gate_zh = next(line for line in zh.splitlines() if line.startswith("- 交付前自检"))
    gate_en = next(line for line in en.splitlines() if line.startswith("- Pre-delivery checks"))
    assert "基期没有数据" not in gate_zh and "两期天数不同" not in gate_zh
    assert "基期有数据" in gate_zh and "两期天数一致" in gate_zh
    assert "has no data" not in gate_en and "different lengths" not in gate_en
    assert "The base period has data" in gate_en and "equal footing" in gate_en


def test_empty_base_outranks_unequal_windows_on_first_line(tmp_path):
    """When the base is empty and the windows also differ in length, empty-base is the first line."""
    from aib import report

    # Second-order question with a 2025 base that has no rows; 25 vs 30 days also triggers auto per_day.
    df = synth.orders(seed=35, start="2026-09-20")
    ws = Workspace(synth.workspace(tmp_path, df))
    s = run(ws, {"metric": "revenue",
                 "current": ["2026-10-01", "2026-10-25"],
                 "base": ["2025-09-01", "2025-09-30"],
                 "previous": True}, write=False)
    assert not s["blocked"]
    assert any(c["check"] == "base_has_data" and not c["pass"] for c in s["checks"])
    assert s.get("per_day") is True
    assert (s.get("window_days") or [0, 0])[:2] == [25, 30]
    for lang, heading, empty, per_day in (
        ("zh", "## 结论", "基期没有数据，无法比较", "按日均比较"),
        ("en", "## Conclusion", "Base period has no data; cannot compare", "daily averages"),
    ):
        text = report.render(ws, s, lang)
        first = next(line for line in text.split(heading, 1)[1].splitlines() if line.strip())
        assert empty in first
        assert per_day not in first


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
        assert split["closed"] and split["larger_effect"] in ("structure", "rate", "tie")


def test_tree_stops_where_a_factor_cannot_be_filtered(demo):
    s = run(demo, {"metric": "gross_profit", "current": ["2026-10-19", "2026-10-25"], "base": "yoy",
                   "filters": {"region": "east"}}, write=False)
    leaves = {f["factor"] for f in s["tree"]["leaves"]}
    assert leaves == {"orders", "aov", "margin_rate"}
