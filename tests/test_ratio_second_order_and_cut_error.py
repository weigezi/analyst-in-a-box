"""P5 display: ratio second-order tables, unit formatting, and denominator-zero cut errors.

Neutral fictional shop data only (order_date, channel, region, orders, revenue, visits).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import report
from aib.explain import World
from aib.run import run
from aib.workspace import Workspace

sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402

WEEK = ["2026-10-19", "2026-10-25"]
SIDES = ("a", "b")
EN_DEN_ZERO = "total denominator is zero in one period; the rate is undefined"
ZH_DEN_ZERO = "某一期的分母合计为 0，比率没有定义"
LEAK_MARKERS = ("ValueError", "Traceback", "Exception")


def _orders_with_visits(seed=7) -> pd.DataFrame:
    df = synth.orders(seed=seed, per_day=40, start="2025-06-01", end="2026-10-25")
    df["visits"] = 10.0
    df.loc[df["order_date"] >= WEEK[0], "visits"] = 8.0
    df.loc[(df["order_date"] >= WEEK[0]) & (df["channel"] == "a"), "revenue"] *= 1.25
    df.loc[(df["order_date"] >= WEEK[0]) & (df["region"] == "x"), "visits"] = 6.0
    return df


def _write_ratio_ws(root: Path, df: pd.DataFrame) -> Path:
    root = synth.workspace(root, df, dims=["channel", "region"])
    # Persist visits on the already-written csv (synth.workspace writes df as given).
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    dims = ["channel", "region"]
    model["measures"]["visits_m"] = {
        "source": "orders", "agg": "sum", "column": "visits", "date": "order_date", "dimensions": dims,
    }
    model["metrics"]["visits"] = {"label": "Visits", "measure": "visits_m", "unit": "count"}
    model["metrics"]["aov"] = {
        "label": "AOV", "kind": "ratio", "numerator": "revenue", "denominator": "orders", "unit": "currency",
    }
    model["metrics"]["conv"] = {
        "label": "Conversion", "kind": "ratio", "numerator": "orders", "denominator": "visits", "unit": "ratio",
    }
    model["metrics"]["orders_per_visit"] = {
        "label": "Orders per visit", "kind": "ratio", "numerator": "orders", "denominator": "visits",
        "unit": "count",
    }
    model["comparisons"] = [{
        "id": "channel_ab", "dimension": "channel", "sides": list(SIDES), "segment_by": "region",
    }]
    (root / "model.yaml").write_text(yaml.safe_dump(model, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return root


@pytest.fixture
def ratio_ws(tmp_path):
    df = _orders_with_visits()
    return Workspace(_write_ratio_ws(tmp_path / "ws", df))


def _run(ws, metric, **cfg):
    return run(ws, {"metric": metric, "current": WEEK, "base": "yoy", **cfg}, write=False)


def _md_tables(text: str) -> list[list[list[str]]]:
    tables, i, lines = [], 0, text.splitlines()
    while i < len(lines):
        if lines[i].startswith("|"):
            block = []
            while i < len(lines) and lines[i].startswith("|"):
                block.append(lines[i])
                i += 1
            rows = []
            for ln in block:
                body = ln.strip().strip("|")
                if re.fullmatch(r"[\s:\-|]+", body):
                    continue
                rows.append([c.strip() for c in ln.strip().strip("|").split("|")])
            if rows:
                tables.append(rows)
        else:
            i += 1
    return tables


def _cut_table(tables: list[list[list[str]]]) -> list[list[str]]:
    for rows in tables:
        head = [c.lower() for c in rows[0]]
        joined = " ".join(head)
        if any(k in joined for k in ("segment", "分组", "w1", "structure", "结构", "mix", "结构差异")):
            return rows
    raise AssertionError(f"no breakdown table in {tables[:2]!r}")


def _assert_aligned_filled(rows: list[list[str]]) -> None:
    head = rows[0]
    assert head, "empty header"
    for i, row in enumerate(rows):
        assert len(row) == len(head), f"row {i} has {len(row)} cells, header has {len(head)}: {row!r} vs {head!r}"
        assert all(cell != "" for cell in row), f"empty cell in row {i}: {row!r}"


def _header_has(head: list[str], *needles: str) -> bool:
    blob = " ".join(head).lower()
    return all(n.lower() in blob for n in needles)


ZERO_DISPLAYS = {"+0", "−0", "-0", "+0.00", "−0.00", "-0.00", "0", "0.00"}


def _signed(unit: str, value: float) -> str:
    if unit == "ratio":
        return report.pp(value)
    return report._delta_text(value, unit)


def _assert_nonzero_not_zero_display(raw, shown: str, unit: str) -> None:
    if raw is None or raw == 0:
        return
    assert shown not in ZERO_DISPLAYS, f"non-zero {raw!r} displayed as {shown!r}"
    assert shown == report._delta_text(raw, unit), f"{raw!r} rendered {shown!r}, expected {report._delta_text(raw, unit)!r}"


def _segment_delta_cells(row: list[str], *, sides: bool) -> list[str]:
    # time: segment, structure, rate, interaction, change, share
    # sides: segment, structure, rate, interaction, a−b, share
    return row[1:5]


def _assert_unit_format(text: str, unit: str) -> None:
    if unit == "ratio":
        assert "pp" in text, f"unit=ratio display should use pp:\n{text[:500]}"
    else:
        assert "pp" not in text, f"unit={unit} display must not use pp:\n{text[:800]}"


def _ratio_second_order_table_ok(rows, *, sides=None, unit: str) -> None:
    _assert_aligned_filled(rows)
    head = rows[0]
    assert _header_has(head, "structure") or _header_has(head, "结构"), head
    assert _header_has(head, "rate") or _header_has(head, "指标"), head
    assert _header_has(head, "interaction") or _header_has(head, "交叉"), head
    assert not any(h.lower() in ("w1", "w2") for h in head), head
    if sides:
        for side in sides:
            assert any(side == cell or cell.startswith(f"{side} ") or f" {side}" in f" {cell}" for cell in head), (
                f"side name {side!r} missing from headers {head!r}"
            )
    body = " ".join(c for row in rows[1:] for c in row)
    _assert_unit_format(body, unit)


# ---------- 1. currency ratio (revenue/orders) ----------





# ---------- 2. non-ratio non-currency (unit=count) ----------



# ---------- 3. percentage ratio (orders/visits, unit=ratio) ----------



# ---------- 4. denominator-zero cut_failed localization ----------

def _ws_den_zero_cut(tmp_path) -> tuple[Workspace, dict]:
    df = synth.orders(seed=41, per_day=40, start="2025-06-01", end="2026-10-25")
    df["visits"] = 10.0
    df["cohort"] = None
    df.loc[df["order_date"] >= WEEK[0], "cohort"] = df.loc[df["order_date"] >= WEEK[0], "channel"]
    root = synth.workspace(tmp_path / "ws_cut", df, dims=["channel", "cohort"])
    ws = Workspace(root)
    s = run(ws, {"metric": "aov", "current": WEEK, "base": "yoy", "mode": "fixed",
                 "dimensions": ["cohort"]}, write=False)
    return ws, s




# ---------- 5. additive currency regression ----------



# ---------- 6. percentage ratio still uses pp ----------







# ---------- 7. normal ratio cut does not show denominator-zero text ----------


# ---------- display-only replacements ----------
# report.render and _delta_text are gone: the AI writes the table cells and the scripts only lay them out.
# What is left to check is (a) the layout keeps tables aligned and cells untouched, and (b) the kept
# number helpers fmt / pp format each unit as before. Numbers here are invented.

import reporttext_support as rs  # noqa: E402

SECOND_ORDER_HEAD = ["segment", "structure", "rate", "interaction", "change", "share"]


def _only_table(md: str) -> list[list[str]]:
    lines = rs.table_lines(md)
    return [rs.cells(ln) for ln in lines if not re.fullmatch(r"\|(---\|)+", ln)]


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_second_order_time_table_is_aligned_and_cells_are_printed_as_given(tmp_path, lang):
    rows = [[name, f"+{i}.20", f"−0.{i}0", "+0.05", f"+{i}.95", f"{10 * i}.0%"] for i, name in enumerate("abcde", 1)]  # five rows: none may be dropped
    blocks = rs.blocks("T", [rs.section("S", "x", [rs.table(SECOND_ORDER_HEAD, rows)])])
    md = rs.draw(tmp_path, **{lang: blocks})["md"][lang]
    table = _only_table(md)
    assert table == [SECOND_ORDER_HEAD] + rows
    assert all(len(r) == len(SECOND_ORDER_HEAD) and all(c != "" for c in r) for r in table)


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_second_order_sides_table_headers_are_printed_as_given(tmp_path, lang):
    head = ["segment", "structure gap", "rate gap", "interaction", "a−b", "share"]
    blocks = rs.blocks("T", [rs.section("S", "x", [rs.table(head, [["x", "+1.00", "+2.00", "0.00", "+3.00", "100.0%"]])])])
    md = rs.draw(tmp_path, **{lang: blocks})["md"][lang]
    assert "| " + " | ".join(head) + " |" in md.splitlines()
    assert "a−b" in md and "a-b" not in md  # the real minus sign is kept


@pytest.mark.parametrize("value, text", [(1234.4, "+1,234"), (-2.6, "−3"), (0.6, "+1"), (-1234567.0, "−1,234,567")])
def test_count_values_format_as_signed_integers_and_never_as_pp(value, text):
    shown = report.fmt(value, "count", signed=True)
    assert shown == text
    assert "pp" not in shown and "." not in shown


@pytest.mark.parametrize("value, text", [(0.0123, "+1.2pp"), (-0.0456, "−4.6pp"), (0.0, "+0.0pp")])
def test_percentage_ratio_gaps_are_shown_in_pp_with_a_real_minus(value, text):
    assert report.pp(value) == text
    assert report.fmt(value, "ratio", signed=True).endswith("%") and "pp" not in report.fmt(value, "ratio", signed=True)
    assert report.pp(None) == "—"


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_pp_and_percent_cells_are_not_rewritten_by_layout(tmp_path, lang):
    blocks = rs.blocks("T", [rs.section("S", "**Conversion** −1.2pp, share 40.0%", [rs.table(["segment", "gap", "share"], [["a", "+1.2pp", "40.0%"]])])])
    md = rs.draw(tmp_path, **{lang: blocks})["md"][lang]
    assert "**Conversion** −1.2pp, share 40.0%" in md and "| a | +1.2pp | 40.0% |" in md.splitlines()


def test_denominator_zero_note_stays_in_its_own_language_and_layout_adds_no_error_text(tmp_path):
    zh_note, en_note = "某一期的分母合计为 0，比率没有定义", "total denominator is zero in one period; the rate is undefined"
    zh, en = rs.blocks("某店", [rs.section("数据说明", zh_note)]), rs.blocks("Shop", [rs.section("Data note", en_note)])
    out = rs.draw(tmp_path, zh=zh, en=en)
    # whole file equals the input: nothing else is added, in any wording
    assert out["md"]["zh"].split("\n") == rs.expected_md(zh, "zh")
    assert out["md"]["en"].split("\n") == rs.expected_md(en, "en")
    assert en_note not in out["md"]["zh"] and zh_note not in out["md"]["en"]
    # the page too: the whole visible page equals the input (any added sentence, any wording), and no error text
    rs.assert_page_is_exactly(out["html"]["zh"], zh, "zh")
    rs.assert_page_is_exactly(out["html"]["en"], en, "en")
    _assert_no_leaks([*out["md"].values(), *out["html"].values()])


def _assert_no_leaks(texts):
    for text in texts:
        for leak in LEAK_MARKERS:
            assert leak not in text, leak


@pytest.mark.parametrize("lang", ["zh", "en"])
@pytest.mark.parametrize("injected", ["<p>Traceback (most recent call last): ValueError</p>",
                                      "<p>分母在某一期合计为零，所以比率算不出来。 The denominator adds up to zero in one period.</p>"])
def test_text_added_only_to_the_page_is_caught_on_the_denominator_note(tmp_path, monkeypatch, lang, injected):
    # Counterexample: the Markdown stays right and only the page layout adds text (an error trace, or the same
    # denominator sentence in other words). The page checks must fail.
    note = "某一期的分母合计为 0，比率没有定义" if lang == "zh" else "total denominator is zero in one period; the rate is undefined"
    blocks = rs.blocks("某店" if lang == "zh" else "Shop", [rs.section("数据说明" if lang == "zh" else "Data note", note)])
    rs.page_only_edit(monkeypatch, lambda page: page.replace("</section>", injected + "</section>", 1))
    out = rs.draw(tmp_path, **{lang: blocks})
    assert out["md"][lang].split("\n") == rs.expected_md(blocks, lang)  # the Markdown is fine
    with pytest.raises(AssertionError):
        rs.assert_page_is_exactly(out["html"][lang], blocks, lang)
    if "Traceback" in injected:
        with pytest.raises(AssertionError):
            _assert_no_leaks([out["html"][lang]])


@pytest.mark.parametrize("value, signed, text", [(12.5, True, "+12.50"), (-3.2, True, "−3.20"), (2500.0, True, "+2,500"),
                                                  (999.99, False, "999.99"), (-12500.0, False, "−12,500")])
def test_currency_values_use_two_decimals_below_a_thousand_and_none_above(value, signed, text):
    assert report.fmt(value, "currency", signed=signed) == text


@pytest.mark.parametrize("value", [0.0, 7.0, 12.4, -12.6, 999.5, 1000.0, 1234567.8, -0.6])
def test_ordinary_count_values_never_show_decimals(value):
    shown = report.fmt(value, "count")
    assert "." not in shown
    assert shown.replace(",", "").replace("−", "").replace("+", "").isdigit()


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_layout_adds_no_denominator_zero_sentence_when_the_blocks_have_none(tmp_path, lang):
    # Equality with the input, line by line: a denominator sentence in any wording, with or without a heading,
    # in a new section or inside the last section, is an extra line or a changed body and fails.
    blocks = rs.blocks("T", [rs.section("S", "Conversion rose.", [rs.table(["segment", "change"], [["a", "+1"]])]),
                             rs.section("Last", "Nothing else to say.")])
    out = rs.draw(tmp_path, **{lang: blocks})
    assert out["md"][lang].split("\n") == rs.expected_md(blocks, lang)
    for banned in (ZH_DEN_ZERO, EN_DEN_ZERO):
        assert banned not in out["html"][lang]
    rs.assert_page_is_exactly(out["html"][lang], blocks, lang)  # the page equals the input too, in any wording


# ---------- tiny non-zero values never show as zero (successor of the removed _delta_text test) ----------
# Format correctness, not a judgement: a value that rounds to zero at the shown precision is written as
# "less than one smallest unit", with its real sign. A true zero still shows as zero. Values are invented.

TINY_CASES = [
    # unit, value, signed text, unsigned text
    ("count", 0.004, "+<1", "<1"),
    ("count", -0.004, "−<1", "−<1"),
    ("count", 0.5, "+<1", "<1"),      # 0.5 rounds to 0 at whole numbers
    ("currency", 0.004, "+<0.01", "<0.01"),
    ("currency", -0.004, "−<0.01", "−<0.01"),
    ("currency", 0.0049, "+<0.01", "<0.01"),
    ("ratio", 0.00004, "+<0.01%", "<0.01%"),
    ("ratio", -0.00004, "−<0.01%", "−<0.01%"),
]


@pytest.mark.parametrize("unit, value, signed_text, plain_text", TINY_CASES)
def test_tiny_nonzero_values_are_written_as_less_than_one_unit(unit, value, signed_text, plain_text):
    assert report.fmt(value, unit, signed=True) == signed_text
    assert report.fmt(value, unit) == plain_text


@pytest.mark.parametrize("unit, signed_text, plain_text", [("count", "+0", "0"), ("currency", "+0.00", "0.00"), ("ratio", "+0.00%", "0.00%")])
@pytest.mark.parametrize("zero", [0, 0.0])
def test_a_true_zero_still_shows_as_zero(unit, signed_text, plain_text, zero):
    # Already green before the change: the guard against the new rule swallowing a real zero.
    assert report.fmt(zero, unit, signed=True) == signed_text
    assert report.fmt(zero, unit) == plain_text


@pytest.mark.parametrize("unit, value", [(u, v) for u, v, _s, _p in TINY_CASES])
def test_tiny_values_keep_their_sign_and_never_look_like_zero(unit, value):
    shown = report.fmt(value, unit, signed=True)
    assert shown[0] == ("+" if value > 0 else "−") and "-" not in shown
    assert "<" in shown and not re.fullmatch(r"[+−]?[0.,]+%?", shown)


@pytest.mark.parametrize("unit, signed_text, plain_text", [("count", "+0", "0"), ("currency", "+0.00", "0.00"), ("ratio", "+0.00%", "0.00%")])
def test_negative_zero_is_shown_as_plain_zero_without_a_minus(unit, signed_text, plain_text):
    assert report.fmt(-0.0, unit, signed=True) == signed_text
    assert report.fmt(-0.0, unit) == plain_text
    assert report.pp(-0.0) == "+0.0pp" and report.pct(-0.0) == "+0.0%"


def test_tiny_percent_and_pp_follow_their_own_precision():
    assert report.pct(0.0004) == "+<0.1%" and report.pct(-0.0004) == "−<0.1%" and report.pct(0.0004, signed=False) == "<0.1%"
    assert report.pp(0.0004) == "+<0.1pp" and report.pp(-0.0004) == "−<0.1pp"
    assert report.pct(0.0) == "+0.0%" and report.pp(0.0) == "+0.0pp"
    assert report.pct(0.0006) == "+0.1%" and report.pp(0.0006) == "+0.1pp"  # at the precision: still a number


@pytest.mark.parametrize("unit, value, text", [("count", 0.004, "+<1"), ("count", -0.004, "−<1"), ("count", 0, "+0"),
                                               ("currency", 0.004, "+<0.01"), ("currency", -0.004, "−<0.01"), ("currency", 0, "+0.00")])
def test_zh_and_en_reports_show_the_same_cell(tmp_path, unit, value, text):
    cell = report.fmt(value, unit, signed=True)
    blocks = lambda title: rs.blocks(title, [rs.section("S", "x", [rs.table(["segment", "change"], [["a", cell]])])])  # noqa: E731
    out = rs.draw(tmp_path, zh=blocks("某店"), en=blocks("Shop"))
    assert cell == text
    for lang in ("zh", "en"):
        assert "| a | " + text + " |" in out["md"][lang].splitlines()


def test_chart_labels_use_the_same_rule():
    svg = report.render_waterfall_svg([{"label": "a", "value": 0.004}, {"label": "b", "value": -0.004}],
                                      base=100.0, current=100.0, title="T", unit="currency", lang="en")
    text = svg["svg"] if isinstance(svg, dict) else svg
    assert "+&lt;0.01" in text and "−&lt;0.01" in text and "+0.00" not in text


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_every_row_of_a_long_table_reaches_the_md_and_the_page(tmp_path, lang):
    rows = [[f"p{i}", f"{i}0%"] for i in range(1, 9)]
    blocks = rs.blocks("T", [rs.section("S", "Eight columns.", [rs.table(["column", "share"], rows)])])
    out = rs.draw(tmp_path, **{lang: blocks})
    assert out["md"][lang].split("\n") == rs.expected_md(blocks, lang)
    assert out["html"][lang].count("<tr>") == 1 + len(rows)  # header row plus every data row on the page


@pytest.mark.parametrize("value, signed_text, plain_text", [(-0.5, "−<1", "−<1"), (-0.4, "−<1", "−<1"), (0.4, "+<1", "<1"), (0.5, "+<1", "<1")])
def test_count_values_that_round_to_zero_are_pinned_at_the_edges(value, signed_text, plain_text):
    assert report.fmt(value, "count", signed=True) == signed_text
    assert report.fmt(value, "count") == plain_text


@pytest.mark.parametrize("value, signed_text, plain_text", [(0.005, "+0.01", "0.01"), (-0.005, "−0.01", "−0.01")])
def test_a_half_cent_is_a_number_not_the_tiny_form(value, signed_text, plain_text):
    # 0.005 rounds to 0.01 at two decimals, so it is not "less than a cent"
    assert report.fmt(value, "currency", signed=True) == signed_text
    assert report.fmt(value, "currency") == plain_text


def test_bar_chart_labels_use_the_same_tiny_value_rule():
    svg = report.render_bar_svg([{"label": "a", "value": 0.004}, {"label": "b", "value": -0.004}, {"label": "c", "value": 5.0}],
                                title="T", lang="en")["svg"]
    assert ">+&lt;0.01<" in svg and ">−&lt;0.01<" in svg and ">+5.00<" in svg
    assert ">+0.00<" not in svg and ">−0.00<" not in svg and ">0.00<" not in svg


def test_daily_chart_labels_use_the_same_tiny_value_rule():
    rows = [{"day": "2026-10-19", "series": "current", "value": 100.004}, {"day": "2026-10-19", "series": "base", "value": 100.0},
            {"day": "2026-10-20", "series": "current", "value": 100.0}, {"day": "2026-10-20", "series": "base", "value": 100.004}]
    svg = report.render_daily_svg(rows, title="T", unit="currency", lang="en")["svg"]
    assert ">+&lt;0.01<" in svg and ">−&lt;0.01<" in svg
    assert ">+0.00<" not in svg and ">−0.00<" not in svg
