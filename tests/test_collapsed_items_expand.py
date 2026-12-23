"""A merged "other" row can be opened, and a bad count is an error that names the parameter and the value, in both languages.

Pure fictional data. Three places, one rule each: no default, not passed keeps everything, a bad value (0, negative,
True, a decimal, a string) raises with the parameter name and the value received, in Chinese and in English, and
whatever is folded into an "other" row is listed one by one with its own value and share.

  1. explanation_cells.distribution_and_residual(keep)
  2. report.render_bar_svg(top_k)
  3. reportpage.draw, block key 前K项 (its top-K entry)
"""

from __future__ import annotations

import inspect
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from aib import explanation_cells, reportpage
from aib import report
from aib.ops import additive

CJK = re.compile(r"[\u4e00-\u9fff]")
BAD = [0, -1, -4, True, False, 2.5, 3.0, "3"]
BAD_IDS = [repr(b) for b in BAD]

_SEVEN = {f"g{i}": (100.0, 100.0 + d) for i, d in enumerate([40, -35, 30, -25, 20, -15, 10])}


def _both_languages_name_and_value(msg: str, name: str, bad):
    assert name in msg and repr(bad) in msg, msg
    assert CJK.search(msg), "no Chinese in: " + msg
    assert re.search(r"[A-Za-z]{4,} [A-Za-z]{2,}", msg), "no English in: " + msg


# ---------- 1. distribution_and_residual ----------

def test_distribution_keep_has_no_default_and_none_keeps_everything():
    assert inspect.signature(explanation_cells.distribution_and_residual).parameters["keep"].default is None
    dist = explanation_cells.distribution_and_residual(additive.decompose(_SEVEN))
    assert len(dist["distribution"]) == 7
    assert dist["residual"]["n_groups"] == 0


def test_distribution_residual_lists_every_folded_item_with_its_own_value_and_share():
    result = additive.decompose(_SEVEN)
    dist = explanation_cells.distribution_and_residual(result, keep=3)
    res = dist["residual"]
    kept = {x["key"] for x in dist["distribution"]}
    assert len(kept) == 3
    items = res["items"]
    assert {x["key"] for x in items} == set(_SEVEN) - kept
    assert res["n_groups"] == len(items) == 4
    assert [x["key"] for x in items] == res["keys"]
    deltas = {k: c - b for k, (b, c) in _SEVEN.items()}
    total_abs = sum(abs(v) for v in deltas.values())
    for x in items:
        assert x["value"] == pytest.approx(deltas[x["key"]])
        assert x["contribution"] == pytest.approx(abs(deltas[x["key"]]) / total_abs)
    assert sum(x["value"] for x in items) == pytest.approx(res["value"])
    assert sum(x["contribution"] for x in items) == pytest.approx(res["contribution"])


def test_distribution_without_keep_has_no_folded_items():
    dist = explanation_cells.distribution_and_residual(additive.decompose(_SEVEN))
    assert dist["residual"]["items"] == []


@pytest.mark.parametrize("bad", BAD, ids=BAD_IDS)
def test_distribution_bad_keep_names_keep_and_the_value_in_both_languages(bad):
    with pytest.raises(ValueError) as info:
        explanation_cells.distribution_and_residual(additive.decompose(_SEVEN), keep=bad)
    _both_languages_name_and_value(str(info.value), "keep", bad)


# ---------- 2. render_bar_svg top_k ----------

ROWS = [
    {"label": "alpha", "value": 50.0, "share": 0.50},
    {"label": "beta", "value": -20.0, "share": -0.20},
    {"label": "gamma", "value": 15.0, "share": 0.15},
    {"label": "delta", "value": 10.0, "share": 0.10},
    {"label": "epsilon", "value": 5.0, "share": 0.05},
]


def test_bar_top_k_has_no_default():
    assert inspect.signature(report.render_bar_svg).parameters["top_k"].default is None


def test_bar_without_top_k_draws_every_row_and_collapses_nothing():
    result = report.render_bar_svg(ROWS, title="t")
    assert result["row_count"] == 5
    assert result["collapsed"] == []


def test_bar_top_k_larger_than_the_rows_collapses_nothing():
    result = report.render_bar_svg(ROWS, title="t", top_k=9)
    assert result["row_count"] == 5
    assert result["collapsed"] == []


def test_bar_top_k_lists_every_collapsed_row_with_its_own_value_and_share():
    result = report.render_bar_svg(ROWS, title="t", top_k=2)
    assert result["row_count"] == 3
    got = {x["label"]: x for x in result["collapsed"]}
    assert set(got) == {"gamma", "delta", "epsilon"}
    assert got["gamma"]["value"] == pytest.approx(15.0) and got["gamma"]["share"] == pytest.approx(0.15)
    assert got["epsilon"]["value"] == pytest.approx(5.0) and got["epsilon"]["share"] == pytest.approx(0.05)
    assert sum(x["value"] for x in result["collapsed"]) == pytest.approx(30.0)


def test_bar_collapsed_row_without_a_share_says_so_with_none():
    rows = [{"label": "a", "value": 5.0}, {"label": "b", "value": 4.0}, {"label": "c", "value": 1.0}]
    result = report.render_bar_svg(rows, title="t", top_k=1)
    assert [x["label"] for x in result["collapsed"]] == ["b", "c"]
    assert all(x["share"] is None for x in result["collapsed"])


@pytest.mark.parametrize("bad", BAD, ids=BAD_IDS)
def test_bar_bad_top_k_names_top_k_and_the_value_in_both_languages(bad):
    with pytest.raises(ValueError) as info:
        report.render_bar_svg(ROWS, title="t", top_k=bad)
    _both_languages_name_and_value(str(info.value), "top_k", bad)


# ---------- 3. reportpage.draw: the 前K项 entry ----------

def _write_blocks(tmp_path, spec_extra, lang_rows=None):
    for lang, (head_zh, head_en) in (("zh", ("标题", "")), ("en", ("Title", ""))):
        spec = {"类型": "条形", "标题": "parts", "行": [
            {"标签": r["label"] + ("" if lang == "zh" else "-en"), "数值": r["value"], "占比": r["share"]} for r in ROWS]}
        spec.update(spec_extra)
        block = {"标题": head_zh if lang == "zh" else head_en or "Title",
                 "章节": [{"小标题": "s" if lang == "en" else "节", "正文": "body", "图": [spec]}]}
        (tmp_path / f"report_blocks.{lang}.json").write_text(json.dumps(block, ensure_ascii=False), encoding="utf-8")


def test_draw_without_top_k_draws_every_row_and_adds_no_table(tmp_path):
    _write_blocks(tmp_path, {})
    out = reportpage.draw(tmp_path, lang="both", out=tmp_path / "o")
    assert out["problems"] == []
    md = (tmp_path / "o" / "report.zh.md").read_text(encoding="utf-8")
    assert "其余" not in md and "被并入" not in md


def test_draw_top_k_adds_a_table_with_every_collapsed_item_and_its_share_in_each_language(tmp_path):
    _write_blocks(tmp_path, {"前K项": 2})
    out = reportpage.draw(tmp_path, lang="both", out=tmp_path / "o")
    assert out["problems"] == []
    zh_md = (tmp_path / "o" / "report.zh.md").read_text(encoding="utf-8")
    en_md = (tmp_path / "o" / "report.en.md").read_text(encoding="utf-8")
    zh_html = (tmp_path / "o" / "report.zh.html").read_text(encoding="utf-8")
    for label in ("gamma", "delta", "epsilon"):
        assert label in zh_md and label in zh_html
        assert label + "-en" in en_md
    assert "其余 3 项" in zh_md and "Other 3 items" in en_md
    for share in (report._pct(0.15), report._pct(0.10), report._pct(0.05)):
        assert share in zh_md and share in en_md
    # kept rows are drawn in the chart, not repeated in the table
    assert "alpha" not in zh_md and "beta" not in zh_md


@pytest.mark.parametrize("bad", [0, -1, True, 2.5, "3"], ids=repr)
def test_draw_bad_top_k_is_a_problem_naming_the_field_and_the_value_in_both_languages(tmp_path, bad):
    _write_blocks(tmp_path, {"前K项": bad})
    out = reportpage.draw(tmp_path, lang="both", out=tmp_path / "o")
    hits = [p for p in out["problems"] if p.get("field") == "前K项"]
    assert len(hits) == 2 and {p["lang"] for p in hits} == {"zh", "en"}
    for p in hits:
        assert p["值"] == repr(bad)
        _both_languages_name_and_value(p["说明"], "前K项", bad)
    assert out["charts"] == {"zh": 0, "en": 0}
    assert all(p.get("field") != "参数格式" for p in out["problems"])


def test_draw_top_k_none_means_every_row(tmp_path):
    _write_blocks(tmp_path, {"前K项": None})
    out = reportpage.draw(tmp_path, lang="both", out=tmp_path / "o")
    assert out["problems"] == [] and out["charts"] == {"zh": 1, "en": 1}
