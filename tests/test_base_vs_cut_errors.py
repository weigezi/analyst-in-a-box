"""base_has_data is only for a wholly empty comparison window; cut failures are cut_errors.

Uses synth-only invented data. Each case asserts both check state and report wording.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

from aib import report, reportpage
from aib.run import run
from aib.workspace import Workspace

sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402

WEEK = ["2026-10-19", "2026-10-25"]


def _first_conclusion_line(text: str) -> str:
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("## ") and ("结论" in line or "Conclusion" in line):
            for nxt in lines[i + 1:]:
                if nxt.strip():
                    return nxt.strip()
            return ""
    return ""


def _section(text: str, zh_title: str, en_title: str) -> str:
    marker = f"## {zh_title}" if f"## {zh_title}" in text else f"## {en_title}"
    return text.split(marker, 1)[1].split("## ", 1)[0]


def _check(s, name: str) -> dict:
    return next(c for c in s["checks"] if c["check"] == name)


def _df_with_cohort(seed=41, cohort_col="cohort"):
    """Orders with a cut column that is blank in the base year-on-year window (filled only in current)."""
    df = synth.orders(seed=seed)
    filled = df["channel"].map({"a": "c1", "b": "c2", "c": "c3"})
    df[cohort_col] = None
    df.loc[df["order_date"] >= WEEK[0], cohort_col] = filled[df["order_date"] >= WEEK[0]]
    return df


def _ws_aov(tmp_path, df, dims, labels=None):
    root = synth.workspace(tmp_path, df, dims=dims)
    if labels:
        model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
        for dim, lab in labels.items():
            model["dimensions"][dim]["label"] = lab
        (root / "model.yaml").write_text(yaml.safe_dump(model, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return Workspace(root)


# ---------- A: whole base empty ----------

def test_A_empty_base_flags_base_has_data(tmp_path):
    # previous=true needs the prior window's base too; late-start data leaves those windows empty.
    df = synth.orders(seed=2, start="2026-09-01")
    ws = Workspace(synth.workspace(tmp_path, df))
    s = run(ws, {"metric": "revenue", "current": WEEK, "base": "yoy", "previous": True}, write=False)
    bh, ce = _check(s, "base_has_data"), _check(s, "cut_errors")
    assert bh["pass"] is False
    assert "行数为 0" in bh["detail"] and "row count is 0" in bh["detail"]
    assert ce.get("status") == "skipped"
    assert "整个基期为空，不单独报某一刀" in ce["detail"]
    assert not s["blocked"]
    zh, en = report.render(ws, s, "zh"), report.render(ws, s, "en")
    assert "基期没有数据" in _first_conclusion_line(zh)
    assert "Base period has no data" in _first_conclusion_line(en)
    assert "见结论：基期没有数据" in _section(zh, "为什么", "Why")
    assert "See the conclusion: the base period has no data" in _section(en, "为什么", "Why")


# ---------- B: one cut fails, base not empty ----------

def test_B_cut_error_not_empty_base(tmp_path):
    df = _df_with_cohort(seed=41, cohort_col="cohort")
    ws = _ws_aov(tmp_path, df, dims=["channel", "cohort"])
    s = run(ws, {"metric": "aov", "current": WEEK, "base": "yoy", "mode": "fixed", "dimensions": ["cohort"]},
            write=False)
    bh, ce = _check(s, "base_has_data"), _check(s, "cut_errors")
    assert bh["pass"] is True
    assert ce["pass"] is False
    assert ce.get("status") != "skipped"
    assert "cohort" in ce["detail"] and "算不出来" in ce["detail"]
    zh, en = report.render(ws, s, "zh"), report.render(ws, s, "en")
    assert "基期没有数据" not in _first_conclusion_line(zh)
    assert "Base period has no data" not in _first_conclusion_line(en)
    why_zh, why_en = _section(zh, "为什么", "Why"), _section(en, "为什么", "Why")
    assert "见结论" not in why_zh
    assert "See the conclusion" not in why_en
    assert "这一刀在基期算不出来" in zh
    assert "could not be computed in the base period" in en
    assert "某一期的分母合计为 0，比率没有定义" in zh
    assert "total denominator is zero in one period" in en
    # Why-list and data note must not leave the English ValueError in the zh report.
    assert "total denominator is zero" not in zh
    assert "某一期的分母合计为 0，比率没有定义" in _section(zh, "为什么", "Why")
    # Skipped wording is for empty-base only; this failure must not read as pass/skip.
    assert "跳过" not in report._check_status(report.T["zh"], ce, False)


def test_B_variant_misleading_column_name(tmp_path):
    df = _df_with_cohort(seed=43, cohort_col="revenue_lookalike")
    ws = _ws_aov(tmp_path, df, dims=["channel", "revenue_lookalike"])
    s = run(ws, {"metric": "aov", "current": WEEK, "base": "yoy", "mode": "fixed",
                 "dimensions": ["revenue_lookalike"]}, write=False)
    assert _check(s, "base_has_data")["pass"] is True
    assert _check(s, "cut_errors")["pass"] is False
    assert "revenue_lookalike" in _check(s, "cut_errors")["detail"]
    zh = report.render(ws, s, "zh")
    assert "基期没有数据" not in _first_conclusion_line(zh)
    assert "见结论" not in _section(zh, "为什么", "Why")
    assert "这一刀在基期算不出来" in zh


def test_B_variant_chinese_column_name(tmp_path):
    df = _df_with_cohort(seed=44, cohort_col="客群")
    ws = _ws_aov(tmp_path, df, dims=["channel", "客群"], labels={"客群": {"zh": "客群", "en": "Cohort"}})
    s = run(ws, {"metric": "aov", "current": WEEK, "base": "yoy", "mode": "fixed", "dimensions": ["客群"]},
            write=False)
    assert _check(s, "base_has_data")["pass"] is True
    assert _check(s, "cut_errors")["pass"] is False
    assert "客群" in _check(s, "cut_errors")["detail"]
    zh, en = report.render(ws, s, "zh"), report.render(ws, s, "en")
    assert "基期没有数据" not in _first_conclusion_line(zh)
    assert "Base period has no data" not in _first_conclusion_line(en)
    assert "这一刀在基期算不出来" in zh
    assert "could not be computed in the base period" in en


# ---------- C: one cut fails, another succeeds ----------

def test_C_other_cut_still_in_report(tmp_path):
    df = _df_with_cohort(seed=42, cohort_col="cohort")
    ws = _ws_aov(tmp_path, df, dims=["channel", "cohort"])
    s = run(ws, {"metric": "aov", "current": WEEK, "base": "yoy", "mode": "each",
                 "dimensions": ["cohort", "channel"]}, write=False)
    assert _check(s, "base_has_data")["pass"] is True
    assert _check(s, "cut_errors")["pass"] is False
    assert any(e["dimension"] == "cohort" for e in s["errors"])
    assert any(c["dimension"] == "channel" for c in s["cuts"])
    zh = report.render(ws, s, "zh")
    assert any(line.startswith("###") and "channel" in line for line in zh.splitlines())
    assert "基期没有数据" not in _first_conclusion_line(zh)
    assert "这一刀在基期算不出来" in zh


# ---------- D: report page banners ----------

def test_D_reportpage_banners_for_cut_error(tmp_path):
    df = _df_with_cohort(seed=45, cohort_col="cohort")
    ws = _ws_aov(tmp_path, df, dims=["channel", "cohort"])
    s = run(ws, {"metric": "aov", "current": WEEK, "base": "yoy", "mode": "fixed", "dimensions": ["cohort"]},
            write=False)
    st = reportpage._states(ws, s)
    assert st["base_empty"] is False
    banners = reportpage._banners(ws, s, "zh", reportpage.Nums("zh", s), st)
    texts = " ".join(html for _k, html in banners)
    assert "基期没有数据" not in texts
    assert "数据说明" in texts
    assert "算不出来" in texts
    banners_en = reportpage._banners(ws, s, "en", reportpage.Nums("en", s), st)
    texts_en = " ".join(html for _k, html in banners_en)
    assert "Base period has no data" not in texts_en
    assert "Data note" in texts_en


# ---------- E: empty base + cut error → cut_errors skipped ----------

def test_E_empty_base_skips_cut_errors(tmp_path):
    df = synth.orders(seed=46, start="2026-09-20")
    df["cohort"] = None
    df.loc[df["order_date"] >= WEEK[0], "cohort"] = "x"
    ws = _ws_aov(tmp_path, df, dims=["channel", "cohort"])
    s = run(ws, {"metric": "aov", "current": WEEK, "base": "yoy", "mode": "fixed", "dimensions": ["cohort"],
                 "previous": True}, write=False)
    bh, ce = _check(s, "base_has_data"), _check(s, "cut_errors")
    assert bh["pass"] is False
    assert s["errors"], "a cut ValueError must still be recorded even when cut_errors is skipped"
    assert ce.get("status") == "skipped"
    assert "整个基期为空，不单独报某一刀" in ce["detail"]
    assert report._check_status(report.T["zh"], ce, False) == "跳过"
    assert report._check_status(report.T["en"], ce, False) == "skipped"
    zh = report.render(ws, s, "zh")
    assert "基期没有数据" in _first_conclusion_line(zh)
    assert "见结论：基期没有数据" in _section(zh, "为什么", "Why")
    assert "跳过" in zh  # appendix self-check line for cut_errors
    rows = reportpage._check_rows(report.T["zh"], s, names={"cut_errors"})
    assert "✓" not in rows
    assert "跳过" in rows


# ---------- F: base not empty, every cut fails ----------

def test_F_all_cuts_fail_wording(tmp_path):
    df = _df_with_cohort(seed=47, cohort_col="cohort")
    df["bucket"] = None
    df.loc[df["order_date"] >= WEEK[0], "bucket"] = "b1"
    ws = _ws_aov(tmp_path, df, dims=["cohort", "bucket"])
    s = run(ws, {"metric": "aov", "current": WEEK, "base": "yoy", "mode": "each",
                 "dimensions": ["cohort", "bucket"]}, write=False)
    assert _check(s, "base_has_data")["pass"] is True
    assert _check(s, "cut_errors")["pass"] is False
    assert not s["cuts"]
    assert {e["dimension"] for e in s["errors"]} >= {"cohort", "bucket"}
    zh, en = report.render(ws, s, "zh"), report.render(ws, s, "en")
    assert "基期没有数据" not in _first_conclusion_line(zh)
    # Overall change still in the conclusion (headline after any data-suspect line).
    concl_zh = _section(zh, "结论", "Conclusion")
    assert "→" in concl_zh or "从" in concl_zh
    why_zh = _section(zh, "为什么", "Why")
    why_en = _section(en, "为什么", "Why")
    assert "所有切分维度在基期都算不出来，暂时拆不到原因" in why_zh
    assert "No dimension could be cut in the base period" in why_en
    assert "cohort" in why_zh and "bucket" in why_zh
    who_zh = _section(zh, "谁该做什么", "Who should act")
    who_en = _section(en, "谁该做什么", "Who should act")
    assert "先核对这些维度的基期数据，再重新拆" in who_zh
    assert "Check these dimensions' base period data, then run again" in who_en


# ---------- previous:true windows ----------

def test_previous_base_only_empty_fails_base_has_data(tmp_path):
    """Data starts mid last-year week: current, base, and previous have rows; previous_base does not."""
    # current 2026-10-19~25; base yoy 2025-10-20~26; previous 2026-10-12~18; previous_base 2025-10-13~19
    df = synth.orders(seed=50, start="2025-10-20")
    ws = Workspace(synth.workspace(tmp_path, df))
    s = run(ws, {"metric": "revenue", "current": WEEK, "base": "yoy", "previous": True}, write=False)
    bh = _check(s, "base_has_data")
    assert bh["pass"] is False
    assert "上期的基期" in bh["detail"] and "previous base" in bh["detail"]
    assert "2025-10-13" in bh["detail"] and "2025-10-19" in bh["detail"]
    # Only previous_base is empty: detail must not also claim base or previous are empty.
    assert "基期（2025-10-20" not in bh["detail"]
    assert "上期（2026-10-12" not in bh["detail"]
    assert "previous period (2026-10-12" not in bh["detail"]


def test_previous_period_itself_empty_fails_base_has_data(tmp_path):
    """Gap only in the previous period week; current, base, and previous_base still have rows."""
    df = synth.orders(seed=51, start="2025-01-01")
    # Drop only the previous period (pop of current): 2026-10-12..2026-10-18
    gap = (df["order_date"] >= "2026-10-12") & (df["order_date"] <= "2026-10-18")
    df = df.loc[~gap].copy()
    ws = Workspace(synth.workspace(tmp_path, df))
    s = run(ws, {"metric": "revenue", "current": WEEK, "base": "yoy", "previous": True}, write=False)
    bh = _check(s, "base_has_data")
    assert bh["pass"] is False
    assert ("上期（" in bh["detail"] or "previous period" in bh["detail"])
    assert "2026-10-12" in bh["detail"] and "2026-10-18" in bh["detail"]


# ---------- denominator zero with rows present ----------

def test_both_current_and_base_empty_named(tmp_path):
    """When current and base both have 0 rows, the lead names both windows."""
    df = synth.orders(seed=53, start="2026-01-01", end="2026-06-30")
    root = synth.workspace(tmp_path, df)
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model["identities"] = []  # avoid hard-block from a closed identity on empty windows
    (root / "model.yaml").write_text(yaml.safe_dump(model, allow_unicode=True, sort_keys=False), encoding="utf-8")
    ws = Workspace(root)
    # Ask about a week with no rows at all (and its yoy base is also empty).
    s = run(ws, {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": "yoy"}, write=False)
    bh = _check(s, "base_has_data")
    assert bh["pass"] is False
    assert "本期" in bh["detail"] and "基期" in bh["detail"]
    assert "current" in bh["detail"] and "base" in bh["detail"]
    wins = {w["window"] for w in s.get("empty_windows") or []}
    assert wins >= {"current", "base"}
    zh, en = report.render(ws, s, "zh"), report.render(ws, s, "en")
    assert "基期和本期都没有数据" in _first_conclusion_line(zh)
    assert "Base and current periods both have no data" in _first_conclusion_line(en)
    assert "见结论：基期和本期都没有数据" in _section(zh, "为什么", "Why")


def test_denominator_zero_with_rows_present(tmp_path):
    """Ratio whose denominator measure sums to 0 while the source still has rows."""
    df = synth.orders(seed=52)
    df["bonus"] = 0.0
    # Current week has a positive bonus so current is defined; base bonus stays 0 with rows present.
    df.loc[df["order_date"] >= WEEK[0], "bonus"] = 5.0
    root = synth.workspace(tmp_path, df, dims=["channel"])
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model["measures"]["bonus_m"] = {
        "source": "orders", "agg": "sum", "column": "bonus", "date": "order_date", "dimensions": ["channel"],
    }
    model["metrics"]["bonus"] = {"label": "Bonus", "measure": "bonus_m", "unit": "currency"}
    model["metrics"]["rev_over_bonus"] = {
        "label": "Rev/Bonus", "kind": "ratio", "numerator": "revenue", "denominator": "bonus",
        "unit": "ratio",
    }
    (root / "model.yaml").write_text(yaml.safe_dump(model, allow_unicode=True, sort_keys=False), encoding="utf-8")
    ws = Workspace(root)
    assert ws.group_size("revenue_m", ("2025-10-20", "2025-10-26"))[0] > 0
    assert float(ws.total("bonus", ("2025-10-20", "2025-10-26"))) == 0.0
    s = run(ws, {"metric": "rev_over_bonus", "current": WEEK, "base": "yoy", "mode": "fixed",
                 "dimensions": ["channel"]}, write=False)
    bh = _check(s, "base_has_data")
    assert bh["pass"] is False
    assert "分母合计为 0" in bh["detail"] and "denominator sums to 0" in bh["detail"]
    assert "row count is 0" not in bh["detail"] and "行数为 0" not in bh["detail"]
