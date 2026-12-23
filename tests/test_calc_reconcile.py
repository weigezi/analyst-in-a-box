"""Reconcile command: aib calc reconcile (numbers only, no matched / not matched verdict).

Given period rows it computes the comparison, sets it against a target the caller states and returns raw numbers.
Tolerance is the caller's; without one only the gap is given. Format errors: one Chinese sentence, exit 2.
All output names live in calc.RECONCILE_FIELDS (one place).
"""

from __future__ import annotations

import csv
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from aib import calc
from aib.calc import CalcFormatError

TOP_KEYS = {
    "computed_basis", "base", "current", "computed", "target", "gap", "relative_gap",
    "tolerance", "tolerance_kind", "within_tolerance", "undefined_reasons", "rows_used",
}
ROW_KEYS = {
    "row", "label", "base", "current", "computed", "target", "gap", "relative_gap", "within_tolerance",
    "undefined_reasons",
}

ROWS = [
    {"基期": 100.0, "当期": 120.0},
    {"基期": 200.0, "当期": 260.0},
]  # base 300, current 380


def _cli(argv):
    from aib import cli

    out, err = io.StringIO(), io.StringIO()
    try:
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(list(argv))
    except SystemExit as e:  # argparse exits itself
        code = e.code
    return code, out.getvalue(), err.getvalue()


def _reconcile(*args, **kwargs):
    fn = getattr(calc, "reconcile", None)
    assert fn is not None, "calc.reconcile 还不存在"
    return fn(*args, **kwargs)


def _write_csv(path: Path, headers, rows, encoding="utf-8"):
    with path.open("w", encoding=encoding, newline="") as f:
        w = csv.DictWriter(f, fieldnames=headers)
        w.writeheader()
        for r in rows:
            w.writerow(r)
    return path


def _msg(fn):
    with pytest.raises(CalcFormatError) as ei:
        fn()
    return ei.value.message


# ---------- 1. aggregate: raw numbers ----------

def test_yoy_rate_raw_numbers_and_gap_sign():
    out = _reconcile(ROWS, basis="yoy_rate", target=0.25)
    assert set(out) == TOP_KEYS
    assert out["computed_basis"] == "yoy_rate"
    assert out["base"] == 300.0
    assert out["current"] == 380.0
    assert out["computed"] == (380.0 - 300.0) / 300.0  # no rounding
    assert out["target"] == 0.25
    assert out["gap"] == out["computed"] - 0.25  # computed minus target
    assert out["relative_gap"] == out["gap"] / 0.25
    assert out["rows_used"] == 2


def test_yoy_diff_computed_is_current_minus_base():
    out = _reconcile(ROWS, basis="yoy_diff", target=79.5)
    assert out["computed_basis"] == "yoy_diff"
    assert out["computed"] == 80.0
    assert out["gap"] == 0.5
    assert out["relative_gap"] == 0.5 / 79.5


def test_period_over_period_labels_are_echoed_with_same_arithmetic():
    a = _reconcile(ROWS, basis="pop_diff", target=80.0)
    b = _reconcile(ROWS, basis="pop_rate", target=0.25)
    assert (a["computed_basis"], a["computed"]) == ("pop_diff", 80.0)
    assert (b["computed_basis"], b["computed"]) == ("pop_rate", 80.0 / 300.0)


def test_negative_target_gap_over_target_keeps_sign_rule():
    out = _reconcile(ROWS, basis="yoy_diff", target=-20.0)
    assert out["gap"] == 100.0
    assert out["relative_gap"] == 100.0 / -20.0


# ---------- 2. tolerance: caller's, arithmetic only ----------

def test_no_tolerance_gives_gap_only_and_no_verdict():
    out = _reconcile(ROWS, basis="yoy_diff", target=79.5)
    assert out["tolerance"] is None
    assert out["tolerance_kind"] is None
    assert out["within_tolerance"] is None
    text = json.dumps(out, ensure_ascii=False).lower()
    for bad in ("matched", "not_matched", "匹配", "对上", "一致"):
        assert bad not in text


def test_absolute_tolerance_inclusive_boundary():
    on = _reconcile(ROWS, basis="yoy_diff", target=79.5, tolerance_abs=0.5)
    off = _reconcile(ROWS, basis="yoy_diff", target=79.5, tolerance_abs=0.25)
    assert (on["tolerance"], on["tolerance_kind"], on["within_tolerance"]) == (0.5, "absolute", True)
    assert (off["tolerance"], off["tolerance_kind"], off["within_tolerance"]) == (0.25, "absolute", False)


def test_relative_tolerance_compares_abs_relative_gap():
    big = _reconcile(ROWS, basis="yoy_diff", target=79.5, tolerance_rel=0.01)
    small = _reconcile(ROWS, basis="yoy_diff", target=79.5, tolerance_rel=0.005)
    assert (big["tolerance"], big["tolerance_kind"], big["within_tolerance"]) == (0.01, "relative_gap", True)
    assert small["within_tolerance"] is False


def test_negative_gap_uses_absolute_value_for_tolerance():
    out = _reconcile(ROWS, basis="yoy_diff", target=80.5, tolerance_abs=0.4)
    assert out["gap"] == -0.5
    assert out["within_tolerance"] is False


def test_exit_code_stays_zero_when_far_off(tmp_path):
    f = _write_csv(tmp_path / "a.csv", ["基期", "当期"], ROWS)
    code, out, err = _cli(["calc", "reconcile", "--input", str(f), "--basis", "yoy_rate", "--target", "9",
                           "--tolerance-abs", "0.001"])
    assert (code, err) == (0, "")
    assert json.loads(out)["within_tolerance"] is False


# ---------- 3. undefined values say why ----------

def test_zero_base_makes_rate_undefined_with_reason():
    out = _reconcile([{"基期": 0.0, "当期": 5.0}], basis="yoy_rate", target=0.1, tolerance_abs=0.01)
    assert out["base"] == 0.0 and out["current"] == 5.0
    assert out["computed"] is None
    assert out["gap"] is None and out["relative_gap"] is None
    assert out["within_tolerance"] is None
    r = out["undefined_reasons"]
    assert r["computed"] == "基期为 0，变化率没有值"
    assert r["gap"] == "算出值没有值，差没有值"
    assert r["relative_gap"] == "算出值没有值，相对差没有值"
    assert r["within_tolerance"] == "差没有值，无法和容差比较"


def test_zero_base_diff_is_still_defined():
    out = _reconcile([{"基期": 0.0, "当期": 5.0}], basis="yoy_diff", target=4.0)
    assert out["computed"] == 5.0 and out["gap"] == 1.0
    assert out["undefined_reasons"] == {}


def test_zero_target_makes_relative_gap_undefined_gap_still_given():
    out = _reconcile(ROWS, basis="yoy_diff", target=0.0, tolerance_rel=0.1)
    assert out["gap"] == 80.0
    assert out["relative_gap"] is None
    assert out["within_tolerance"] is None
    assert out["undefined_reasons"]["relative_gap"] == "目标值为 0，相对差没有值"
    assert out["undefined_reasons"]["within_tolerance"] == "相对差没有值，无法按相对容差比较"


def test_zero_target_with_absolute_tolerance_still_decides_by_arithmetic():
    out = _reconcile(ROWS, basis="yoy_diff", target=0.0, tolerance_abs=100.0)
    assert out["relative_gap"] is None
    assert out["within_tolerance"] is True


def test_no_target_in_scan_mode_gives_null_target_with_reason():
    out = _reconcile(ROWS, basis="yoy_diff", scan=True)
    assert out["target"] is None and out["gap"] is None and out["relative_gap"] is None
    assert out["undefined_reasons"]["gap"] == "没给目标值，差没有值"
    assert len(out["rows"]) == 2


# ---------- 4. row-by-row scan ----------

SCAN_ROWS = [
    {"标识": "a", "基期": 100.0, "当期": 110.0, "目标值": 10.0},
    {"标识": "b", "基期": 200.0, "当期": 230.0, "目标值": 25.0},
    {"标识": "c", "基期": 50.0, "当期": 40.0, "目标值": -10.0},
]


def test_scan_per_row_numbers_and_rows_beyond_tolerance():
    out = _reconcile(SCAN_ROWS, basis="yoy_diff", target=35.0, tolerance_abs=1.0, scan=True)
    assert out["computed"] == 30.0 and out["gap"] == -5.0 and out["relative_gap"] == -5.0 / 35.0
    rows = out["rows"]
    assert [r["row"] for r in rows] == [1, 2, 3]
    assert all(set(r) == ROW_KEYS for r in rows)
    assert [r["label"] for r in rows] == ["a", "b", "c"]
    assert [r["computed"] for r in rows] == [10.0, 30.0, -10.0]
    assert [r["gap"] for r in rows] == [0.0, 5.0, 0.0]
    assert rows[1]["relative_gap"] == 5.0 / 25.0
    assert [r["within_tolerance"] for r in rows] == [True, False, True]
    assert out["beyond_tolerance_rows"] == [2]
    assert out["unchecked_rows"] == []


def test_scan_without_tolerance_has_no_beyond_list():
    out = _reconcile(SCAN_ROWS, basis="yoy_diff", target=35.0, scan=True)
    assert out["beyond_tolerance_rows"] is None
    assert out["unchecked_rows"] is None
    assert [r["within_tolerance"] for r in out["rows"]] == [None, None, None]
    assert [r["gap"] for r in out["rows"]] == [0.0, 5.0, 0.0]


def test_scan_without_target_column_rows_have_null_target():
    rows = [{"基期": 1.0, "当期": 3.0}, {"基期": 2.0, "当期": 2.0}]
    out = _reconcile(rows, basis="yoy_diff", target=2.0, tolerance_abs=0.0, scan=True)
    assert [r["target"] for r in out["rows"]] == [None, None]
    assert [r["gap"] for r in out["rows"]] == [None, None]
    assert out["rows"][0]["undefined_reasons"]["gap"] == "没给目标值，差没有值"
    assert out["rows"][0]["label"] is None
    assert out["beyond_tolerance_rows"] == []
    assert out["unchecked_rows"] == [1, 2]


def test_scan_undefined_row_is_listed_as_unchecked_not_beyond():
    rows = [
        {"基期": 0.0, "当期": 5.0, "目标值": 0.5},
        {"基期": 10.0, "当期": 15.0, "目标值": 0.9},
        {"基期": 10.0, "当期": 15.0, "目标值": 0.5},
    ]
    out = _reconcile(rows, basis="yoy_rate", target=0.5, tolerance_abs=0.01, scan=True)
    assert out["rows"][0]["computed"] is None
    assert out["rows"][0]["undefined_reasons"]["computed"] == "基期为 0，变化率没有值"
    assert out["beyond_tolerance_rows"] == [2]
    assert out["unchecked_rows"] == [1]


def test_target_column_is_ignored_without_scan():
    out = _reconcile(SCAN_ROWS, basis="yoy_diff", target=35.0)
    assert "rows" not in out
    assert "beyond_tolerance_rows" not in out


# ---------- 5. format errors: fixed Chinese sentences ----------

def test_missing_columns_named():
    assert _msg(lambda: _reconcile([{"当期": 1.0}], basis="yoy_diff", target=1.0)) == "缺少必填列：基期"
    assert _msg(lambda: _reconcile([{"x": 1.0}], basis="yoy_diff", target=1.0)) == "缺少必填列：基期、当期"


def test_bad_cells_name_row_and_column():
    rows = [{"基期": 1.0, "当期": 2.0}, {"基期": 1.0, "当期": "abc"}]
    assert _msg(lambda: _reconcile(rows, basis="yoy_diff", target=1.0)) == "第 2 行 当期 不是数字：abc"
    rows = [{"基期": 1.0, "当期": 2.0}, {"基期": "", "当期": 2.0}]
    assert _msg(lambda: _reconcile(rows, basis="yoy_diff", target=1.0)) == "第 2 行 基期 为空"


def test_blank_target_cell_in_present_target_column_is_error_in_scan():
    rows = [{"基期": 1.0, "当期": 2.0, "目标值": 1.0}, {"基期": 1.0, "当期": 2.0, "目标值": ""}]
    assert _msg(lambda: _reconcile(rows, basis="yoy_diff", scan=True)) == "第 2 行 目标值 为空"


def test_empty_table():
    assert _msg(lambda: _reconcile([], basis="yoy_diff", target=1.0)) == "表为空：没有数据行"


def test_param_errors():
    assert _msg(lambda: _reconcile(ROWS, target=1.0)) == "缺少必填参数：basis"
    assert _msg(lambda: _reconcile(ROWS, basis="x", target=1.0)) == (
        "basis 值不认识：x，可选：yoy_rate、yoy_diff、pop_rate、pop_diff")
    assert _msg(lambda: _reconcile(ROWS, basis="yoy_diff")) == "缺少必填参数：target"
    assert _msg(lambda: _reconcile(ROWS, basis="yoy_diff", target="abc")) == "参数 target 不是数字：abc"
    assert _msg(lambda: _reconcile(ROWS, basis="yoy_diff", target="nan")) == "参数 target 不是数字：nan"
    assert _msg(lambda: _reconcile(ROWS, basis="yoy_diff", target=1.0, tolerance_abs=-1.0)) == (
        "参数 tolerance-abs 不能为负：-1.0")
    assert _msg(lambda: _reconcile(ROWS, basis="yoy_diff", target=1.0, tolerance_abs=1, tolerance_rel=1)) == (
        "--tolerance-abs 和 --tolerance-rel 只能给一个")


def test_string_numbers_in_json_rows_are_parsed():
    out = _reconcile([{"基期": "100", "当期": " 110.5 "}], basis="yoy_diff", target="10")
    assert out["computed"] == 10.5 and out["gap"] == 0.5


# ---------- 6. CLI ----------

def test_cli_matches_python_and_reads_bom_csv(tmp_path):
    f = _write_csv(tmp_path / "a.csv", ["基期", "当期"], ROWS, encoding="utf-8-sig")
    code, out, err = _cli(["calc", "reconcile", "--input", str(f), "--basis", "yoy_rate", "--target", "0.25",
                           "--tolerance-rel", "0.1"])
    assert (code, err) == (0, "")
    assert json.loads(out) == _reconcile(ROWS, basis="yoy_rate", target=0.25, tolerance_rel=0.1)


def test_cli_scan_prints_rows(tmp_path):
    f = _write_csv(tmp_path / "a.csv", ["标识", "基期", "当期", "目标值"], SCAN_ROWS)
    code, out, err = _cli(["calc", "reconcile", "--input", str(f), "--basis", "yoy_diff", "--scan",
                           "--tolerance-abs", "1"])
    assert (code, err) == (0, "")
    data = json.loads(out)
    assert data["beyond_tolerance_rows"] == [2]
    assert data["target"] is None and data["gap"] is None


def test_cli_negative_target_value(tmp_path):
    f = _write_csv(tmp_path / "a.csv", ["基期", "当期"], ROWS)
    code, out, err = _cli(["calc", "reconcile", "--input", str(f), "--basis", "yoy_diff", "--target=-20"])
    assert (code, err) == (0, "")
    assert json.loads(out)["gap"] == 100.0


@pytest.mark.parametrize("extra,expect", [
    (["--target", "1"], "缺少必填参数：basis"),
    (["--basis", "yoy_diff"], "缺少必填参数：target"),
    (["--basis", "zzz", "--target", "1"], "basis 值不认识：zzz，可选：yoy_rate、yoy_diff、pop_rate、pop_diff"),
    (["--basis", "yoy_diff", "--target", "x"], "参数 target 不是数字：x"),
    (["--basis", "yoy_diff", "--target", "1", "--tolerance-abs", "1", "--tolerance-rel", "1"],
     "--tolerance-abs 和 --tolerance-rel 只能给一个"),
])
def test_cli_param_errors_exit_2(tmp_path, extra, expect):
    f = _write_csv(tmp_path / "a.csv", ["基期", "当期"], ROWS)
    code, out, err = _cli(["calc", "reconcile", "--input", str(f), *extra])
    assert (code, out, err) == (2, "", expect + "\n")


def test_cli_table_errors_exit_2(tmp_path):
    f = _write_csv(tmp_path / "a.csv", ["当期"], [{"当期": 1}])
    code, out, err = _cli(["calc", "reconcile", "--input", str(f), "--basis", "yoy_diff", "--target", "1"])
    assert (code, out, err) == (2, "", "缺少必填列：基期\n")
    f = _write_csv(tmp_path / "b.csv", ["基期", "当期"], [{"基期": 1, "当期": 2}, {"基期": 1, "当期": "q"}])
    code, out, err = _cli(["calc", "reconcile", "--input", str(f), "--basis", "yoy_diff", "--target", "1"])
    assert (code, out, err) == (2, "", "第 2 行 当期 不是数字：q\n")


def test_calc_kind_list_mentions_reconcile():
    code, out, err = _cli(["calc", "bogus", "--input", "x.csv"])
    assert code == 2 and "reconcile" in err


# ---------- 7. names live in one place ----------

def test_field_names_come_from_one_constant_block(monkeypatch):
    names = getattr(calc, "RECONCILE_FIELDS", None)
    assert names is not None, "calc.RECONCILE_FIELDS 还不存在"
    assert {"computed_basis", "base", "current", "computed", "target", "gap", "relative_gap", "tolerance",
            "within_tolerance"} <= set(names.values())
    patched = dict(names, gap="difference", relative_gap="relative_difference")
    monkeypatch.setattr(calc, "RECONCILE_FIELDS", patched)
    out = _reconcile(SCAN_ROWS, basis="yoy_diff", target=35.0, scan=True)
    assert "difference" in out and "relative_difference" in out
    assert "gap" not in out and "relative_gap" not in out
    assert "difference" in out["rows"][0] and "gap" not in out["rows"][0]


def test_no_forbidden_words_in_output():
    out = _reconcile(SCAN_ROWS, basis="yoy_diff", target=35.0, tolerance_abs=1.0, scan=True)
    text = json.dumps(out, ensure_ascii=False).lower()
    for bad in ("top1", "主因", "普遍变化", "suspect", "suggestion", "threshold", "dominant_factor", "larger_effect"):
        assert bad not in text
