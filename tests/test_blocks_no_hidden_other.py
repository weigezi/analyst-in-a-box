"""Which values to keep is the AI's call, never the script's; what is merged is never hidden.

Pure fictional data: 30 cities whose long tail (20 cities) carries 40% of the net change.

- no keep given: every value is kept, nothing is merged;
- keep given: it must be a positive integer, else an error that names the parameter and the value (exit code 2);
- keep given and a tail is merged: the merged step carries its share of the net change, how many values went
  into it, and the full list of those values with their own numbers.
"""

from __future__ import annotations

import math
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import c4support as c4  # noqa: E402
from aib import cli, defaults, waterfall
from aib.workspace import Workspace

BASE, CUR, pair, write_ws = c4.BASE, c4.CUR, c4.pair, c4.write_ws

AIB_DIR = Path(waterfall.__file__).parent

# 10 big cities (600) + 18 small ones up (+24 each) + 2 small ones down (-16 each): the tail of 20 adds up to 400 of 1000.
HEAD = [90, 80, 70, 65, 60, 55, 50, 45, 43, 42]
TAIL = [24] * 18 + [-16] * 2
CITIES = [(f"city{i:02d}", float(d)) for i, d in enumerate(HEAD + TAIL)]
NET = float(sum(HEAD) + sum(TAIL))
TAIL_KEYS = [k for k, _ in CITIES[10:]]


def _result():
    return {
        "operator": "additive", "total_base": 3000.0, "total_cur": 3000.0 + NET, "total_delta": NET,
        "segments": [{"key": k, "delta": d} for k, d in CITIES],
    }


def _divisive_result():
    return {
        "operator": "divisive", "rate_base": 0.20, "rate_cur": 0.20,
        "segments": [{"key": k, "total": d / 1000.0} for k, d in CITIES],
    }


def _ws(tmp_path):
    df = pair([{"city": k, "amount_base": 100.0, "amount_cur": 100.0 + d} for k, d in CITIES])
    return Workspace(write_ws(tmp_path, df, explored=False))


def _plain(steps):
    return [s for s in steps if not s.get("residual")]


def test_fixture_is_what_the_card_says():
    assert len(CITIES) == 30
    assert NET == 1000.0
    assert sum(TAIL) / NET == pytest.approx(0.4)


# ---------- no keep given: everything stays, nothing is merged ----------

def test_no_keep_keeps_all_thirty_and_merges_nothing():
    wf = waterfall.contribution_steps(_result(), dimension="city")
    assert sorted(s["label_key"] for s in _plain(wf["steps"])) == sorted(k for k, _ in CITIES)
    assert [s for s in wf["steps"] if s.get("residual")] == []   # nothing merged: no other/residual step (22:06 ruling)
    assert len(wf["steps"]) == 30
    assert wf.get("keep") is None
    assert wf.get("n_members") == 30


def test_no_keep_through_dimensions_keeps_all_thirty(tmp_path):
    out = waterfall.waterfalls_for_dimensions(_ws(tmp_path), "amount", BASE, CUR, {}, ["city"])
    assert len(_plain(out[0]["steps"])) == 30
    assert [s for s in out[0]["steps"] if s.get("residual")] == []   # no other/residual step (22:06 ruling)


# ---------- keep must be a positive integer; the error names the parameter and the value ----------

@pytest.mark.parametrize("bad", [0, -1, -30])
def test_keep_zero_or_negative_is_an_error_naming_parameter_and_value(bad):
    with pytest.raises(ValueError) as e:
        waterfall.contribution_steps(_result(), dimension="city", keep=bad)
    assert str(e.value) == f"参数 keep 收到 {bad}，需要正整数"


@pytest.mark.parametrize("bad, shown", [(True, "True"), (2.5, "2.5"), ("10", "'10'")])
def test_keep_that_is_not_an_integer_is_an_error_naming_parameter_and_value(bad, shown):
    with pytest.raises(ValueError) as e:
        waterfall.contribution_steps(_result(), dimension="city", keep=bad)
    assert str(e.value) == f"参数 keep 收到 {shown}，需要正整数"


def test_dimensions_entry_rejects_bad_keep_too(tmp_path):
    with pytest.raises(ValueError) as e:
        waterfall.waterfalls_for_dimensions(_ws(tmp_path), "amount", BASE, CUR, {}, ["city"], keep=0)
    assert str(e.value) == "参数 keep 收到 0，需要正整数"


def test_dimensions_entry_rejects_bad_keep_even_when_no_dimension_is_cut(tmp_path):
    with pytest.raises(ValueError) as e:
        waterfall.waterfalls_for_dimensions(_ws(tmp_path), "amount", BASE, CUR, {}, [], keep=-2)
    assert str(e.value) == "参数 keep 收到 -2，需要正整数"


def test_bad_keep_through_the_command_line_ends_in_exit_code_2(monkeypatch, capsys):
    def boom(a):
        waterfall.contribution_steps(_result(), dimension="city", keep=0)

    monkeypatch.setattr(cli, "cmd_formation", boom)
    code = cli.main(["formation", "--workspace", "nowhere"])
    err = capsys.readouterr().err
    assert code == 2
    assert "参数 keep 收到 0，需要正整数" in err


# ---------- keep given: the merged step is expandable and carries its evidence ----------

def test_merged_step_lists_every_merged_value_with_its_own_number():
    wf = waterfall.contribution_steps(_result(), dimension="city", keep=10)
    res = wf["steps"][-1]
    assert len(_plain(wf["steps"])) == 10
    assert res["others"] == 20
    merged = res.get("merged")
    assert isinstance(merged, list) and len(merged) == 20
    assert sorted(m["key"] for m in merged) == sorted(TAIL_KEYS)
    by_key = dict(CITIES)
    for m in merged:
        assert m["value"] == pytest.approx(by_key[m["key"]])


def test_merged_list_adds_up_to_the_merged_step():
    wf = waterfall.contribution_steps(_result(), dimension="city", keep=10)
    res = wf["steps"][-1]
    assert math.fsum(m["value"] for m in res.get("merged", [])) == pytest.approx(res["value"])
    assert res["value"] == pytest.approx(sum(TAIL))
    assert [m["key"] for m in res.get("merged", [])] == res["keys"]


def test_merged_step_carries_its_share_of_the_total_as_evidence():
    wf = waterfall.contribution_steps(_result(), dimension="city", keep=10)
    res = wf["steps"][-1]
    assert res["share_of_net"] == pytest.approx(0.4)
    merged = res.get("merged", [])
    assert len(merged) == 20
    for m in merged:
        assert m.get("share_of_net") == pytest.approx(m["value"] / NET)
    assert math.fsum(m.get("share_of_net", 0.0) for m in merged) == pytest.approx(res["share_of_net"])


def test_result_says_what_was_asked_and_how_many_values_there_were():
    wf = waterfall.contribution_steps(_result(), dimension="city", keep=10)
    assert wf.get("keep") == 10
    assert wf.get("n_members") == 30
    assert wf["parts_closed"] is True and wf["shares_sum_to_one"] is True


@pytest.mark.parametrize("keep", [30, 31, 500])
def test_keep_at_or_above_the_number_of_values_merges_nothing(keep):
    wf = waterfall.contribution_steps(_result(), dimension="city", keep=keep)
    assert len(_plain(wf["steps"])) == 30
    assert [s for s in wf["steps"] if s.get("residual")] == []   # no other/residual step (22:06 ruling)
    assert len(wf["steps"]) == 30


def test_merged_values_of_a_rate_cut_are_listed_too():
    wf = waterfall.contribution_steps(_divisive_result(), dimension="city", keep=10)
    res = wf["steps"][-1]
    merged = res.get("merged", [])
    assert len(merged) == 20
    by_key = {k: d / 1000.0 for k, d in CITIES}
    for m in merged:
        assert m["value"] == pytest.approx(by_key[m["key"]])


def test_merged_values_from_a_real_workspace_match_each_cities_own_change(tmp_path):
    out = waterfall.waterfalls_for_dimensions(_ws(tmp_path), "amount", BASE, CUR, {}, ["city"], keep=10)
    res = out[0]["steps"][-1]
    merged = res.get("merged", [])
    assert sorted(m["key"] for m in merged) == sorted(TAIL_KEYS)
    by_key = dict(CITIES)
    for m in merged:
        assert m["value"] == pytest.approx(by_key[m["key"]])
    assert res["share_of_net"] == pytest.approx(0.4)
    assert out[0].get("keep") == 10


# ---------- no hidden default N anywhere ----------

# explanation_cells.py is report rendering (owner: 报告与图); its keep=4 is handed over, not changed here.
OTHER_OWNER = {"explanation_cells.py"}
_NUMERIC_KNOB = re.compile(r"\b(keep|top_k|top_n|topn|n_keep|keep_top)\b\s*(:\s*[\w\s|\[\]\.]+)?=\s*[1-9]")


def test_no_numeric_default_for_how_many_to_keep_in_the_engine():
    hits = []
    for path in sorted(AIB_DIR.rglob("*.py")):
        if path.name in OTHER_OWNER:
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if _NUMERIC_KNOB.search(line):
                hits.append(f"{path.relative_to(AIB_DIR)}:{n}: {line.strip()}")
    assert hits == []


def test_defaults_py_has_no_param_that_truncates_a_list():
    names = list(defaults.PARAMS) + [n for n in dir(defaults) if n.isupper()]
    assert [n for n in names if re.search(r"(top|keep|max_(values|members|items|dim))", n, re.I)] == []
