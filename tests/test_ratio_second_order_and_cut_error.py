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

from aib import report, reportpage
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


def _html_tables(html: str) -> list[list[list[str]]]:
    tables = []
    for raw in re.findall(r"<table>(.*?)</table>", html, flags=re.S):
        rows = []
        for tr in re.findall(r"<tr>(.*?)</tr>", raw, flags=re.S):
            cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, flags=re.S)]
            if cells:
                rows.append(cells)
        if rows:
            tables.append(rows)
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


def _visible_html(html: str) -> str:
    html = re.sub(r"<script[\s\S]*?</script>", " ", html)
    html = re.sub(r'<details class="raw">[\s\S]*?</details>', " ", html)
    return re.sub(r"<[^>]+>", " ", html)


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

def test_currency_ratio_second_order_time_table_and_format(ratio_ws):
    s = _run(ratio_ws, "aov", previous=True, dimensions=["channel"])
    assert s["cuts"] and s["cuts"][0]["result"]["operator"] == "second_order_time"
    unit = "currency"
    for lang in ("en", "zh"):
        md = report.render(ratio_ws, s, lang)
        rows = _cut_table(_md_tables(md))
        _ratio_second_order_table_ok(rows, unit=unit)
        html = reportpage.render(ratio_ws, s, lang)
        _ratio_second_order_table_ok(_cut_table(_html_tables(html)), unit=unit)
        conclusion = md.split("## ")[1]
        _assert_unit_format(conclusion, unit)
        top = s["cuts"][0]["result"]["segments"][0]
        shown = _signed(unit, top["total"])
        assert shown in md, f"{lang} markdown missing formatted total {shown}"
        assert report._value_text(s["cuts"][0], unit)(top["change"]) == shown


def test_currency_ratio_second_order_sides_headers_and_format(ratio_ws):
    s = _run(ratio_ws, "aov", compare="channel_ab", dimensions=["region"])
    assert s["cuts"] and s["cuts"][0]["result"]["operator"] == "second_order_sides_rate"
    unit = "currency"
    for lang in ("en", "zh"):
        md = report.render(ratio_ws, s, lang)
        rows = _cut_table(_md_tables(md))
        _ratio_second_order_table_ok(rows, sides=SIDES, unit=unit)
        html = reportpage.render(ratio_ws, s, lang)
        _ratio_second_order_table_ok(_cut_table(_html_tables(html)), sides=SIDES, unit=unit)
        conclusion = md.split("## ")[1]
        _assert_unit_format(conclusion, unit)
        first = s["cuts"][0]["result"]
        assert _signed(unit, first["gap"]) in conclusion
        assert _signed(unit, first["growth_a"]) in conclusion
        assert _signed(unit, first["growth_b"]) in conclusion


# ---------- 2. non-ratio non-currency (unit=count) ----------

def test_count_unit_ratio_second_order_uses_fmt_not_pp(ratio_ws):
    unit = "count"
    s_time = _run(ratio_ws, "orders_per_visit", previous=True, dimensions=["channel"])
    s_sides = _run(ratio_ws, "orders_per_visit", compare="channel_ab", dimensions=["region"])
    assert s_time["cuts"][0]["result"]["operator"] == "second_order_time"
    assert s_sides["cuts"][0]["result"]["operator"] == "second_order_sides_rate"
    for s, sides in ((s_time, None), (s_sides, SIDES)):
        result = s["cuts"][0]["result"]
        by_key = {str(x["key"]): x for x in result["segments"]}
        top = result["segments"][0]
        for lang in ("en", "zh"):
            md = report.render(ratio_ws, s, lang)
            html = reportpage.render(ratio_ws, s, lang)
            vis = _visible_html(html)
            for rows in (_cut_table(_md_tables(md)), _cut_table(_html_tables(html))):
                _ratio_second_order_table_ok(rows, sides=sides, unit=unit)
                for row in rows[1:]:
                    seg = by_key[row[0]]
                    for raw, cell in zip(
                        (seg["structure"], seg["rate"], seg["interaction"], seg["total"]),
                        _segment_delta_cells(row, sides=bool(sides)),
                    ):
                        _assert_nonzero_not_zero_display(raw, cell, unit)
            conclusion = md.split("## ")[1]
            _assert_unit_format(conclusion, unit)
            shown_main = report._delta_text(top["total"], unit)
            _assert_nonzero_not_zero_display(top["total"], shown_main, unit)
            assert shown_main in md, f"{lang} markdown missing main-cause {shown_main}"
            assert shown_main in vis, f"{lang} html missing main-cause {shown_main}"
            assert report._value_text(s["cuts"][0], unit)(top["change"]) == shown_main
            assert "pp" not in report._value_text(s["cuts"][0], unit)(top["change"])
            if sides:
                for raw in (result["growth_a"], result["growth_b"], result["gap"]):
                    shown = report._delta_text(raw, unit)
                    _assert_nonzero_not_zero_display(raw, shown, unit)
                    assert shown in conclusion, f"{lang} gap headline missing {shown} for {raw}"
                    assert shown in vis, f"{lang} html missing gap value {shown}"


# ---------- 3. percentage ratio (orders/visits, unit=ratio) ----------

def test_percentage_ratio_second_order_time_and_sides_use_pp(ratio_ws):
    unit = "ratio"
    s_time = _run(ratio_ws, "conv", previous=True, dimensions=["channel"])
    s_sides = _run(ratio_ws, "conv", compare="channel_ab", dimensions=["region"])
    assert s_time["cuts"][0]["result"]["operator"] == "second_order_time"
    assert s_sides["cuts"][0]["result"]["operator"] == "second_order_sides_rate"
    for s, sides in ((s_time, None), (s_sides, SIDES)):
        for lang in ("en", "zh"):
            md = report.render(ratio_ws, s, lang)
            rows = _cut_table(_md_tables(md))
            _ratio_second_order_table_ok(rows, sides=sides, unit=unit)
            html = reportpage.render(ratio_ws, s, lang)
            _ratio_second_order_table_ok(_cut_table(_html_tables(html)), sides=sides, unit=unit)
            top = s["cuts"][0]["result"]["segments"][0]
            assert report.pp(top["total"]) in md
            assert report._value_text(s["cuts"][0], unit)(top["change"]) == report.pp(top["change"])
        if sides:
            conclusion = report.render(ratio_ws, s, "en").split("## ")[1]
            assert "pp" in conclusion
            assert report.pp(s["cuts"][0]["result"]["gap"]) in conclusion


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


def test_denominator_zero_cut_failed_localized_in_markdown_and_html(tmp_path):
    ws, s = _ws_den_zero_cut(tmp_path)
    assert s["errors"], "expected a cut_failed record"
    assert any(EN_DEN_ZERO in (e.get("error") or "") for e in s["errors"])
    cut_check = next(c for c in s["checks"] if c["check"] == "cut_errors")
    assert cut_check["pass"] is False

    zh_md, en_md = report.render(ws, s, "zh"), report.render(ws, s, "en")
    zh_html, en_html = reportpage.render(ws, s, "zh"), reportpage.render(ws, s, "en")
    zh_vis, en_vis = _visible_html(zh_html), _visible_html(en_html)

    for blob in (zh_md, zh_vis):
        assert ZH_DEN_ZERO in blob
        assert EN_DEN_ZERO not in blob
        assert "total denominator is zero" not in blob
        for leak in LEAK_MARKERS:
            assert leak not in blob
    for blob in (en_md, en_vis):
        assert EN_DEN_ZERO in blob or "denominator is zero" in blob
        assert "Traceback" not in blob
        assert "ValueError" not in blob

    # Named sections: data notes, check details, error lists, page summary.
    assert ZH_DEN_ZERO in zh_md and ("数据说明" in zh_md or "算不出来" in zh_md)
    assert EN_DEN_ZERO in en_md and ("Data note" in en_md or "could not be computed" in en_md)
    assert ZH_DEN_ZERO in zh_vis
    assert (EN_DEN_ZERO in en_vis) or ("denominator is zero" in en_vis)


# ---------- 5. additive currency regression ----------

def test_additive_currency_first_and_second_order_unchanged(ratio_ws):
    first = _run(ratio_ws, "revenue", dimensions=["channel"])
    timed = _run(ratio_ws, "revenue", previous=True, dimensions=["channel"])
    sides = _run(ratio_ws, "revenue", compare="channel_ab", dimensions=["region"])
    assert first["cuts"][0]["result"]["operator"] == "additive"
    assert timed["cuts"][0]["result"]["operator"] == "second_order_time"
    assert sides["cuts"][0]["result"]["operator"] == "second_order_sides"

    md_first = report.render(ratio_ws, first, "en")
    first_table = "\n".join("| " + " | ".join(r) + " |" for r in _cut_table(_md_tables(md_first)))
    assert "pp" not in first_table
    assert "w1" not in first_table and "w2" not in first_table

    md_time = report.render(ratio_ws, timed, "en")
    time_rows = _cut_table(_md_tables(md_time))
    _assert_aligned_filled(time_rows)
    assert time_rows[0][1] == "w1" and time_rows[0][2] == "w2"
    html_time = reportpage.render(ratio_ws, timed, "en")
    html_rows = _cut_table(_html_tables(html_time))
    assert html_rows[0][1] == "w1" and html_rows[0][2] == "w2"

    md_sides = report.render(ratio_ws, sides, "en")
    side_rows = _cut_table(_md_tables(md_sides))
    _assert_aligned_filled(side_rows)
    head = " ".join(side_rows[0])
    assert "a" in head and "b" in head
    assert "w1" not in side_rows[0] and "w2" not in side_rows[0]
    assert "Mix" in side_rows[0] or "mix" in head.lower()


# ---------- 6. percentage ratio still uses pp ----------

def test_percentage_ratio_still_uses_pp(ratio_ws):
    s = _run(ratio_ws, "conv", dimensions=["channel"])
    assert s["cuts"][0]["result"]["operator"] == "divisive"
    md = report.render(ratio_ws, s, "en")
    headline = [ln for ln in md.splitlines() if ln.startswith("**Conversion**")][0]
    assert "pp" in headline
    s2 = _run(ratio_ws, "conv", previous=True, dimensions=["channel"])
    md2 = report.render(ratio_ws, s2, "en")
    rows = _cut_table(_md_tables(md2))
    _assert_aligned_filled(rows)
    table = " ".join(c for row in rows for c in row)
    assert "pp" in table
    assert report._value_text(s2["cuts"][0], "ratio")(s2["cuts"][0]["result"]["segments"][0]["change"]).endswith("pp")


def test_delta_text_tiny_nonzero_never_rounds_to_zero():
    for unit in ("count", "currency"):
        for v in (0.004, -0.004, 0.0005, -0.0005, 0.009, -0.009):
            shown = report._delta_text(v, unit)
            assert shown not in ZERO_DISPLAYS, f"{unit} {v} displayed as {shown}"
            assert shown == report._delta_text(v, unit)
            # a non-zero tiny value must keep a non-zero digit
            assert any(ch in "123456789" for ch in shown), shown


def test_ordinary_count_metric_still_formats_as_integers(ratio_ws):
    for metric in ("orders", "visits"):
        s = _run(ratio_ws, metric, dimensions=["channel"])
        assert s["cuts"][0]["result"]["operator"] == "additive"
        for lang in ("en", "zh"):
            md = report.render(ratio_ws, s, lang)
            rows = _cut_table(_md_tables(md))
            _assert_aligned_filled(rows)
            for row in rows[1:]:
                for cell in row[1:4]:
                    assert "." not in cell, f"{metric} {lang} count cell not integer: {cell}"
                    assert cell.replace(",", "").replace("+", "").replace("−", "").replace("-", "").isdigit()
            html_rows = _cut_table(_html_tables(reportpage.render(ratio_ws, s, lang)))
            for row in html_rows[1:]:
                for cell in row[1:4]:
                    assert "." not in cell, f"{metric} {lang} html count cell not integer: {cell}"


# ---------- 7. normal ratio cut does not show denominator-zero text ----------

def test_normal_ratio_cut_does_not_show_denominator_zero_error(ratio_ws):
    s = _run(ratio_ws, "aov", dimensions=["channel"])
    assert s["cuts"] and not s.get("errors")
    zh, en = report.render(ratio_ws, s, "zh"), report.render(ratio_ws, s, "en")
    zh_html = _visible_html(reportpage.render(ratio_ws, s, "zh"))
    en_html = _visible_html(reportpage.render(ratio_ws, s, "en"))
    for blob in (zh, en, zh_html, en_html):
        assert ZH_DEN_ZERO not in blob
        assert EN_DEN_ZERO not in blob
        assert "total denominator is zero" not in blob
        assert "某一期的分母合计为 0" not in blob
