"""A column with exactly one distinct value is constant: that is arithmetic, not a judgement.

Evidence names it (`constant_columns`, and `constant: true` on its profile entry) and it is never offered as the parent
or the child of a "belongs to" (hierarchy) question: every value of every other column sits under its one value, so
it would produce one question per column and mean nothing. Other categories are left exactly as they were.

Every table is invented here (nothing is read from outside tmp_path); no real table or column name is used.
"""

import numpy as np
import pandas as pd
import pytest

from aib import cli, draft, intake

OTHERS = [f"grp{i}" for i in range(1, 9)]


def _table(path, const_value="alpha", const_name="site", nulls=0):
    rng = np.random.default_rng(7)
    n = 400
    city = rng.integers(0, 6, n)
    df = pd.DataFrame({"day": pd.date_range("2025-01-01", periods=n), "order_no": np.arange(n),
                       const_name: const_value, "city": [f"c{x}" for x in city],
                       "region": [f"r{x // 3}" for x in city], "paid": rng.normal(50, 5, n).round(2)})
    for g in OTHERS:
        df[g] = [f"{g}_{x}" for x in rng.integers(0, 4, n)]
    if nulls:
        df.loc[: nulls - 1, const_name] = None
    df.to_csv(path, index=False)
    return path


def test_belongs_to_leaves_out_a_constant_column_in_both_roles():
    df = pd.DataFrame({"country": ["x"] * 6, "city": list("aabbcc"), "region": ["n", "n", "n", "n", "s", "s"]})
    pairs = {(f["child"], f["parent"]) for f in draft.belongs_to_candidates(df, ["country", "city", "region"])}
    assert pairs == {("city", "region")}, pairs


def test_a_constant_column_with_empty_cells_is_still_constant():
    df = pd.DataFrame({"country": ["x", None, "x", "x", None, "x"], "city": list("aabbcc")})
    assert draft.belongs_to_candidates(df, ["country", "city"]) == []


def test_init_names_the_constant_column_in_the_evidence(tmp_path):
    d = intake.init([_table(tmp_path / "t.csv")], tmp_path / "ws", lang="en")
    assert d["constant_columns"] == [{"table": "t", "column": "site", "value": "alpha", "rows": 400}]
    prof = {p["column"]: p for p in d["joined_profile"]}
    assert prof["site"]["constant"] is True and "constant" not in prof["city"]
    assert not any("site" in (f["child"], f["parent"]) for f in d["belongs_to"])
    assert {"child": "city", "parent": "region"}.items() <= next(f for f in d["belongs_to"] if f["child"] == "city").items()


def test_no_constant_column_means_empty_evidence(tmp_path):
    df = pd.read_csv(_table(tmp_path / "t.csv"))
    df["site"] = [f"s{i % 3}" for i in range(len(df))]    # the same column, now with three values
    df.to_csv(tmp_path / "u.csv", index=False)
    d = intake.init([tmp_path / "u.csv"], tmp_path / "ws", lang="en")
    assert d["constant_columns"] == []


def test_confirm_asks_no_level_question_for_the_constant_column(tmp_path):
    ws = tmp_path / "ws"
    intake.init([_table(tmp_path / "t.csv")], ws, lang="en")
    answers = {"date_column": "day", "order_id": "order_no", "measure_columns": ["paid"], "measure_roles": {"paid": "amount"},
               "template": "orders", "north_star": "paid", "dimensions": ["site", "city", "region", *OTHERS]}
    with pytest.raises(intake.NeedsAnswers) as e:
        intake.confirm(ws, answers)
    belongs = [i for i in e.value.ids if i.startswith("belongs:")]
    assert belongs == ["belongs:city>region"], belongs


def test_cli_init_prints_the_constant_columns(tmp_path, capsys):
    import json
    cli.main(["init", str(_table(tmp_path / "t.csv")), "--workspace", str(tmp_path / "ws"), "--lang", "en"])
    out = json.loads(capsys.readouterr().out)
    assert [c["column"] for c in out["constant_columns"]] == ["site"]
