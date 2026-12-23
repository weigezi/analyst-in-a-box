"""Card 7: check evidence uses card 2's field names: check, got, want, gap, closed.

Fictional rows only. Extra keys are printed as key=value in the order given. NaN is
printed as NaN. Old names (check_name, expected, actual, diff, matched) are not read.
"""

from __future__ import annotations

import pytest

from aib.report import render_report_md

SEC = {"title": "One", "body_md": "Body."}
OPEN = {"check": "main-chart", "got": 120.0, "want": 125.0, "gap": -5.0, "closed": False}
CLOSED = {
    "check": "segments-add-up", "got": 300.0, "want": 300.0, "gap": 0.0, "closed": True,
    "sum_base": 280.0, "gap_base": 0.0, "closed_base": True,
}
REQUIRED = ("check", "got", "want", "gap", "closed")


def _lines(checks, lang="zh"):
    result = render_report_md([SEC], title="T", checks=checks, lang=lang)
    assert result["missing_columns"] == [], result
    return [line for line in result["markdown"].splitlines() if line.startswith("- ")]


@pytest.mark.parametrize("field", REQUIRED)
def test_check_missing_one_required_field_returns_only_that_name(field):
    row = {k: v for k, v in OPEN.items() if k != field}
    result = render_report_md([SEC], title="T", checks=[row])
    assert result == {"missing_columns": [field]}


def test_check_old_field_names_are_not_read():
    old = {"check_name": "main-chart", "expected": 125.0, "actual": 120.0, "diff": -5.0, "matched": False}
    result = render_report_md([SEC], title="T", checks=[old])
    assert result == {"missing_columns": list(REQUIRED)}


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_check_line_prints_the_four_fields_as_given(lang):
    assert _lines([OPEN], lang) == ["- main-chart: got=120.0; want=125.0; gap=-5.0; closed=False"]


def test_check_optional_fields_print_as_key_value_after_the_four():
    assert _lines([CLOSED]) == [
        "- segments-add-up: got=300.0; want=300.0; gap=0.0; closed=True; "
        "sum_base=280.0; gap_base=0.0; closed_base=True"
    ]


def test_check_optional_fields_keep_the_given_order_and_are_not_sorted():
    row = dict(OPEN, zz_first=1.0, aa_second=2.0, mm_third=3.0)
    line = _lines([row])[0]
    assert line.endswith("closed=False; zz_first=1.0; aa_second=2.0; mm_third=3.0")


def test_check_optional_list_value_prints_as_given():
    line = _lines([dict(OPEN, labels=["a", "b"])])[0]
    assert line.endswith("closed=False; labels=['a', 'b']")


def test_check_nan_is_written_as_nan_not_zero():
    nan = float("nan")
    line = _lines([dict(OPEN, got=nan, gap=nan)])[0]
    assert line == "- main-chart: got=NaN; want=125.0; gap=NaN; closed=False"
    assert "got=0" not in line and "gap=0" not in line


def test_check_nan_in_an_optional_field_is_written_as_nan():
    line = _lines([dict(CLOSED, sum_base=float("nan"))])[0]
    assert "sum_base=NaN" in line


def test_check_lines_do_not_use_the_old_labels():
    line = _lines([OPEN, CLOSED])[0]
    for old in ("期望值", "实算值", "差值", "是否对上", "expected", "actual", "diff=", "matched"):
        assert old not in line


def test_check_two_rows_keep_their_order_and_both_print():
    lines = _lines([CLOSED, OPEN])
    assert [line.split(":")[0] for line in lines] == ["- segments-add-up", "- main-chart"]
