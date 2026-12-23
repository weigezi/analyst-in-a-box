"""Follow-up to calc entry: no silent method default; growth blanks are format errors."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pytest

from aib import calc
from aib.calc import CalcFormatError


def _cli(argv):
    from aib import cli
    from contextlib import redirect_stdout, redirect_stderr

    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def _write_csv(path: Path, headers, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=headers)
        w.writeheader()
        for r in rows:
            w.writerow(r)
    return path


MUL_ROWS = [
    {"因子名称": "x", "基期": 10.0, "当期": 12.0},
    {"因子名称": "z", "基期": 2.0, "当期": 3.0},
]


# ---------- 1. multiplicative: method required, no silent default ----------

def test_multiplicative_python_requires_method():
    with pytest.raises(CalcFormatError) as ei:
        calc.multiplicative(MUL_ROWS)
    msg = str(ei.value.message if hasattr(ei.value, "message") else ei.value)
    assert "method" in msg.lower()


def test_multiplicative_python_rejects_none_method():
    with pytest.raises(CalcFormatError) as ei:
        calc.multiplicative(MUL_ROWS, method=None)
    assert "method" in str(ei.value).lower()


def test_multiplicative_with_explicit_method_keeps_method_in_output():
    out = calc.multiplicative(MUL_ROWS, method="shapley")
    assert out["method"] == "shapley"
    assert out["closed"] is True
    assert out["基期总值"] == pytest.approx(20.0)
    assert out["当期总值"] == pytest.approx(36.0)


def test_multiplicative_cli_missing_method_exit_2(tmp_path):
    path = _write_csv(
        tmp_path / "mul.csv",
        ["因子名称", "基期", "当期"],
        [
            {"因子名称": "x", "基期": "10", "当期": "12"},
            {"因子名称": "z", "基期": "2", "当期": "3"},
        ],
    )
    code, out, err = _cli(["calc", "multiply", "--input", str(path)])
    text = (out + err).lower()
    assert code == 2
    assert "method" in text


def test_multiplicative_cli_explicit_auto(tmp_path):
    path = _write_csv(
        tmp_path / "mul2.csv",
        ["因子名称", "基期", "当期"],
        [
            {"因子名称": "x", "基期": "10", "当期": "12"},
            {"因子名称": "z", "基期": "2", "当期": "3"},
        ],
    )
    code, out, err = _cli(["calc", "multiply", "--input", str(path), "--method", "auto"])
    assert code == 0, err or out
    obj = json.loads(out)
    assert obj["method"] in ("lmdi", "shapley", "auto") or obj["method"] == "lmdi"
    # positive factors -> auto resolves to lmdi; output reports method actually used
    assert obj["method"] == "lmdi"
    assert obj["closed"] is True


# ---------- 2. growth: blanks are format errors; 0 means inactive ----------

def test_growth_blank_base_is_format_error():
    with pytest.raises(CalcFormatError) as ei:
        calc.growth([
            {"实体编号": "c1", "基期": 10.0, "当期": 12.0},
            {"实体编号": "c2", "基期": None, "当期": 8.0},
        ])
    msg = str(ei.value)
    assert "基期" in msg
    assert "2" in msg


def test_growth_blank_cur_is_format_error_cli(tmp_path):
    path = _write_csv(
        tmp_path / "g_blank.csv",
        ["实体编号", "基期", "当期"],
        [
            {"实体编号": "c1", "基期": "10", "当期": "12"},
            {"实体编号": "c2", "基期": "10", "当期": ""},
        ],
    )
    code, out, err = _cli(["calc", "growth", "--input", str(path)])
    text = out + err
    assert code == 2
    assert "当期" in text
    assert "2" in text


def test_growth_zero_means_inactive_closes():
    # 0 = inactive (not blank). c3 churned, c4 new, c5 resurrected when earlier column present.
    out = calc.growth([
        {"实体编号": "c1", "基期": 10.0, "当期": 12.0, "更早是否活跃": False},
        {"实体编号": "c2", "基期": 10.0, "当期": 8.0, "更早是否活跃": False},
        {"实体编号": "c3", "基期": 5.0, "当期": 0.0, "更早是否活跃": False},
        {"实体编号": "c4", "基期": 0.0, "当期": 4.0, "更早是否活跃": False},
        {"实体编号": "c5", "基期": 0.0, "当期": 3.0, "更早是否活跃": True},
    ])
    assert out["closed"] is True
    assert out["新增"] == pytest.approx(4.0)
    assert out["回流"] == pytest.approx(3.0)
    assert out["回流_defined"] is True


def test_growth_earlier_column_blank_is_format_error():
    with pytest.raises(CalcFormatError) as ei:
        calc.growth([
            {"实体编号": "c1", "基期": 10.0, "当期": 12.0, "更早是否活跃": True},
            {"实体编号": "c2", "基期": 0.0, "当期": 4.0, "更早是否活跃": None},
        ])
    msg = str(ei.value)
    assert "更早是否活跃" in msg
    assert "2" in msg


def test_growth_without_earlier_column_回流_undefined():
    out = calc.growth([
        {"实体编号": "c1", "基期": 10.0, "当期": 12.0},
        {"实体编号": "c2", "基期": 10.0, "当期": 8.0},
        {"实体编号": "c3", "基期": 5.0, "当期": 0.0},
        {"实体编号": "c4", "基期": 0.0, "当期": 4.0},
    ])
    assert out["回流_defined"] is False
    assert out["回流"] is None
    assert out["closed"] is True
    # without earlier info, c4 counts as 新增 (ops default)
    assert out["新增"] == pytest.approx(4.0)
    assert "留存" in out and "扩张" in out and "收缩" in out and "流失" in out
