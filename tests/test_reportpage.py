"""Offline HTML packer and fixed-header history range chart: paired trigger / control cases."""

from __future__ import annotations

import json
import re
from pathlib import Path

from aib import netpage, reportpage
from aib.run import fingerprint

HISTORY = [
    {"period_label": "P-A", "change": 1.5},
    {"period_label": "P-B", "change": -0.5},
    {"period_label": "P-C", "change": 2.0},
]

MATCHED_CHECK = {
    "check": "parts_add_up",
    "got": 10.0,
    "want": 10.0,
    "gap": 0.0,
    "closed": True,
}

UNMATCHED_CHECK = {
    "check": "parts_add_up",
    "got": 7.5,
    "want": 10.0,
    "gap": -2.5,
    "closed": False,
}

CHART_CHECK = {"check": "main-chart", "got": 120.0, "want": 125.0, "gap": -5.0, "closed": False}
NAN_CHECK = {"check": "nan-case", "got": float("nan"), "want": 125.0, "gap": float("nan"), "closed": False}
OLD_NAME_CHECK = {"check_name": "parts_add_up", "expected": 10.0, "actual": 7.5, "diff": 2.5, "matched": False}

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
    assert svg.count("<rect") == 4  # three history bars + current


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


# ---------- range chart: rows it cannot draw are counted, not dropped silently ----------


def test_range_svg_counts_rows_with_unusable_change_as_skipped():
    rows = HISTORY + [
        {"period_label": "P-X", "change": float("nan")},
        {"period_label": "P-Y", "change": "abc"},
        {"period_label": "P-Z", "change": True},
    ]
    out = reportpage.render_range_svg(rows, current_change=0.25)
    assert out["missing_columns"] == []
    assert out["history_count"] == 3
    assert out["skipped"] == 3
    assert "P-X" not in out["svg"] and "P-Y" not in out["svg"] and "P-Z" not in out["svg"]


def test_range_svg_skipped_is_zero_when_every_row_is_drawn():
    out = reportpage.render_range_svg(HISTORY, current_change=0.25)
    assert out["skipped"] == 0
    assert out["history_count"] == len(HISTORY)


def test_range_svg_missing_columns_return_has_zero_skipped():
    out = reportpage.render_range_svg([{"change": 1.0}], current_change=0.25)
    assert out["missing_columns"] == ["period_label"]
    assert out["skipped"] == 0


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
    assert out["embedded_svgs"] == 1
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


def test_page_has_no_script_tag_when_charts_drawn_by_the_tool_are_inlined():
    chart = reportpage.render_range_svg(HISTORY, current_change=0.25, band_low=-1.0, band_high=1.0)["svg"]
    second = reportpage.render_range_svg(HISTORY, current_change=-0.5)["svg"]
    for lang in ("zh", "en"):
        out = reportpage.render_report_html(
            title="Neutral",
            markdown="![range](charts/range.svg)\n\nBody text.",
            svg_assets={"charts/range.svg": chart, "charts/not-placed.svg": second},  # the second one is appended
            checks=[UNMATCHED_CHECK, NAN_CHECK],
            lang=lang,
        )
        html = out["html"]
        assert out["embedded_svgs"] == 2
        assert html.lower().count("<svg") == 2
        assert "<script" not in html.lower()
        assert "javascript:" not in html.lower()
        assert not re.search(r"\son\w+\s*=", html)


SUSPECT_NOTE_MD = (
    "# Neutral weekly note\n\n"
    "Data note: the workspace data was marked suspect (quality: suspect). The report is still produced.\n\n"
    "## Section one\n\nThe measure moved by 3.0 points; the note above does not change it.\n\n"
    "## Section two\n\nA second paragraph that must survive untouched.\n"
)


def test_page_is_still_built_with_the_markdown_passed_through_when_data_is_marked_suspect():
    """The workspace data marked suspect does not stop the page: nothing is withheld, shortened or rewritten."""
    suspect_check = dict(UNMATCHED_CHECK, quality="suspect")
    for lang in ("zh", "en"):
        plain = reportpage.render_report_html(title="Neutral", markdown=SUSPECT_NOTE_MD, checks=[MATCHED_CHECK], lang=lang)
        suspect = reportpage.render_report_html(title="Neutral", markdown=SUSPECT_NOTE_MD, checks=[suspect_check], lang=lang)
        assert suspect["missing_columns"] == []
        html = suspect["html"]
        assert html and "<html" in html.lower()
        # every sentence the AI wrote is in the page as written
        for sentence in (
            "Data note: the workspace data was marked suspect (quality: suspect). The report is still produced.",
            "The measure moved by 3.0 points; the note above does not change it.",
            "A second paragraph that must survive untouched.",
        ):
            assert sentence in html
        assert html.count("<h2") == plain["html"].count("<h2")  # same sections as a page with clean data
        assert "Section one" in html and "Section two" in html
        # the failed check row is shown, with its extra field as key=value
        assert "parts_add_up" in html and "quality=suspect" in html
        # no banner, no yellow tag, no "blocked" wording added by the packer
        _assert_no_banners(html)
        assert "blocked" not in html.lower().replace("blocked_banner", "")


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


def test_checks_missing_check_returns_missing_columns():
    row = {"got": 1.0, "want": 1.0, "gap": 0.0, "closed": True}
    out = _page(checks=[row])
    assert "check" in out["missing_columns"]
    assert out.get("html", "") == ""


def test_checks_missing_closed_returns_missing_columns():
    row = {"check": "parts_add_up", "got": 1.0, "want": 1.0, "gap": 0.0}
    out = _page(checks=[row])
    assert "closed" in out["missing_columns"]
    assert out.get("html", "") == ""


def test_checks_each_of_the_five_columns_is_required():
    full = {"check": "parts_add_up", "got": 1.0, "want": 1.0, "gap": 0.0, "closed": True}
    for col in ("check", "got", "want", "gap", "closed"):
        row = {k: v for k, v in full.items() if k != col}
        out = _page(checks=[row])
        assert out["missing_columns"] == [col], col
        assert out.get("html", "") == ""


def test_checks_with_the_old_field_names_are_refused_not_translated():
    out = _page(checks=[OLD_NAME_CHECK])
    assert out["missing_columns"] == ["check", "got", "want", "gap", "closed"]
    assert out.get("html", "") == ""


def test_open_check_row_is_shown_as_given_with_got_want_gap():
    out = _page(checks=[CHART_CHECK])
    assert out["missing_columns"] == []
    html = out["html"]
    assert "main-chart" in html
    for shown in ("120.0", "125.0", "-5.0"):
        assert shown in html
    _assert_no_banners(html)


def test_nan_in_got_or_gap_is_written_as_NaN():
    html = _page(checks=[NAN_CHECK])["html"]
    assert html.count(">NaN<") == 2
    assert "nan" not in html.replace("NaN", "").replace("nan-case", "").lower()


def test_other_fields_are_shown_as_key_value_in_the_order_given():
    row = dict(CHART_CHECK, labels="a|b", sum_base=10.0, closed_base=True)
    html = _page(checks=[row])["html"]
    first, second, third = (html.index(x) for x in ("labels=a|b", "sum_base=10.0", "closed_base=True"))
    assert first < second < third
    plain = _page(checks=[CHART_CHECK])["html"]
    assert "sum_base=" not in plain and "labels=" not in plain


def test_fingerprint_stable_without_created_at():
    """Restored from the old file: run.fingerprint, not the page. A hand-built fictional record, no run."""
    rec = {"config": {"metric": "m", "current": ["2026-01-05", "2026-01-11"]}, "cuts": [{"dimension": "d", "keys": ["a", "b"]}],
           "created_at": "2026-02-01T08:00:00"}
    fp = fingerprint(rec)
    assert len(fp) == 12
    rec["fingerprint"] = fp
    assert fingerprint(rec) == fp  # the stored value does not feed back into itself
    rec2 = dict(rec)
    rec2["created_at"] = "1999-01-01T00:00:00"
    assert fingerprint(rec2) == fp
    rec3 = dict(rec)
    rec3["cuts"] = [{"dimension": "d", "keys": ["a", "c"]}]
    assert fingerprint(rec3) != fp  # content still counts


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


# ---------- neutral layout cases (replace the removed page-judgment tests) ----------


def _visible(html: str) -> str:
    html = re.sub(r"<style[\s\S]*?</style>", " ", html)
    return re.sub(r"<[^>]+>", " ", html)


def _table_cells(html: str) -> list[list[str]]:
    rows = []
    for tr in re.findall(r"<tr>(.*?)</tr>", html, flags=re.S):
        rows.append([re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, flags=re.S)])
    return rows


def test_data_note_paragraph_is_plain_text_and_not_a_banner():
    md = "## Data note\n\nOne cut could not be computed for the earlier period."
    for lang in ("zh", "en"):
        html = reportpage.render_report_html(title="Neutral", markdown=md, lang=lang)["html"]
        assert "<p>One cut could not be computed for the earlier period.</p>" in html
        _assert_no_banners(html)
        assert "banner" not in html.lower()


def test_inline_command_line_keeps_every_argument_in_code():
    md = "Reproduce with `aib run --metric m --previous-window 2026-10-05 2026-10-11`."
    html = reportpage.render_report_html(title="Neutral", markdown=md)["html"]
    assert "<code>aib run --metric m --previous-window 2026-10-05 2026-10-11</code>" in html


def test_table_numeric_cells_are_right_aligned_and_integers_stay_integers():
    md = "| part | w1 | w2 |\n|---|---|---|\n| A | 1,200 | +35 |\n| B | −40 | 7 |"
    cells = reportpage.md_to_html(md)
    assert cells.count('<td class="r">') == 4
    assert '<td>A</td>' in cells and '<td>B</td>' in cells
    rows = _table_cells(cells)
    assert rows[1][1:] == ["1,200", "+35"]
    assert all("." not in c for r in rows[1:] for c in r[1:])


def test_table_rows_have_as_many_cells_as_the_header_and_no_empty_cell():
    md = "| part | structure | rate | interaction |\n|---|---|---|---|\n| A | +1.0 | −0.5 | 0.1 |\n| B | 2.0 | 3.0 | −4.0 |"
    rows = _table_cells(reportpage.md_to_html(md))
    assert len(rows) == 3
    assert all(len(r) == len(rows[0]) for r in rows)
    assert all(c != "" for r in rows for c in r)


def test_unit_suffix_and_signs_are_kept_verbatim():
    md = "| part | change |\n|---|---|\n| A | +1.2pp |\n| B | −0.4pp |\n| C | 12.50 |"
    html = reportpage.render_report_html(title="Neutral", markdown=md)["html"]
    rows = _table_cells(html)
    assert [r[1] for r in rows[1:4]] == ["+1.2pp", "−0.4pp", "12.50"]
    assert 'class="r">+1.2pp<' in html


def test_signed_share_text_is_not_rewritten():
    md = "Side share is 96.9% of the total change, not +96.9%.\n\nOther side 81.2% (share of all cross movement)."
    for lang in ("zh", "en"):
        visible = _visible(reportpage.render_report_html(title="Neutral", markdown=md, lang=lang)["html"])
        assert "96.9% of the total change, not +96.9%." in visible
        assert "81.2% (share of all cross movement)" in visible


def test_key_value_landing_line_keeps_equals_signs_and_bold():
    md = "**Landing** alpha=a, channel=ca, share 30%"
    html = reportpage.render_report_html(title="Neutral", markdown=md)["html"]
    assert "<b>Landing</b> alpha=a, channel=ca, share 30%" in html


def test_zh_and_en_pages_of_the_same_markdown_have_the_same_sections():
    md = "# One\n\ntext\n\n## Two\n\n- item\n\n| a | b |\n|---|---|\n| 1 | 2 |"
    zh = reportpage.render_report_html(title="Neutral", markdown=md, checks=[MATCHED_CHECK], lang="zh")["html"]
    en = reportpage.render_report_html(title="Neutral", markdown=md, checks=[MATCHED_CHECK], lang="en")["html"]
    for tag in ("<h1", "<h2", "<h3", "<table", "<li", "<section"):
        assert zh.count(tag) == en.count(tag), tag


def test_notice_items_render_one_list_entry_each_and_nothing_when_absent():
    with_items = reportpage.render_report_html(
        title="Neutral", markdown="Skipped tables:\n\n- notes_rows\n- other_table"
    )["html"]
    assert with_items.count("<li>") == 2
    assert "notes_rows" in with_items and "other_table" in with_items
    without = reportpage.render_report_html(title="Neutral", markdown="Nothing was skipped.")["html"]
    assert "<li>" not in without
    assert "notes_rows" not in without


def test_packer_adds_no_sentence_of_its_own():
    html = reportpage.render_report_html(title="Neutral", markdown="Only this line.", lang="en")["html"]
    words = " ".join(_visible(html).split())
    assert words == "Neutral · Analysis report Neutral Report body Only this line."
