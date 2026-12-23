"""Card 7 replacements for old tests that asserted removed report judgements.

The old tests checked wording that the old render chose for the reader: block banners,
suspect warnings, headline verbs, owner fallbacks, truncation and de-duplication. The tools
now lay out what they are given, so these neutral tests check the honest side of that:
nothing is added, hidden, merged or rewritten. Fictional rows only.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import pytest

from aib.report import (
    pairwise_jaccard_overlap,
    render_bar_svg,
    render_daily_svg,
    render_report_md,
    render_waterfall_svg,
)

NS = "{http://www.w3.org/2000/svg}"
ADDED_WORDS = (
    "数据存疑", "Data in doubt", "交付前自检没通过", "还不是发现", "看不出变化",
    "no visible change", "not a finding", "no owner", "没有登记负责人", "main cause", "主因",
)


def _texts(svg):
    return [(t.text or "") for t in ET.fromstring(svg).iter(NS + "text")]


def _md(sections, checks=None, lang="zh", title="T"):
    result = render_report_md(sections, title=title, checks=checks, lang=lang)
    assert result["missing_columns"] == []
    return result["markdown"]


def _check_lines(md):
    return [line for line in md.splitlines() if line.startswith("- ")]


UNMATCHED = {"check_name": "parts_add_up", "expected": 100.0, "actual": 97.5, "diff": -2.5, "matched": False}
SEC = {"title": "One", "body_md": "Body text one."}


# ---- check evidence is shown as given, never as a banner ---------------------------------------

@pytest.mark.parametrize("lang, words", [("zh", ("期望值=100.0", "实算值=97.5", "差值=-2.5", "是否对上=False")),
                                         ("en", ("expected=100.0", "actual=97.5", "diff=-2.5", "matched=False"))])
def test_neutral_unmatched_check_prints_all_four_fields(lang, words):
    line = _check_lines(_md([SEC], [UNMATCHED], lang))[0]
    assert line.startswith("- parts_add_up:")
    for word in words:
        assert word in line
    for marker in ADDED_WORDS:
        assert marker.lower() not in line.lower()


def test_neutral_several_unmatched_checks_each_get_their_own_line():
    checks = [dict(UNMATCHED, check_name=f"check_{i}") for i in range(4)]
    lines = _check_lines(_md([SEC], checks))
    assert [line.split(":")[0] for line in lines] == [f"- check_{i}" for i in range(4)]


def test_neutral_unmatched_check_leaves_every_section_body_untouched():
    sections = [{"title": f"S{i}", "body_md": f"Body {i} stays."} for i in range(3)]
    plain = _md(sections)
    with_check = _md(sections, [UNMATCHED])
    assert with_check.startswith(plain.rstrip("\n"))
    for marker in ADDED_WORDS:
        assert marker.lower() not in with_check.lower()


def test_neutral_check_diff_text_is_printed_as_given():
    evidence = "rows 12 vs 13; first gap at row 7"
    line = _check_lines(_md([SEC], [dict(UNMATCHED, diff=evidence)]))[0]
    assert f"差值={evidence};" in line


def test_neutral_missing_optional_check_fields_print_a_dash():
    line = _check_lines(_md([SEC], [{"check_name": "bare", "matched": True}]))[0]
    assert "期望值=—" in line and "实算值=—" in line and "差值=—" in line and "是否对上=True" in line


@pytest.mark.parametrize("lang, heading", [("zh", "## 核对"), ("en", "## Checks")])
def test_neutral_checks_section_follows_the_sections(lang, heading):
    md = _md([SEC, {"title": "Two", "body_md": "Body two."}], [UNMATCHED], lang)
    assert md.index("## Two") < md.index(heading)
    assert md.count(heading) == 1


def test_neutral_check_names_print_verbatim_with_symbols_and_unicode():
    names = ["a/b (c)", "核对：合计 = 总数", "x_y-z.v2"]
    lines = _check_lines(_md([SEC], [dict(UNMATCHED, check_name=n) for n in names]))
    assert [line.split(": 期望值")[0] for line in lines] == [f"- {n}" for n in names]


def test_neutral_check_numbers_print_without_rounding():
    line = _check_lines(_md([SEC], [dict(UNMATCHED, expected=1000.0, actual=1000.4, diff=0.4000000000000909)]))[0]
    assert "期望值=1000.0" in line and "实算值=1000.4" in line and "差值=0.4000000000000909" in line


def test_neutral_matched_value_prints_as_given():
    line = _check_lines(_md([SEC], [dict(UNMATCHED, matched="partly")]))[0]
    assert line.endswith("是否对上=partly")


@pytest.mark.parametrize("checks", [None, []])
def test_neutral_no_checks_means_no_checks_section(checks):
    md = _md([SEC], checks)
    assert "## 核对" not in md and _check_lines(md) == []


def test_neutral_check_order_is_the_order_given():
    names = ["zeta", "alpha", "mid"]
    lines = _check_lines(_md([SEC], [dict(UNMATCHED, check_name=n) for n in names]))
    assert [line.split(":")[0][2:] for line in lines] == names


def test_neutral_check_line_count_equals_check_count():
    checks = [dict(UNMATCHED, check_name=f"c{i}", matched=bool(i % 2)) for i in range(11)]
    assert len(_check_lines(_md([SEC], checks))) == 11


def test_neutral_waterfall_open_diff_draws_every_step_label():
    steps = [{"label": "alpha", "value": 3.0}, {"label": "beta", "value": -1.0}, {"label": "rest", "value": 0.5, "is_residual": True}]
    result = render_waterfall_svg(steps, base=10.0, current=13.0, title="w")
    texts = _texts(result["svg"])
    assert result["diff"] == pytest.approx(-0.5)
    for label in ("alpha", "beta", "rest"):
        assert label in texts


def test_neutral_waterfall_open_diff_adds_no_warning_text():
    steps = [{"label": "alpha", "value": 3.0}]
    result = render_waterfall_svg(steps, base=10.0, current=20.0, title="w")
    joined = " ".join(_texts(result["svg"])).lower()
    for marker in ADDED_WORDS + ("warning", "mismatch", "does not add"):
        assert marker.lower() not in joined


# ---- nothing is added to what the caller wrote ------------------------------------------------

@pytest.mark.parametrize("lang", ["zh", "en"])
def test_neutral_section_prints_title_and_body_only(lang):
    md = _md([SEC], None, lang, title="Report")
    assert md == "# Report\n\n## One\n\nBody text one.\n"


def test_neutral_no_owner_or_threshold_sentence_is_added():
    md = _md([{"title": "Quiet", "body_md": "Nothing moved."}])
    assert md.count("\n") == len("# T\n\n## Quiet\n\nNothing moved.\n".split("\n")) - 1
    for marker in ADDED_WORDS + ("门槛", "threshold", "负责人", "owner"):
        assert marker.lower() not in md.lower()


def test_neutral_percent_signs_appear_only_when_the_input_has_them():
    assert "%" not in _md([{"title": "A", "body_md": "No ratios here.", "tables": [{"headers": ["k", "v"], "rows": [["a", "1"]]}]}])
    assert "30.0%" in _md([{"title": "A", "body_md": "Share is 30.0%."}])


def test_neutral_table_cells_print_verbatim():
    table = {"headers": ["Segment", "Change"], "rows": [["x", "+50.0%"], ["y", "\u22120.00"], ["z", ""]]}
    md = _md([{"title": "A", "body_md": "b", "tables": [table]}])
    assert "| Segment | Change |" in md and "| x | +50.0% |" in md and "| y | \u22120.00 |" in md and "| z |  |" in md


def test_neutral_body_that_says_none_is_left_alone():
    md = _md([{"title": "A", "body_md": "None."}, {"title": "B", "body_md": ""}])
    assert "None." in md and "## B" in md


def test_neutral_section_without_tables_or_charts_has_no_extra_blocks():
    md = _md([SEC])
    assert "|" not in md and "![" not in md


# ---- numbers and charts are not softened ---------------------------------------------------------

def test_neutral_bar_display_value_wins_for_a_tiny_number():
    result = render_bar_svg([{"label": "a", "value": 1e-06, "display_value": "1.00e-06"}], title="t")
    assert "1.00e-06" in _texts(result["svg"])


def test_neutral_waterfall_equal_base_and_current_draws_all_bars():
    result = render_waterfall_svg([{"label": "s", "value": 0.0}], base=5.0, current=5.0, title="w")
    assert result["diff"] == 0.0 and result["net_change"] == 0.0
    assert len(list(ET.fromstring(result["svg"]).iter(NS + "rect"))) == 3


def test_neutral_waterfall_near_equal_returns_the_exact_net_change():
    result = render_waterfall_svg([{"label": "s", "value": 0.4}], base=1000.0, current=1000.4, title="w")
    assert result["net_change"] == pytest.approx(0.4) and result["base"] == 1000.0 and result["current"] == 1000.4
    assert result["diff"] == pytest.approx(0.0, abs=1e-9)


def test_neutral_bar_negative_values_use_the_true_minus_sign():
    result = render_bar_svg([{"label": "a", "value": -3.0}], title="t")
    shown = [t for t in _texts(result["svg"]) if re.search(r"\d", t)]
    assert shown and all("\u2212" in t and "-" not in t for t in shown)


def test_neutral_daily_equal_series_draws_both_lines():
    rows = [{"day": f"2026-01-0{d}", "series": s, "value": 5.0} for d in (1, 2, 3) for s in ("current", "base")]
    result = render_daily_svg(rows, title="d")
    assert result["point_count"] == 6 and result["svg"].count("<polyline") == 2


def test_neutral_daily_base_only_series_still_draws():
    rows = [{"day": f"2026-01-0{d}", "series": "base", "value": float(d)} for d in (1, 2, 3)]
    result = render_daily_svg(rows, title="d")
    assert result["missing_columns"] == [] and result["point_count"] == 3 and result["svg"].startswith("<svg")


# ---- structure is the caller's ----------------------------------------------------------------------

def test_neutral_both_languages_give_the_same_number_of_sections():
    sections = [{"title": f"S{i}", "body_md": "b"} for i in range(5)]
    zh = render_report_md(sections, title="T", lang="zh")
    en = render_report_md(sections, title="T", lang="en")
    assert zh["section_count"] == en["section_count"] == 5
    assert zh["markdown"].count("\n## ") == en["markdown"].count("\n## ") == 5


def test_neutral_first_block_after_the_title_is_the_first_section_given():
    md = _md([{"title": "First", "body_md": "f"}, {"title": "Second", "body_md": "s"}])
    assert md.splitlines()[:3] == ["# T", "", "## First"]


def test_neutral_many_combination_sections_all_print_in_order():
    sections = [{"title": f"combo {i}", "body_md": f"landing {i}"} for i in range(10)]
    md = _md(sections)
    assert [m for m in re.findall(r"^## (combo \d+)$", md, re.M)] == [f"combo {i}" for i in range(10)]


# ---- nothing is merged or dropped ------------------------------------------------------------------

def test_neutral_overlap_of_identical_groups_is_one():
    pairs = pairwise_jaccard_overlap([{"id": "a", "members": [1, 2]}, {"id": "b", "members": [2, 1]}])["pairs"]
    assert pairs == [{"left": "a", "right": "b", "jaccard": 1.0}]


def test_neutral_overlap_pair_above_any_threshold_is_still_returned():
    members = list(range(100))
    result = pairwise_jaccard_overlap([{"id": "a", "members": members}, {"id": "b", "members": members[:99]}])
    assert len(result["pairs"]) == 1 and result["pairs"][0]["jaccard"] == pytest.approx(0.99)


def test_neutral_overlap_of_two_empty_groups_is_zero_not_nan():
    pair = pairwise_jaccard_overlap([{"id": "a", "members": []}, {"id": "b", "members": []}])["pairs"][0]
    assert pair["jaccard"] == 0.0


def test_neutral_overlap_of_three_groups_makes_three_pairs():
    groups = [{"id": i, "members": [i, 9]} for i in ("a", "b", "c")]
    pairs = pairwise_jaccard_overlap(groups)["pairs"]
    assert {(p["left"], p["right"]) for p in pairs} == {("a", "b"), ("a", "c"), ("b", "c")}


def test_neutral_identical_tables_in_two_sections_both_print():
    table = {"headers": ["k"], "rows": [["v"]]}
    md = _md([{"title": "A", "body_md": "a", "tables": [table]}, {"title": "B", "body_md": "b", "tables": [table]}])
    assert md.count("| k |") == 2


def test_neutral_same_chart_path_twice_prints_twice():
    chart = {"alt": "chart", "path": "charts/w.svg"}
    md = _md([{"title": "A", "body_md": "a", "charts": [chart, chart]}])
    assert md.count("![chart](charts/w.svg)") == 2


def test_neutral_same_section_title_twice_prints_twice():
    md = _md([{"title": "Same", "body_md": "one"}, {"title": "Same", "body_md": "two"}])
    assert md.count("## Same") == 2 and "one" in md and "two" in md


def test_neutral_tables_with_identical_rows_in_one_section_both_print():
    table = {"headers": ["k"], "rows": [["v"], ["v"]]}
    md = _md([{"title": "A", "body_md": "a", "tables": [table, table]}])
    assert md.count("| v |") == 4


# ---- the tools do not add a reason or a tag ---------------------------------------------------------

def test_neutral_body_without_hypothesis_words_gets_no_tag_added():
    md = _md([{"title": "Landing", "body_md": "Cell alpha=a moved."}], lang="en")
    for marker in ("unconfirmed", "not yet confirmed", "还没证实", "hypothesis", "推测"):
        assert marker.lower() not in md.lower()


def test_neutral_body_with_hypothesis_words_is_left_exactly_as_given():
    body = "Reason is a guess; 业务原因还没证实."
    md = _md([{"title": "Landing", "body_md": body}])
    assert md.count(body) == 1 and md.count("还没证实") == 1


def test_neutral_waterfall_result_has_exactly_the_documented_keys():
    result = render_waterfall_svg([{"label": "s", "value": 1.0}], base=1.0, current=2.0, title="w")
    assert set(result) == {"svg", "base", "current", "steps_sum", "net_change", "diff", "missing_columns"}


def test_neutral_waterfall_svg_is_one_document():
    result = render_waterfall_svg([{"label": "s", "value": 1.0}], base=1.0, current=2.0, title="w")
    assert result["svg"].count("<svg") == 1 and result["svg"].count("</svg>") == 1
    ET.fromstring(result["svg"])


def test_neutral_report_has_only_the_sections_given_plus_checks():
    md = _md([SEC, {"title": "Two", "body_md": "b"}], [UNMATCHED])
    assert re.findall(r"^## (.+)$", md, re.M) == ["One", "Two", "核对"]


def test_neutral_bar_rows_with_equal_values_are_all_drawn():
    rows = [{"label": name, "value": 2.0} for name in ("p", "q", "r")]
    result = render_bar_svg(rows, title="t")
    assert result["row_count"] == 3
    assert {"p", "q", "r"} <= set(_texts(result["svg"]))


def test_neutral_daily_null_value_is_a_gap_not_a_zero():
    rows = [
        {"day": "2026-01-01", "series": "current", "value": 4.0},
        {"day": "2026-01-02", "series": "current", "value": None},
        {"day": "2026-01-03", "series": "current", "value": 6.0},
    ]
    result = render_daily_svg(rows, title="d")
    current_line = re.search(r'<polyline points="([^"]*)" fill="none" stroke="#0072B2"', result["svg"]).group(1)
    assert len(current_line.split()) == 2 and result["point_count"] == 3
