"""base_has_data is only for a wholly empty comparison window; cut failures are cut_errors.

Uses synth-only invented data. Each case asserts both check state and report wording.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

from aib import report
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



# ---------- B: one cut fails, base not empty ----------







# ---------- C: one cut fails, another succeeds ----------



# ---------- E: empty base + cut error → cut_errors skipped ----------



# ---------- F: base not empty, every cut fails ----------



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


# ---------- display-only replacements ----------
# The tests removed above asserted sentences the scripts used to write (empty-base lead, cut-failed wording).
# Scripts no longer write sentences: the AI writes the report blocks and `draw` lays them out. These tests
# check that layout: text and check rows come out as given, in order, in the right language, with nothing added.

import re  # noqa: E402

import reporttext_support as rs  # noqa: E402

CJK = re.compile(r"[\u4e00-\u9fff]")


def _pair(zh_sections, en_sections, checks=None):
    return (rs.blocks("某店", zh_sections, checks), rs.blocks("Shop", en_sections, checks))


def test_A_check_row_for_an_empty_base_is_printed_as_given_and_no_lead_line_is_added(tmp_path):
    row = rs.check("base_has_data", 1, 0, -1, False, windows="base")
    zh, en = _pair([rs.section("结论", "结论正文。"), rs.section("为什么", "原因正文。")],
                   [rs.section("Conclusion", "Lead text."), rs.section("Why", "Reason text.")], [row])
    out = rs.draw(tmp_path, zh=zh, en=en)
    for lang, title, body in (("zh", "结论", "结论正文。"), ("en", "Conclusion", "Lead text.")):
        md = out["md"][lang]
        assert rs.part(md, title).strip().splitlines() == [f"## {title}", "", body]
        assert "- base_has_data: want=1; got=0; gap=-1; closed=False; windows=base" in md.splitlines()
    # the whole file, line by line: nothing may be added anywhere, in any wording
    assert out["md"]["zh"].split("\n") == rs.expected_md(zh, "zh")
    assert out["md"]["en"].split("\n") == rs.expected_md(en, "en")


def test_B_each_language_report_carries_only_its_own_language(tmp_path):
    zh_note = "某一期的分母合计为 0，比率没有定义"
    en_note = "total denominator is zero in one period; the rate is undefined"
    zh, en = _pair([rs.section("为什么", zh_note)], [rs.section("Why", en_note)])
    out = rs.draw(tmp_path, zh=zh, en=en)
    assert zh_note in out["md"]["zh"] and en_note not in out["md"]["zh"]
    assert en_note in out["md"]["en"] and zh_note not in out["md"]["en"]
    assert "total denominator" not in out["md"]["zh"] and not CJK.search(out["md"]["en"])


def test_B_variant_a_column_named_like_a_metric_is_printed_as_given(tmp_path):
    tbl = rs.table(["revenue_lookalike", "state"], [["revenue_lookalike", "not computed"]])
    row = rs.check("cut_errors", 1, 0, -1, False, dimension="revenue_lookalike")
    zh, en = _pair([rs.section("为什么", "见表。", [tbl])], [rs.section("Why", "See table.", [tbl])], [row])
    out = rs.draw(tmp_path, zh=zh, en=en)
    for lang in ("zh", "en"):
        lines = out["md"][lang].splitlines()
        assert "| revenue_lookalike | state |" in lines
        assert "| revenue_lookalike | not computed |" in lines
        assert any(ln.endswith("dimension=revenue_lookalike") for ln in lines)


def test_B_variant_a_chinese_column_name_is_printed_as_given_in_both_languages(tmp_path):
    tbl = rs.table(["客群", "state"], [["客群", "not computed"]])
    zh, en = _pair([rs.section("为什么", "见表。", [tbl])], [rs.section("Why", "See table.", [tbl])])
    out = rs.draw(tmp_path, zh=zh, en=en)
    for lang in ("zh", "en"):
        lines = out["md"][lang].splitlines()
        assert "| 客群 | state |" in lines and "| 客群 | not computed |" in lines


def test_C_a_failed_cut_note_and_another_cut_table_both_stay_in_the_order_given(tmp_path):
    body = "### cohort\n\nThis cut could not be computed.\n\n### channel"
    tbl = rs.table(["segment", "change"], [["a", "+5"], ["b", "−2"]])
    zh, en = _pair([rs.section("为什么", body, [tbl])], [rs.section("Why", body, [tbl])])
    out = rs.draw(tmp_path, zh=zh, en=en)
    for lang in ("zh", "en"):
        lines = out["md"][lang].splitlines()
        i, j, k = lines.index("### cohort"), lines.index("### channel"), lines.index("| segment | change |")
        assert i < j < k
        assert "This cut could not be computed." in lines


def test_E_a_status_field_on_a_check_is_printed_as_given_not_translated(tmp_path):
    row = rs.check("cut_errors", 1, 0, -1, False, status="skipped")
    zh, en = _pair([rs.section("结论", "正文。")], [rs.section("Conclusion", "Text.")], [row])
    out = rs.draw(tmp_path, zh=zh, en=en)
    for lang in ("zh", "en"):
        assert "- cut_errors: want=1; got=0; gap=-1; closed=False; status=skipped" in out["md"][lang].splitlines()
    assert "跳过" not in out["md"]["zh"] and "skipped" not in out["md"]["zh"].replace("status=skipped", "")


def test_F_sections_after_the_conclusion_keep_their_order_and_text(tmp_path):
    zh_secs = [rs.section("结论", "甲。"), rs.section("为什么", "维度 cohort、bucket 都没算出来。"), rs.section("谁该做什么", "先核对基期数据。")]
    en_secs = [rs.section("Conclusion", "A."), rs.section("Why", "Dimensions cohort, bucket were not computed."), rs.section("Who should act", "Check base data first.")]
    out = rs.draw(tmp_path, zh=rs.blocks("某店", zh_secs), en=rs.blocks("Shop", en_secs))
    for lang, secs in (("zh", zh_secs), ("en", en_secs)):
        md = out["md"][lang]
        heads = [ln for ln in md.splitlines() if ln.startswith("## ")]
        assert heads == [f"## {s['小标题']}" for s in secs]
        for s in secs:
            assert md.count(s["正文"]) == 1


def test_both_current_and_base_empty_check_names_both_windows_as_given(tmp_path):
    row = rs.check("base_has_data", 2, 0, -2, False, windows="current,base")
    zh, en = _pair([rs.section("结论", "正文。")], [rs.section("Conclusion", "Text.")], [row])
    out = rs.draw(tmp_path, zh=zh, en=en)
    for lang in ("zh", "en"):
        assert "- base_has_data: want=2; got=0; gap=-2; closed=False; windows=current,base" in out["md"][lang].splitlines()
