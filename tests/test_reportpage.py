"""Offline HTML packer and fixed-header history range chart: paired trigger / control cases."""

from __future__ import annotations

import json
import re
from pathlib import Path

from aib import netpage, reportpage

HISTORY = [
    {"period_label": "P-A", "change": 1.5},
    {"period_label": "P-B", "change": -0.5},
    {"period_label": "P-C", "change": 2.0},
]

MATCHED_CHECK = {
    "check_name": "parts_add_up",
    "expected": 10.0,
    "actual": 10.0,
    "diff": 0.0,
    "matched": True,
}

UNMATCHED_CHECK = {
    "check_name": "parts_add_up",
    "expected": 10.0,
    "actual": 7.5,
    "diff": 2.5,
    "matched": False,
}

TINY_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
    '<rect width="10" height="10" fill="#1f4e79"/></svg>'
)

CONFIRMED_DOC_MD = (
    "# Notes\n\n"
    "A document record is confirmed: the calendar label changed in period P-B.\n\n"
    "![range](charts/range.svg)\n"
)

BANNER_MARKERS = (
    'class="banners"',
    "交付前自检没通过",
    "A pre-delivery check failed",
    "数据存疑：",
    "Data in doubt:",
    "blocked_banner",
)


def _page(**kwargs):
    defaults = {
        "title": "Period comparison",
        "markdown": CONFIRMED_DOC_MD,
        "svg_assets": {"charts/range.svg": TINY_SVG},
        "checks": [MATCHED_CHECK],
        "lang": "zh",
    }
    defaults.update(kwargs)
    return reportpage.render_report_html(**defaults)


def _assert_no_banners(html: str) -> None:
    for marker in BANNER_MARKERS:
        assert marker not in html, f"unexpected banner marker: {marker}"


# ---------- range chart: should draw ----------


def test_range_svg_draws_history_bars_and_current_change():
    out = reportpage.render_range_svg(HISTORY, current_change=0.25, lang="zh")
    assert out["missing_columns"] == []
    assert out["history_count"] == 3
    svg = out["svg"]
    assert svg.startswith("<svg")
    assert "P-A" in svg and "P-B" in svg and "P-C" in svg
    assert svg.count("<rect") >= 4  # three history bars + current


def test_range_svg_draws_optional_band_when_low_and_high_are_given():
    out = reportpage.render_range_svg(
        HISTORY, current_change=0.25, band_low=-1.0, band_high=1.0, unit="u", lang="zh"
    )
    assert out["missing_columns"] == []
    svg = out["svg"]
    assert svg
    # A band is a filled rectangle spanning the plot, distinct from the bars.
    assert 'fill="#dafbe1"' in svg or "band" in svg.lower()


def test_range_svg_english_labels_when_lang_is_en():
    out = reportpage.render_range_svg(HISTORY, current_change=0.25, lang="en")
    assert out["missing_columns"] == []
    assert "now" in out["svg"].lower() or "current" in out["svg"].lower()


# ---------- range chart: should not invent a chart ----------


def test_range_svg_missing_period_label_returns_only_missing_columns():
    rows = [{"change": 1.5}, {"change": -0.5}]
    out = reportpage.render_range_svg(rows, current_change=0.25)
    assert "period_label" in out["missing_columns"]
    assert out.get("svg", "") == ""
    assert out.get("history_count", 0) == 0


def test_range_svg_missing_change_returns_only_missing_columns():
    rows = [{"period_label": "P-A"}, {"period_label": "P-B"}]
    out = reportpage.render_range_svg(rows, current_change=0.25)
    assert "change" in out["missing_columns"]
    assert out.get("svg", "") == ""
    assert out.get("history_count", 0) == 0


def test_range_svg_without_band_still_draws_history():
    out = reportpage.render_range_svg(HISTORY, current_change=0.25)
    assert out["missing_columns"] == []
    assert out["svg"]
    assert 'fill="#dafbe1"' not in out["svg"]


# ---------- HTML packer: should render evidence as given ----------


def test_unmatched_check_still_renders_full_html_and_shows_diff():
    out = _page(checks=[UNMATCHED_CHECK])
    assert out["missing_columns"] == []
    html = out["html"]
    assert html
    assert "<html" in html.lower()
    assert "parts_add_up" in html
    assert "2.5" in html
    assert "7.5" in html
    _assert_no_banners(html)


def test_matched_check_renders_without_banners():
    out = _page(checks=[MATCHED_CHECK])
    assert out["missing_columns"] == []
    html = out["html"]
    assert "parts_add_up" in html
    assert "10.0" in html or "10" in html
    _assert_no_banners(html)


def test_confirmed_document_record_is_not_tagged_pending():
    out = _page()
    html = out["html"]
    assert "document record is confirmed" in html
    assert "待确认" not in html
    assert "to confirm" not in html.lower()
    assert 'class="pill warn"' not in html


def test_svg_assets_are_inlined_into_html():
    out = _page()
    assert out["missing_columns"] == []
    assert out["embedded_svgs"] >= 1
    html = out["html"]
    assert "<svg" in html
    assert 'fill="#1f4e79"' in html
    # The relative path is replaced by the inline drawing, not left as a remote fetch.
    assert 'src="charts/range.svg"' not in html


def test_html_escapes_script_like_text_in_title_and_markdown():
    poison = 'x </script><script>window.__pwned=1</script>'
    out = reportpage.render_report_html(
        title=poison,
        markdown=f"Body {poison}",
        lang="en",
    )
    html = out["html"]
    assert "</script><script>window.__pwned" not in html
    assert "&lt;/script" in html


def test_english_page_uses_english_check_headers():
    out = _page(lang="en")
    html = out["html"]
    assert 'lang="en"' in html
    assert "parts_add_up" in html


# ---------- HTML packer: should stay offline and refuse incomplete tables ----------


def test_html_has_no_external_script_src():
    html = _page()["html"]
    scripts = re.findall(r"<script[^>]*>", html, flags=re.I)
    assert all("src=" not in tag.lower() for tag in scripts)
    assert "<script" not in html.lower()


def test_html_has_no_remote_resources_and_can_stand_alone(tmp_path):
    html = _page()["html"]
    assert not re.search(r"""(?:src|href)\s*=\s*["']?(?:https?:)?//""", html)
    assert not re.search(r"(?:fetch|XMLHttpRequest|WebSocket)\s*\(", html)
    path = tmp_path / "offline.html"
    path.write_text(html, encoding="utf-8")
    loaded = path.read_text(encoding="utf-8")
    assert loaded == html
    assert "<html" in loaded.lower()


def test_render_report_html_missing_title_returns_missing_columns():
    out = reportpage.render_report_html(title=None, markdown="Body text.", lang="zh")
    assert "title" in out["missing_columns"]
    assert out.get("html", "") == ""
    assert out.get("embedded_svgs", 0) == 0


def test_render_report_html_missing_markdown_returns_missing_columns():
    out = reportpage.render_report_html(title="Period comparison", markdown=None, lang="zh")
    assert "markdown" in out["missing_columns"]
    assert out.get("html", "") == ""
    assert out.get("embedded_svgs", 0) == 0


def test_checks_missing_check_name_returns_missing_columns():
    row = {"expected": 1.0, "actual": 1.0, "diff": 0.0, "matched": True}
    out = _page(checks=[row])
    assert "check_name" in out["missing_columns"]
    assert out.get("html", "") == ""


def test_checks_missing_matched_returns_missing_columns():
    row = {"check_name": "parts_add_up", "expected": 1.0, "actual": 1.0, "diff": 0.0}
    out = _page(checks=[row])
    assert "matched" in out["missing_columns"]
    assert out.get("html", "") == ""


def test_intake_empty_list_answer_counts_as_answered(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "draft.json").write_text(json.dumps({
        "language": "zh",
        "questions": [
            {"id": "q1", "ask": "A?", "options": [{"value": "x", "label": "X"}], "suggested": "x"},
            {"id": "q2", "ask": "B?", "options": [{"value": "y", "label": "Y"}], "multi": True},
        ],
    }, ensure_ascii=False), encoding="utf-8")
    # q2 answered with empty selection; q1 unanswered
    page = Path(netpage.write_intake(ws, {"q2": []})["page"]).read_text(encoding="utf-8")
    assert "已回答 1 / 2" in page or "1 / 2" in page
    assert "还有 1" in page
