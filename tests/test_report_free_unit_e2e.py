"""A free text unit goes through `draw` end to end: no problem is returned, and the unit text is in the charts of
both languages.

`draw` lives in reportpage.py on the card 9 / draw branch. On a branch without it the test is skipped; it is not a
pass. Fictional blocks only.
"""

from __future__ import annotations

import json

import pytest

try:
    from aib import reportpage
    HAS_DRAW = hasattr(reportpage, "draw")
except Exception:  # card 9 code that needs card 7 names may not import on this branch
    reportpage = None
    HAS_DRAW = False

pytestmark = pytest.mark.skipif(
    not HAS_DRAW,
    reason="reportpage.draw is not on this branch (it is on the card 9 / draw branch); run on a tree that has both card 7 and draw",
)

UNITS = ["GBP", "英镑", "元", "CNY", "万 元"]


def _blocks(lang, unit):
    zh = lang == "zh"
    return {
        "标题": "虚构周报" if zh else "Made-up weekly report",
        "章节": [{
            "小标题": "发生了什么" if zh else "What happened",
            "正文": "虚构数字。" if zh else "Made-up numbers.",
            "图": [
                {"类型": "瀑布", "标题": "各地区贡献" if zh else "Contribution by region",
                 "基期": 1200000, "当期": 1134500, "单位": unit,
                 "步": [{"标签": "甲", "数值": -42300}, {"标签": "乙", "数值": -31900},
                       {"标签": "其余", "数值": 8700, "是否余差": True}]},
                {"类型": "日趋势", "标题": "每日" if zh else "Daily", "单位": unit,
                 "行": [{"日期": "2026-05-01", "序列": "当期", "数值": 170000},
                       {"日期": "2026-05-01", "序列": "基期", "数值": 171000},
                       {"日期": "2026-05-02", "序列": "当期", "数值": 168000},
                       {"日期": "2026-05-02", "序列": "基期", "数值": 169500}]},
            ],
        }],
        "核对证据": [{"核对项": "地区合计" if zh else "Regions add up", "期望值": -65500, "实算值": -65500,
                  "差值": 0, "是否对上": True}],
    }


@pytest.mark.parametrize("unit", UNITS)
def test_free_text_unit_draws_with_no_problem_and_shows_in_both_languages(tmp_path, unit):
    ws = tmp_path / "ws"
    ws.mkdir()
    for lang in ("zh", "en"):
        (ws / f"report_blocks.{lang}.json").write_text(json.dumps(_blocks(lang, unit), ensure_ascii=False),
                                                       encoding="utf-8")
    out = tmp_path / "out"
    result = reportpage.draw(ws, lang="both", out=out)
    assert result["problems"] == []
    assert result["charts"] == {"zh": 2, "en": 2}
    for lang in ("zh", "en"):
        charts = sorted((out / "charts" / lang).glob("*.svg"))
        assert len(charts) == 2
        for chart in charts:
            text = chart.read_text(encoding="utf-8")
            assert f" {unit}<" in text, (lang, chart.name)      # a number followed by the unit, as written
