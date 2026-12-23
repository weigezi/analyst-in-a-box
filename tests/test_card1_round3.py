"""Card 1 round 3 (Judge 复审): growth never merges or picks among rows that share an entity id, and the small
suggestions: Chinese command-line errors, an explicit "is the contribution defined" field for addition, BOM-safe
reading, and CSV rows with more cells than the header.

Conventions asserted here
- 「第 N 行」: N counts data rows from 1 (the header line is not counted), same as the other format errors.
- A repeated entity id is a format error (exit 2): every row carrying that id is listed, in row order, as
  「第 N 行 实体编号 X 重复」 joined by 「；」. Nothing is merged, nothing is picked, no numbers are printed.
- All data here is fictional.
"""

from __future__ import annotations

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from aib import calc
from aib.calc import CalcFormatError

KINDS_TEXT = "add、ratio、multiply、pvm、second-order、growth、reconcile"


def _call(fn):
    try:
        return fn(), None
    except Exception as exc:  # noqa: BLE001
        return None, exc


def _fmt_msg(fn) -> str:
    res, exc = _call(fn)
    assert isinstance(exc, CalcFormatError), (
        f"应报格式错，实际：{type(exc).__name__ if exc else '没有报错'}（结果 {str(res)[:120]}）"
    )
    return exc.message


def _cli(argv):
    from aib import cli

    out, err = io.StringIO(), io.StringIO()
    try:
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(list(argv))
    except SystemExit as e:  # argparse exits itself
        code = e.code
    return code, out.getvalue(), err.getvalue()


def _write(path: Path, text: str, *, encoding: str = "utf-8") -> Path:
    path.write_bytes(text.encode(encoding))
    return path


def _g(eid, base, cur, earlier=None):
    r = {"实体编号": eid, "基期": base, "当期": cur}
    if earlier is not None:
        r["更早是否活跃"] = earlier
    return r


# ---------- 必改：growth 实体编号重复 ----------

def test_growth_duplicate_entity_id_is_format_error():
    rows = [_g("e1", 10, 20), _g("e1", 5, 0), _g("e2", 3, 2)]
    assert _fmt_msg(lambda: calc.growth(rows)) == "第 1 行 实体编号 e1 重复；第 2 行 实体编号 e1 重复"


def test_growth_duplicate_entity_id_cli_exit_2_nothing_on_stdout(tmp_path):
    p = _write(tmp_path / "g.csv", "实体编号,基期,当期\ne1,10,20\ne1,5,0\ne2,3,2\n")
    code, out, err = _cli(["calc", "growth", "--input", str(p)])
    assert code == 2
    assert out == ""
    assert err == "第 1 行 实体编号 e1 重复；第 2 行 实体编号 e1 重复\n"


def test_growth_duplicate_lists_every_duplicate_row_for_every_id_in_row_order():
    rows = [_g("e1", 1, 1), _g("e2", 2, 2), _g("e1", 3, 3), _g("e3", 4, 4), _g("e2", 5, 5), _g("e1", 6, 6)]
    assert _fmt_msg(lambda: calc.growth(rows)) == (
        "第 1 行 实体编号 e1 重复；第 2 行 实体编号 e2 重复；第 3 行 实体编号 e1 重复；"
        "第 5 行 实体编号 e2 重复；第 6 行 实体编号 e1 重复"
    )


def test_growth_identical_duplicate_rows_are_still_an_error():
    rows = [_g("e1", 10, 20), _g("e1", 10, 20)]
    assert _fmt_msg(lambda: calc.growth(rows)) == "第 1 行 实体编号 e1 重复；第 2 行 实体编号 e1 重复"


def test_growth_duplicate_is_an_error_even_when_the_earlier_column_is_present():
    rows = [_g("e1", 10, 20, "是"), _g("e1", 0, 0, "否"), _g("e2", 3, 2, "否")]
    assert _fmt_msg(lambda: calc.growth(rows)) == "第 1 行 实体编号 e1 重复；第 2 行 实体编号 e1 重复"


def test_growth_duplicate_id_is_compared_as_text_so_numeric_ids_repeat_too():
    rows = [_g(7, 10, 20), _g("7", 5, 0)]
    assert _fmt_msg(lambda: calc.growth(rows)) == "第 1 行 实体编号 7 重复；第 2 行 实体编号 7 重复"


def test_growth_blank_cell_error_still_comes_before_the_duplicate_error():
    rows = [_g("e1", "", 20), _g("e1", 5, 0)]
    assert _fmt_msg(lambda: calc.growth(rows)) == "第 1 行 基期 为空"


def test_growth_distinct_entity_ids_still_compute():
    rows = [_g("e1", 10, 20), _g("e2", 5, 0), _g("e3", 3, 2)]
    out = calc.growth(rows)
    assert out["closed"] is True
    assert out["扩张"] == 10 and out["流失"] == -5 and out["收缩"] == -1


# ---------- 建议 1：命令行层的报错也是中文 ----------

def test_cli_missing_input_is_chinese_exit_2():
    code, out, err = _cli(["calc", "add"])
    assert (code, out, err) == (2, "", "缺少必填参数：--input\n")


def test_cli_unknown_calc_type_is_chinese_exit_2(tmp_path):
    code, out, err = _cli(["calc", "bogus", "--input", str(tmp_path / "x.csv")])
    assert (code, out, err) == (2, "", f"计算类型 值不认识：bogus，可选：{KINDS_TEXT}\n")


def test_cli_no_calc_type_is_chinese_exit_2():
    code, out, err = _cli(["calc"])
    assert (code, out, err) == (2, "", f"缺少必填参数：计算类型，可选：{KINDS_TEXT}\n")


def test_cli_relative_and_absolute_together_is_chinese_exit_2(tmp_path):
    code, out, err = _cli(["calc", "ratio", "--input", str(tmp_path / "x.csv"), "--mode", "three_term",
                           "--relative", "--absolute"])
    assert (code, out, err) == (2, "", "--relative 和 --absolute 只能给一个\n")


def test_cli_option_without_a_value_is_chinese_exit_2():
    code, out, err = _cli(["calc", "add", "--input"])
    assert (code, out, err) == (2, "", "参数 --input 缺少取值\n")


def test_other_commands_keep_their_own_argparse_messages():
    code, out, err = _cli(["init"])
    assert code == 2 and out == ""
    assert "the following arguments are required" in err


# ---------- 建议 2：加法总变化为 0 时，贡献度有没有定义要写明 ----------

def test_additive_total_change_zero_says_contribution_is_not_defined():
    out = calc.additive([
        {"维度": "渠道", "维度值": "甲", "基期": 10, "当期": 15},
        {"维度": "渠道", "维度值": "乙", "基期": 10, "当期": 5},
    ])
    assert out["总变化量"] == 0
    assert [r["贡献度"] for r in out["rows"]] == [None, None]
    assert [r.get("contribution_defined") for r in out["rows"]] == [False, False]


def test_additive_nonzero_total_change_says_contribution_is_defined():
    out = calc.additive([
        {"维度": "渠道", "维度值": "甲", "基期": 10, "当期": 16},
        {"维度": "渠道", "维度值": "乙", "基期": 10, "当期": 5},
    ])
    assert out["总变化量"] == 1
    assert [r.get("contribution_defined") for r in out["rows"]] == [True, True]
    assert [r["贡献度"] for r in out["rows"]] == [6.0, -5.0]


def test_additive_two_dimension_table_also_carries_the_field():
    out = calc.additive([
        {"维度1": "渠道", "维度值1": "甲", "维度2": "地区", "维度值2": "北", "基期": 4, "当期": 6},
        {"维度1": "渠道", "维度值1": "乙", "维度2": "地区", "维度值2": "南", "基期": 6, "当期": 4},
    ])
    assert out["总变化量"] == 0
    assert [r.get("contribution_defined") for r in out["rows"]] == [False, False]


# ---------- 建议 3：带 BOM 的文件照常读 ----------

def test_csv_with_bom_reads_the_first_column_normally(tmp_path):
    p = _write(tmp_path / "a.csv", "\ufeff维度,维度值,基期,当期\n渠道,甲,10,12\n渠道,乙,5,6\n")
    code, out, err = _cli(["calc", "add", "--input", str(p)])
    assert (code, err) == (0, "")
    assert json.loads(out)["总变化量"] == 3


def test_growth_csv_with_bom_reads_normally(tmp_path):
    p = _write(tmp_path / "g.csv", "\ufeff实体编号,基期,当期\ne1,10,20\ne2,3,2\n")
    code, out, err = _cli(["calc", "growth", "--input", str(p)])
    assert (code, err) == (0, "")
    assert json.loads(out)["closed"] is True


def test_json_with_bom_reads_normally(tmp_path):
    rows = [{"维度": "渠道", "维度值": "甲", "基期": 10, "当期": 12}]
    p = _write(tmp_path / "a.json", "\ufeff" + json.dumps(rows, ensure_ascii=False))
    code, out, err = _cli(["calc", "add", "--input", str(p)])
    assert (code, err) == (0, "")
    assert json.loads(out)["总变化量"] == 2


def test_missing_column_still_reported_when_file_has_bom(tmp_path):
    p = _write(tmp_path / "a.csv", "\ufeff维度,维度值,基期\n渠道,甲,10\n")
    code, out, err = _cli(["calc", "add", "--input", str(p)])
    assert (code, out, err) == (2, "", "缺少必填列：当期\n")


# ---------- 建议 4：CSV 某行比表头多出格子 ----------

def test_csv_row_with_more_cells_than_header_is_format_error_naming_the_row(tmp_path):
    p = _write(tmp_path / "a.csv", "维度,维度值,基期,当期\n渠道,甲,10,12\n渠道,乙,5,6,9\n")
    code, out, err = _cli(["calc", "add", "--input", str(p)])
    assert (code, out, err) == (2, "", "第 2 行 列数多于表头\n")


def test_csv_every_row_with_extra_cells_is_listed(tmp_path):
    p = _write(tmp_path / "a.csv", "维度,维度值,基期,当期\n渠道,甲,10,12,1\n渠道,乙,5,6\n渠道,丙,1,1,,\n")
    code, out, err = _cli(["calc", "add", "--input", str(p)])
    assert (code, out, err) == (2, "", "第 1 行 列数多于表头；第 3 行 列数多于表头\n")


def test_csv_with_matching_cell_counts_is_unaffected(tmp_path):
    p = _write(tmp_path / "a.csv", "维度,维度值,基期,当期\n渠道,甲,10,12\n渠道,乙,5,6\n")
    code, out, err = _cli(["calc", "add", "--input", str(p)])
    assert (code, err) == (0, "")
