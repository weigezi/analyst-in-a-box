"""Card 1 review fixes (Judge 必改 1-5 + 建议): calc entry never crashes on well-formed headers,
names exactly which row/column is wrong otherwise, and speaks fixed Chinese sentences.

Conventions asserted here
- 「第 N 行」: N counts data rows from 1 (the header line is not counted); same rule as growth.
- Well-formed header but arithmetic undefined (a zero total): numbers that can be computed are
  returned, the rest are null, and the output says 已定义=False with 未定义原因. Exit code 0.
- Malformed input (missing column / blank cell / non-number / unknown word): Chinese one-liner, exit 2.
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


# ---------- helpers: every failure here is an assertion, never a stray exception ----------

def _call(fn):
    """Return (result, exception). Lets tests assert on what happened instead of crashing."""
    try:
        return fn(), None
    except Exception as exc:  # noqa: BLE001
        return None, exc


def _ok(fn):
    res, exc = _call(fn)
    assert exc is None, f"不应抛错，却抛了 {type(exc).__name__}: {exc}"
    return res


def _fmt_msg(fn) -> str:
    res, exc = _call(fn)
    assert isinstance(exc, CalcFormatError), f"应报格式错，实际：{type(exc).__name__ if exc else '没有报错'}（结果 {str(res)[:80]}）"
    return exc.message


def _cli(argv):
    from aib import cli

    out, err = io.StringIO(), io.StringIO()
    try:
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(list(argv))
    except SystemExit as e:  # argparse
        code = e.code
    return code, out.getvalue(), err.getvalue()


def _csv(path: Path, headers, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=headers)
        w.writeheader()
        for r in rows:
            w.writerow(r)
    return path


def _json(path: Path, rows):
    path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return path


# ---------- 必改 1: zero totals never crash; they come back as 未定义 ----------

def _ratio_rows(b_den, c_den):
    return [
        {"维度": "d", "维度值": "a", "基期分子": 5, "基期分母": b_den, "当期分子": 4, "当期分母": c_den},
        {"维度": "d", "维度值": "b", "基期分子": 3, "基期分母": b_den, "当期分子": 6, "当期分母": c_den},
    ]


@pytest.mark.parametrize("mode", ["three_term", "two_term"])
def test_ratio_current_denominators_all_zero_is_undefined_not_crash(mode):
    out = _ok(lambda: calc.ratio(_ratio_rows(10, 0), mode=mode, relative=True))
    assert out.get("已定义") is False
    assert out.get("未定义原因") == "当期分母合计为 0，比率无定义"
    assert out["基期总比率"] == pytest.approx(8 / 20)
    assert out["当期总比率"] is None
    assert out["总变化"] is None
    assert out["closed"] is None
    assert [r["基期比率"] for r in out["rows"]] == [pytest.approx(0.5), pytest.approx(0.3)]
    assert all(r["当期比率"] is None for r in out["rows"])
    assert all(r["结构项"] is None and r["合计"] is None for r in out["rows"])


def test_ratio_base_denominators_all_zero_is_undefined_not_crash():
    out = _ok(lambda: calc.ratio(_ratio_rows(0, 10), mode="three_term", relative=False))
    assert out.get("已定义") is False
    assert out.get("未定义原因") == "基期分母合计为 0，比率无定义"
    assert out["基期总比率"] is None
    assert out["当期总比率"] == pytest.approx(10 / 20)
    assert all(r["基期比率"] is None for r in out["rows"])
    assert [r["当期比率"] for r in out["rows"]] == [pytest.approx(0.4), pytest.approx(0.6)]


def test_ratio_both_periods_zero_names_both():
    out = _ok(lambda: calc.ratio(_ratio_rows(0, 0), mode="two_term", relative=False))
    assert out.get("已定义") is False
    assert out.get("未定义原因") == "基期、当期分母合计均为 0，比率无定义"


def test_ratio_zero_denominator_cli_exits_0_with_marker(tmp_path):
    p = _csv(tmp_path / "r0.csv", ["维度", "维度值", "基期分子", "基期分母", "当期分子", "当期分母"],
             [dict(zip(["维度", "维度值", "基期分子", "基期分母", "当期分子", "当期分母"], v))
              for v in (("d", "a", 5, 10, 4, 0), ("d", "b", 3, 10, 6, 0))])
    code, out, err = _cli(["calc", "ratio", "--input", str(p), "--mode", "three_term", "--relative"])
    assert code == 0, err
    obj = json.loads(out)
    assert obj.get("已定义") is False
    assert "当期分母合计为 0" in obj.get("未定义原因")


def test_ratio_defined_case_still_closes_and_says_defined():
    out = _ok(lambda: calc.ratio(_ratio_rows(10, 12), mode="three_term", relative=True))
    assert out.get("已定义") is True
    assert out.get("未定义原因") is None
    assert out["closed"] is True


def test_second_order_time_zero_base_window_is_undefined_not_crash():
    rows = [
        {"维度": "d", "维度值": "a", "窗口1基期": 0, "窗口1当期": 5, "窗口2基期": 10, "窗口2当期": 12},
        {"维度": "d", "维度值": "b", "窗口1基期": 0, "窗口1当期": 3, "窗口2基期": 10, "窗口2当期": 9},
    ]
    out = _ok(lambda: calc.second_order(rows))
    assert out.get("已定义") is False
    assert out.get("未定义原因") == "窗口1基期合计为 0，增速无定义"
    assert out["growth_w1"] is None
    assert out["growth_w2"] == pytest.approx(0.05)
    assert out["growth_change"] is None
    assert out["closed"] is None
    assert [r["contrib_w2"] for r in out["rows"]] == [pytest.approx(0.1), pytest.approx(-0.05)]
    assert all(r["contrib_w1"] is None and r["change"] is None for r in out["rows"])


def test_second_order_sides_zero_base_side_is_undefined_not_crash():
    rows = [
        {"维度": "d", "维度值": "a", "A侧基期": 10, "A侧当期": 12, "B侧基期": 0, "B侧当期": 5},
        {"维度": "d", "维度值": "b", "A侧基期": 10, "A侧当期": 9, "B侧基期": 0, "B侧当期": 3},
    ]
    out = _ok(lambda: calc.second_order(rows))
    assert out.get("已定义") is False
    assert out.get("未定义原因") == "B侧基期合计为 0，增速无定义"
    assert out["growth_a"] == pytest.approx(0.05)
    assert out["growth_b"] is None
    assert out["gap"] is None
    assert out["closed"] is None
    assert [r["weight_a"] for r in out["rows"]] == [pytest.approx(0.5), pytest.approx(0.5)]
    assert all(r["weight_b"] is None and r["mix"] is None and r["total"] is None for r in out["rows"])


def test_second_order_defined_case_says_defined_and_closes():
    rows = [
        {"维度": "d", "维度值": "a", "窗口1基期": 10, "窗口1当期": 12, "窗口2基期": 10, "窗口2当期": 15},
        {"维度": "d", "维度值": "b", "窗口1基期": 10, "窗口1当期": 9, "窗口2基期": 10, "窗口2当期": 11},
    ]
    out = _ok(lambda: calc.second_order(rows))
    assert out.get("已定义") is True
    assert out.get("未定义原因") is None
    assert out["closed"] is True


MUL_ZERO = [
    {"因子名称": "x", "基期": 0, "当期": 4},
    {"因子名称": "z", "基期": 2, "当期": 3},
]


def test_multiplicative_lmdi_with_zero_is_undefined_not_crash():
    out = _ok(lambda: calc.multiplicative(MUL_ZERO, method="lmdi"))
    assert out.get("已定义") is False
    assert out.get("未定义原因") == "method=lmdi 要求所有因子为正数，因子 x 的 基期 为 0 或负数"
    assert out["method"] == "lmdi"
    assert out["基期总值"] == pytest.approx(0.0)
    assert out["当期总值"] == pytest.approx(12.0)
    assert out["总变化"] == pytest.approx(12.0)
    assert out["closed"] is None
    assert all(f["contribution"] is None and f["share"] is None for f in out["factors"])
    # growth of x vs base 0 is undefined; growth of z is plain arithmetic
    assert {f["因子名称"]: f["growth"] for f in out["factors"]} == {"x": None, "z": pytest.approx(0.5)}


def test_multiplicative_auto_with_zero_still_computes_and_closes():
    out = _ok(lambda: calc.multiplicative(MUL_ZERO, method="auto"))
    assert out.get("已定义") is True
    assert out["method"] == "shapley"
    assert out["closed"] is True


def test_multiplicative_lmdi_zero_cli_exits_0(tmp_path):
    p = _csv(tmp_path / "m0.csv", ["因子名称", "基期", "当期"],
             [{"因子名称": "x", "基期": 0, "当期": 4}, {"因子名称": "z", "基期": 2, "当期": 3}])
    code, out, err = _cli(["calc", "multiply", "--input", str(p), "--method", "lmdi"])
    assert code == 0, err
    assert json.loads(out).get("已定义") is False


def test_multiplicative_blank_cell_is_format_error_not_typeerror():
    rows = [{"因子名称": "x", "基期": None, "当期": 1}, {"因子名称": "z", "基期": 2, "当期": 1}]
    assert _fmt_msg(lambda: calc.multiplicative(rows, method="auto")) == "第 1 行 基期 为空"


# ---------- 必改 2: blank numeric cells are never silently 0 (all kinds) ----------

BLANK_CASES = {
    "add": (lambda rows: calc.additive(rows), lambda b: [
        {"维度": "d", "维度值": "a", "基期": 1, "当期": 2},
        {"维度": "d", "维度值": "b", "基期": b, "当期": 4}], "基期"),
    "add-two-dim": (lambda rows: calc.additive(rows), lambda b: [
        {"维度1": "x", "维度值1": "a", "维度2": "y", "维度值2": "c", "基期": 1, "当期": 2},
        {"维度1": "x", "维度值1": "b", "维度2": "y", "维度值2": "c", "基期": b, "当期": 4}], "基期"),
    "ratio": (lambda rows: calc.ratio(rows, mode="three_term", relative=True), lambda b: [
        {"维度": "d", "维度值": "a", "基期分子": 1, "基期分母": 2, "当期分子": 2, "当期分母": 3},
        {"维度": "d", "维度值": "b", "基期分子": 1, "基期分母": b, "当期分子": 2, "当期分母": 3}], "基期分母"),
    "pvm": (lambda rows: calc.pvm(rows), lambda b: [
        {"品项": "a", "基期数量": 1, "基期金额": 2, "当期数量": 2, "当期金额": 3},
        {"品项": "b", "基期数量": b, "基期金额": 2, "当期数量": 2, "当期金额": 3}], "基期数量"),
    "second-time": (lambda rows: calc.second_order(rows), lambda b: [
        {"维度": "d", "维度值": "a", "窗口1基期": 1, "窗口1当期": 2, "窗口2基期": 2, "窗口2当期": 3},
        {"维度": "d", "维度值": "b", "窗口1基期": b, "窗口1当期": 2, "窗口2基期": 2, "窗口2当期": 3}], "窗口1基期"),
    "second-sides": (lambda rows: calc.second_order(rows), lambda b: [
        {"维度": "d", "维度值": "a", "A侧基期": 1, "A侧当期": 2, "B侧基期": 2, "B侧当期": 3},
        {"维度": "d", "维度值": "b", "A侧基期": b, "A侧当期": 2, "B侧基期": 2, "B侧当期": 3}], "A侧基期"),
    "multiply": (lambda rows: calc.multiplicative(rows, method="shapley"), lambda b: [
        {"因子名称": "x", "基期": 1, "当期": 2},
        {"因子名称": "z", "基期": b, "当期": 2}], "基期"),
    "growth": (lambda rows: calc.growth(rows), lambda b: [
        {"实体编号": "c1", "基期": 1, "当期": 2},
        {"实体编号": "c2", "基期": b, "当期": 2}], "基期"),
}


@pytest.mark.parametrize("blank", [None, "", "   "], ids=["None", "empty-str", "spaces"])
@pytest.mark.parametrize("kind", sorted(BLANK_CASES))
def test_blank_required_numeric_cell_is_format_error_row_and_column(kind, blank):
    fn, make, col = BLANK_CASES[kind]
    assert _fmt_msg(lambda: fn(make(blank))) == f"第 2 行 {col} 为空"


def test_blank_cell_cli_csv_exit_2_exact_message(tmp_path):
    p = _csv(tmp_path / "blank.csv", ["维度", "维度值", "基期", "当期"],
             [{"维度": "d", "维度值": "a", "基期": "1", "当期": "2"},
              {"维度": "d", "维度值": "b", "基期": " ", "当期": "4"}])
    code, out, err = _cli(["calc", "add", "--input", str(p)])
    assert code == 2
    assert err == "第 2 行 基期 为空\n"
    assert out.endswith("\n") and "\n" not in out.strip()  # one compact line
    j = json.loads(out)  # stdout: one JSON object with the same sentence (was empty)
    assert j["ok"] is False and j["message"] == "第 2 行 基期 为空"


def test_blank_cell_cli_json_null_exit_2_exact_message(tmp_path):
    p = _json(tmp_path / "blank.json", [
        {"维度": "d", "维度值": "a", "基期": 1, "当期": 2},
        {"维度": "d", "维度值": "b", "基期": 3, "当期": None}])
    code, out, err = _cli(["calc", "add", "--input", str(p)])
    assert code == 2
    assert err == "第 2 行 当期 为空\n"


def test_missing_key_in_one_json_row_is_blank_in_that_row(tmp_path):
    p = _json(tmp_path / "gap.json", [
        {"维度": "d", "维度值": "a", "基期": 1, "当期": 2},
        {"维度": "d", "维度值": "b", "基期": 3}])
    code, out, err = _cli(["calc", "add", "--input", str(p)])
    assert code == 2
    assert err == "第 2 行 当期 为空\n"


def test_row_numbering_is_data_rows_from_1_same_for_growth_and_add():
    # same position -> same N in both kinds; the header line is not counted.
    add_msg = _fmt_msg(lambda: calc.additive([
        {"维度": "d", "维度值": "a", "基期": 1, "当期": 2},
        {"维度": "d", "维度值": "b", "基期": 1, "当期": 2},
        {"维度": "d", "维度值": "c", "基期": 1, "当期": None}]))
    gro_msg = _fmt_msg(lambda: calc.growth([
        {"实体编号": "a", "基期": 1, "当期": 2},
        {"实体编号": "b", "基期": 1, "当期": 2},
        {"实体编号": "c", "基期": 1, "当期": None}]))
    assert add_msg == "第 3 行 当期 为空"
    assert gro_msg == "第 3 行 当期 为空"


def test_zero_is_a_number_not_a_blank():
    out = _ok(lambda: calc.additive([
        {"维度": "d", "维度值": "a", "基期": 0, "当期": 5},
        {"维度": "d", "维度值": "b", "基期": 3, "当期": 0}]))
    assert out["closed"] is True
    assert out["总变化量"] == pytest.approx(2.0)


# ---------- 必改 3: fixed Chinese sentences ----------

def test_missing_columns_sentence_cli(tmp_path):
    p = _csv(tmp_path / "m.csv", ["维度", "维度值", "基期"], [{"维度": "d", "维度值": "a", "基期": "1"}])
    code, out, err = _cli(["calc", "add", "--input", str(p)])
    assert code == 2
    assert err == "缺少必填列：当期\n"


def test_missing_two_columns_sentence_lists_both():
    assert _fmt_msg(lambda: calc.additive([{"维度": "d", "维度值": "a"}])) == "缺少必填列：基期、当期"


@pytest.mark.parametrize("fn", [
    lambda: calc.additive([]),
    lambda: calc.ratio([], mode="three_term", relative=True),
    lambda: calc.pvm([]),
    lambda: calc.multiplicative([], method="auto"),
    lambda: calc.growth([]),
    lambda: calc.second_order([]),
], ids=["add", "ratio", "pvm", "multiply", "growth", "second"])
def test_empty_table_sentence(fn):
    assert _fmt_msg(fn) == "表为空：没有数据行"


def test_non_numeric_cell_exact_sentence_and_exit_code(tmp_path):
    p = _csv(tmp_path / "bad.csv", ["维度", "维度值", "基期", "当期"],
             [{"维度": "d", "维度值": "a", "基期": "1", "当期": "2"},
              {"维度": "d", "维度值": "b", "基期": "abc", "当期": "4"}])
    code, out, err = _cli(["calc", "add", "--input", str(p)])
    assert code == 2
    assert err == "第 2 行 基期 不是数字：abc\n"
    assert out.endswith("\n") and "\n" not in out.strip()  # one compact line
    j = json.loads(out)  # stdout: one JSON object with the same sentence (was empty)
    assert j["ok"] is False and j["message"] == "第 2 行 基期 不是数字：abc"


@pytest.mark.parametrize("bad", ["nan", "inf", "-inf", "NaN"])
def test_nan_and_inf_text_are_not_numbers(bad):
    msg = _fmt_msg(lambda: calc.additive([{"维度": "d", "维度值": "a", "基期": bad, "当期": 1}]))
    assert msg == f"第 1 行 基期 不是数字：{bad}"


def test_fully_blank_row_sentence():
    msg = _fmt_msg(lambda: calc.additive([
        {"维度": "d", "维度值": "a", "基期": 1, "当期": 2},
        {"维度": "", "维度值": "", "基期": "", "当期": ""}]))
    assert msg == "第 2 行 整行为空"


def test_growth_messages_are_chinese_sentences():
    assert _fmt_msg(lambda: calc.growth([
        {"实体编号": "c1", "基期": 10.0, "当期": 12.0},
        {"实体编号": "c2", "基期": None, "当期": 8.0}])) == "第 2 行 基期 为空"
    assert _fmt_msg(lambda: calc.growth([
        {"实体编号": "c1", "基期": 10.0, "当期": 12.0, "更早是否活跃": True},
        {"实体编号": "c2", "基期": 0.0, "当期": 4.0, "更早是否活跃": None}])) == "第 2 行 更早是否活跃 为空"
    assert _fmt_msg(lambda: calc.growth([{"实体编号": "", "基期": 1, "当期": 2}])) == "第 1 行 实体编号 为空"


def test_multiplicative_name_problems_are_chinese():
    assert _fmt_msg(lambda: calc.multiplicative(
        [{"因子名称": "", "基期": 1, "当期": 2}, {"因子名称": "z", "基期": 1, "当期": 2}], method="auto")) == "第 1 行 因子名称 为空"
    assert _fmt_msg(lambda: calc.multiplicative(
        [{"因子名称": "x", "基期": 1, "当期": 2}, {"因子名称": "x", "基期": 1, "当期": 2}], method="auto")) == "因子名称 重复：x"


def test_missing_method_sentence_python_and_cli(tmp_path):
    rows = [{"因子名称": "x", "基期": 1, "当期": 2}]
    assert _fmt_msg(lambda: calc.multiplicative(rows)) == "缺少必填参数：method"
    p = _csv(tmp_path / "m.csv", ["因子名称", "基期", "当期"], [{"因子名称": "x", "基期": "1", "当期": "2"}])
    code, out, err = _cli(["calc", "multiply", "--input", str(p)])
    assert code == 2
    assert err == "缺少必填参数：method\n"


# ---------- 建议: unknown method / mode values are named, not reported as "missing" ----------

def test_unknown_method_value_is_named_python_and_cli(tmp_path):
    rows = [{"因子名称": "x", "基期": 1, "当期": 2}]
    expect = "method 值不认识：x，可选：auto、lmdi、shapley"
    assert _fmt_msg(lambda: calc.multiplicative(rows, method="x")) == expect
    p = _csv(tmp_path / "m.csv", ["因子名称", "基期", "当期"], [{"因子名称": "x", "基期": "1", "当期": "2"}])
    code, out, err = _cli(["calc", "multiply", "--input", str(p), "--method", "x"])
    assert code == 2
    assert err == expect + "\n"


def test_unknown_mode_value_is_named():
    rows = [{"维度": "d", "维度值": "a", "基期分子": 1, "基期分母": 1, "当期分子": 1, "当期分母": 1}]
    assert _fmt_msg(lambda: calc.ratio(rows, mode="x", relative=True)) == "mode 值不认识：x，可选：three_term、two_term"


def test_ratio_cli_missing_mode_and_direction_are_chinese(tmp_path):
    p = _csv(tmp_path / "r.csv", ["维度", "维度值", "基期分子", "基期分母", "当期分子", "当期分母"],
             [dict(zip(["维度", "维度值", "基期分子", "基期分母", "当期分子", "当期分母"], ("d", "a", 1, 2, 3, 4)))])
    code, out, err = _cli(["calc", "ratio", "--input", str(p), "--relative"])
    assert code == 2
    assert err == "缺少必填参数：mode\n"
    code, out, err = _cli(["calc", "ratio", "--input", str(p), "--mode", "three_term"])
    assert code == 2
    assert err == "缺少必填参数：relative 或 absolute\n"


def test_missing_input_file_is_a_sentence_exit_2(tmp_path):
    code, out, err = _cli(["calc", "add", "--input", str(tmp_path / "nope.csv")])
    assert code == 2
    assert err == f"找不到输入文件：{tmp_path / 'nope.csv'}\n"


# ---------- 必改 4: only explicit yes / no words ----------

YES = [True, 1, 1.0, "1", "true", "True", "TRUE", "yes", "Y", "y", "是", "真", " 是 "]
NO = [False, 0, 0.0, "0", "false", "False", "no", "N", "n", "否", "假"]


def _growth_with(earlier):
    return calc.growth([
        {"实体编号": "c1", "基期": 10.0, "当期": 12.0, "更早是否活跃": False},
        {"实体编号": "c5", "基期": 0.0, "当期": 3.0, "更早是否活跃": earlier},
    ])


@pytest.mark.parametrize("v", YES)
def test_earlier_active_yes_words_count_as_resurrected(v):
    assert _ok(lambda: _growth_with(v))["回流"] == pytest.approx(3.0)


@pytest.mark.parametrize("v", NO)
def test_earlier_active_no_words_count_as_new(v):
    out = _ok(lambda: _growth_with(v))
    assert out["回流"] == pytest.approx(0.0)
    assert out["新增"] == pytest.approx(3.0)


@pytest.mark.parametrize("v", ["maybe", "ok", "2", "yes!", "对", "不确定", 2, 0.5])
def test_earlier_active_unknown_word_is_format_error(v):
    assert _fmt_msg(lambda: _growth_with(v)) == f"第 2 行 更早是否活跃 不是明确的是/否：{v}"


def test_earlier_active_unknown_word_cli_exit_2(tmp_path):
    p = _csv(tmp_path / "g.csv", ["实体编号", "基期", "当期", "更早是否活跃"],
             [{"实体编号": "a", "基期": "0", "当期": "3", "更早是否活跃": "maybe"}])
    code, out, err = _cli(["calc", "growth", "--input", str(p)])
    assert code == 2
    assert err == "第 1 行 更早是否活跃 不是明确的是/否：maybe\n"


# ---------- 必改 5: counter-examples that were missing ----------

def test_ratio_one_segment_zero_denominator_total_nonzero_stays_defined():
    rows = [
        {"维度": "d", "维度值": "a", "基期分子": 5, "基期分母": 10, "当期分子": 6, "当期分母": 10},
        {"维度": "d", "维度值": "b", "基期分子": 2, "基期分母": 0, "当期分子": 3, "当期分母": 5},
    ]
    out = _ok(lambda: calc.ratio(rows, mode="three_term", relative=True))
    assert out.get("已定义") is True
    assert out["closed"] is True
    b = out["rows"][1]
    assert b["基期比率"] is None
    assert b["基期权重"] == pytest.approx(0.0)
    assert b["超额倍数"] is None and b["share_defined"] is False


def test_additive_base_zero_new_item_is_reported_not_classified():
    out = _ok(lambda: calc.additive([
        {"维度": "d", "维度值": "a", "基期": 100, "当期": 110},
        {"维度": "d", "维度值": "new", "基期": 0, "当期": 50}]))
    new = out["rows"][1]
    assert new["基期占比"] == pytest.approx(0.0)
    assert new["当期占比"] == pytest.approx(50 / 160)
    assert new["超额倍数"] is None
    assert new["share_defined"] is False
    assert out["closed"] is True
    assert out["总变化量"] == pytest.approx(60.0)


def test_additive_fifty_fifty_returns_both_rows_with_equal_share():
    out = _ok(lambda: calc.additive([
        {"维度": "d", "维度值": "a", "基期": 100, "当期": 150},
        {"维度": "d", "维度值": "b", "基期": 100, "当期": 150}]))
    assert out["行数"] == 2 and len(out["rows"]) == 2
    assert [r["贡献度"] for r in out["rows"]] == [pytest.approx(0.5), pytest.approx(0.5)]
    assert [r["基期占比"] for r in out["rows"]] == [pytest.approx(0.5), pytest.approx(0.5)]
    assert [r["维度值"] for r in out["rows"]] == ["a", "b"]
    assert out["closed"] is True


def test_additive_negative_base_share_reported_as_is():
    out = _ok(lambda: calc.additive([
        {"维度": "d", "维度值": "a", "基期": -20, "当期": 10},
        {"维度": "d", "维度值": "b", "基期": 120, "当期": 130}]))
    a = out["rows"][0]
    assert a["基期占比"] == pytest.approx(-0.2)
    assert a["超额倍数"] is None
    assert a["share_defined"] is False
    assert out["closed"] is True


def test_additive_all_zero_does_not_crash_and_leaves_shares_empty():
    out = _ok(lambda: calc.additive([{"维度": "d", "维度值": "a", "基期": 0, "当期": 0}]))
    r = out["rows"][0]
    assert r["贡献度"] is None and r["基期占比"] is None and r["当期占比"] is None


# ---------- 建议: ambiguity, dead code ----------

def test_both_header_sets_present_is_reported_not_silently_picked():
    row = {"维度": "d", "维度值": "a", "维度1": "x", "维度值1": "p", "维度2": "y", "维度值2": "q", "基期": 1, "当期": 2}
    assert _fmt_msg(lambda: calc.additive([row])) == (
        "表头有歧义：同时满足两套表头（维度1/维度值1/维度2/维度值2/基期/当期 与 维度/维度值/基期/当期），请只保留其中一套")


def test_second_order_both_header_sets_present_is_reported():
    row = {"维度": "d", "维度值": "a", "窗口1基期": 1, "窗口1当期": 2, "窗口2基期": 1, "窗口2当期": 2,
           "A侧基期": 1, "A侧当期": 2, "B侧基期": 1, "B侧当期": 2}
    msg = _fmt_msg(lambda: calc.second_order([row]))
    assert msg.startswith("表头有歧义：同时满足两套表头（")


def test_unused_strip_constant_removed():
    assert not hasattr(calc, "_STRIP")
    src = Path(calc.__file__).read_text(encoding="utf-8")
    assert "top1_key" not in src and "dominant_factor" not in src and "larger_effect" not in src


def test_no_english_sentence_errors_left_in_calc_source():
    src = Path(calc.__file__).read_text(encoding="utf-8")
    for needle in ("missing required", "empty table", "non-numeric", "blank cell", "fully blank", "unknown calc kind",
                   "must be three_term", "requires --mode", "duplicate 因子名称", "row missing"):
        assert needle not in src, needle
