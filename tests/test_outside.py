"""Display of an outside-the-network section: blocks are laid out as given. Fictional data only.

The scripts no longer decide what is "outside the network" or what the headline says; report.py only lays out
the sections the AI wrote. These tests check that layout: order, placement, and wording pass through untouched.
"""

from __future__ import annotations

import pytest

from aib.report import render_report_md

HEAD = {"en": "Checked outside the network", "zh": "网络外核对"}
CONCL = {"en": "Conclusion", "zh": "结论"}
NOTE = {
    "en": "No cut-eligible single column sat outside the network.",
    "zh": "网络里没有漏到外面的、可以单列切开的列。",
}


def _section(md: str, title: str) -> str:
    """Body of one H2, from its heading line through the line before the next H2."""
    out, on = [], False
    for line in md.splitlines():
        if line.startswith("## "):
            if on:
                break
            on = line == f"## {title}"
        if on:
            out.append(line)
    return "\n".join(out)


def _md(sections, lang):
    result = render_report_md(sections, title="Fictional shop", lang=lang)
    assert result["missing_columns"] == [], result
    return result["markdown"]


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_outside_section_stays_after_and_apart_from_the_conclusion(lang):
    md = _md([
        {"title": CONCL[lang], "body_md": "Total up 30."},
        {"title": HEAD[lang], "body_md": "Column payment_method.",
         "tables": [{"headers": ["value", "share"], "rows": [["ZZPAY", "70%"]]}]},
    ], lang)
    assert "ZZPAY" in md
    assert "ZZPAY" not in _section(md, CONCL[lang])
    assert md.index(f"## {CONCL[lang]}") < md.index(f"## {HEAD[lang]}")


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_empty_table_still_prints_heading_note_and_header_row(lang):
    md = _md([{"title": HEAD[lang], "body_md": NOTE[lang], "tables": [{"headers": ["column", "share"], "rows": []}]}], lang)
    body = _section(md, HEAD[lang])
    assert NOTE[lang] in body
    assert "| column | share |" in body
    assert body.count("|") == 6  # header and separator only, no data rows


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_error_note_text_is_printed_verbatim_only_where_it_was_given(lang):
    note = {"en": "The scan did not finish. The run continued.", "zh": "核对没有完成。这次继续往下走了。"}[lang]
    md = _md([
        {"title": CONCL[lang], "body_md": "Total up 30."},
        {"title": HEAD[lang], "body_md": f"{note} (scan blew up)"},
    ], lang)
    assert f"{note} (scan blew up)" in _section(md, HEAD[lang])
    assert "scan blew up" not in _section(md, CONCL[lang])


def test_checked_and_skipped_rows_are_printed_in_the_given_order():
    rows = [["payment_method", "checked"], ["device", "skipped"], ["region", "checked"]]
    md = _md([{"title": HEAD["en"], "body_md": "Two of three were cut.", "tables": [{"headers": ["column", "state"], "rows": rows}]}], "en")
    shown = [ln for ln in md.splitlines() if ln.startswith("| ") and "column" not in ln]
    assert shown == ["| payment_method | checked |", "| device | skipped |", "| region | checked |"]


@pytest.mark.parametrize("order", [["p1", "p2", "p3"], ["p3", "p1", "p2"]])
def test_rows_are_not_re_sorted_by_share(order):
    share = {"p1": "50%", "p2": "30%", "p3": "10%"}
    rows = [[name, share[name]] for name in order]
    md = _md([{"title": HEAD["en"], "body_md": "Top three.", "tables": [{"headers": ["column", "share"], "rows": rows}]}], "en")
    shown = [ln.split(" | ")[0].lstrip("| ") for ln in md.splitlines() if ln.startswith("| p")]
    assert shown == order


@pytest.mark.parametrize("lang", ["en", "zh"])
@pytest.mark.parametrize("direction", ["ascending", "descending"])
def test_every_row_of_an_eight_row_table_is_printed(direction, lang):
    # eight rows: a layout that keeps only the first 3, 4 or 5 rows is caught
    names = [f"p{i}" for i in range(1, 9)]
    order = names if direction == "ascending" else names[::-1]
    rows = [[name, f"{i + 1}0%"] for i, name in enumerate(order)]
    md = _md([{"title": HEAD[lang], "body_md": "Eight columns.", "tables": [{"headers": ["column", "share"], "rows": rows}]}], lang)
    shown = [ln for ln in md.splitlines() if ln.startswith("| p")]
    assert shown == [f"| {a} | {b} |" for a, b in rows]
