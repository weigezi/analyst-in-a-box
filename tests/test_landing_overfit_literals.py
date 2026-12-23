"""Counterexamples for onboarding (fictional data only): change a literal.

Table names, column names, the language, and enum values (source kinds) are swapped for other literals that mean the
same thing. Nothing may depend on a hard-coded name or an English word.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd
import pytest

from aib import intake

PREPICK_KEYS = ("suggested", "default", "recommended", "preselected", "answer", "selected")


def _base_frame(n: int = 60) -> pd.DataFrame:
    """Fictional orders: one id, one date, two words columns, three numbers (one mostly zero)."""
    d0 = dt.date(2025, 1, 1)
    rows = []
    for i in range(1, n + 1):
        rows.append(
            {
                "tx_id": i,
                "order_date": (d0 + dt.timedelta(days=i)).isoformat(),
                "region": ["North", "South", "East", "West"][i % 4],
                "channel": ["Web", "App", "Store"][i % 3],
                "net_sales": 100.0 + (i % 7) * 15.0,
                "unit_qty": 2 + (i % 6),
                "refund_amt": 10.0 if i % 10 == 0 else 0.0,
            }
        )
    return pd.DataFrame(rows)


def _init(df: pd.DataFrame, root: Path, name: str = "fictional_sales.csv", lang: str = "en") -> dict:
    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    df.to_csv(path, index=False)
    return intake.init([path], root / "ws", lang=lang)


def _ids(out: dict) -> list[str]:
    return [q["id"] for q in out["questions"]]

import json

from aib import assemble, knowledge, landing_materials, validate, workspace
from aib.workspace import Workspace

ZH_COLUMNS = {
    "tx_id": "流水号",
    "order_date": "日期",
    "region": "地区",
    "channel": "渠道",
    "net_sales": "净额",
    "unit_qty": "件数",
    "refund_amt": "退款",
}


@pytest.mark.parametrize(
    "file_name,table",
    [
        ("ledger_xyz.csv", "ledger_xyz"),
        ("Q3-ledger v2.csv", "Q3_ledger_v2"),
        ("销售明细.csv", "销售明细"),
        ("ventas_diarias.csv", "ventas_diarias"),
    ],
)
def test_table_name_literals_do_not_change_questions_and_are_kept_in_evidence(tmp_path, file_name, table):
    base = _init(_base_frame(), tmp_path / "base")
    out = _init(_base_frame(), tmp_path / "var", name=file_name)
    assert [(q["id"], q["category"]) for q in out["questions"]] == [(q["id"], q["category"]) for q in base["questions"]]
    for q in out["questions"]:
        assert q["evidence"]["table"] == table
        assert q["table"] == table
        assert q["evidence"]["material"].endswith(Path(file_name).suffix) or file_name.split(".")[0] in q["evidence"]["material"]
    assert out["main"] == table


def test_other_language_column_names_follow_into_the_evidence(tmp_path):
    base = _init(_base_frame(), tmp_path / "base")
    out = _init(_base_frame().rename(columns=ZH_COLUMNS), tmp_path / "var", lang="zh")
    assert _ids(out) == _ids(base)
    for qb, qn in zip(base["questions"], out["questions"]):
        assert set(qn["evidence"]["columns"]) == {ZH_COLUMNS[c] for c in qb["evidence"]["columns"]}
        assert set(qn["options"]) == {ZH_COLUMNS[c] for c in qb["options"]}
        for key in PREPICK_KEYS:
            assert key not in qn


def test_switching_language_changes_the_wording_only(tmp_path):
    en = _init(_base_frame(), tmp_path / "en", lang="en")
    zh = _init(_base_frame(), tmp_path / "zh", lang="zh")
    assert [(q["id"], q["category"]) for q in en["questions"]] == [(q["id"], q["category"]) for q in zh["questions"]]
    for qe, qz in zip(en["questions"], zh["questions"]):
        assert qe["options"] == qz["options"]
        assert qe["evidence"]["columns"] == qz["evidence"]["columns"]
        assert qe["evidence"]["sample_size"] == qz["evidence"]["sample_size"]
        assert qe["evidence"]["matched_rows"] == qz["evidence"]["matched_rows"]
        assert qe["question"] != qz["question"]


def _stored_records(ws: Path) -> list[dict]:
    text = (ws / "knowledge" / "records.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def test_every_source_kind_literal_is_stored_as_given_and_never_confirms_by_itself(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    note = tmp_path / "notes.md"
    note.write_text("a fictional note\n", encoding="utf-8")
    landing_materials.register_materials([note], ws, landing=True)
    (ws / "probe.txt").write_text("distinct region=4\n", encoding="utf-8")
    mat = json.loads((ws / "materials.json").read_text(encoding="utf-8"))[0]
    # every value of the shared enum, read from the module (not typed here), plus literals that mean the same
    # thing but are spelled differently or in another language
    kinds = list(workspace.SOURCE_KINDS) + ["user-confirmed", "User Confirmed", "analyst note", "材料", "数据推断"]
    for i, kind in enumerate(kinds):
        knowledge.record(
            ws,
            {"id": f"with_status_{i}", "topic": "conventions", "about": ["t.c"], "content": "x",
             "source": {"kind": kind, "material": mat["id"], "where": "1", "probe": "probe.txt"},
             "evidence": [f"{mat['path']}:1", "probe.txt:1"], "status": "pending-x"},
        )
        knowledge.record(
            ws,
            {"id": f"no_status_{i}", "topic": "conventions", "about": ["t.c"], "content": "x",
             "source": {"kind": kind, "material": mat["id"], "where": "1", "probe": "probe.txt"},
             "evidence": [f"{mat['path']}:1", "probe.txt:1"]},
        )
    rows = {r["id"]: r for r in _stored_records(ws)}
    assert len(rows) == 2 * len(kinds)
    for i, kind in enumerate(kinds):
        assert rows[f"with_status_{i}"]["source"]["kind"] == kind
        assert rows[f"with_status_{i}"]["status"] == "pending-x"
        assert rows[f"no_status_{i}"]["source"]["kind"] == kind
        assert rows[f"no_status_{i}"]["status"] is None, f"{kind}: a missing status must stay missing"


def _assembled(root: Path, df: pd.DataFrame, file_name: str, table: str, date: str, metric: str, dim: str):
    _init(df, root, name=file_name)
    ws = root / "ws"
    (ws / "data").mkdir(parents=True, exist_ok=True)
    (ws / "data" / f"{table}.csv").write_text(df.to_csv(index=False), encoding="utf-8")
    res = assemble.assemble(ws, {"table": table, "date": date, "metric": metric, "dimensions": [dim]})
    return ws, res


@pytest.mark.parametrize(
    "file_name,table,cols",
    [
        ("sales_ledger.csv", "sales_ledger", {"order_date": "booked_on", "net_sales": "amt_x", "region": "area_q"}),
        ("销售明细.csv", "销售明细", {"order_date": "日期", "net_sales": "净额", "region": "地区"}),
    ],
)
def test_assemble_uses_the_names_it_is_given_and_guesses_none(tmp_path, file_name, table, cols):
    base_ws, base_res = _assembled(tmp_path / "base", _base_frame(), "sales_ledger.csv", "sales_ledger",
                                   "order_date", "net_sales", "region")
    ws, res = _assembled(tmp_path / "var", _base_frame().rename(columns=cols), file_name, table,
                         cols["order_date"], cols["net_sales"], cols["region"])
    assert base_res["ok"] is True and res["ok"] is True, (base_res, res)
    assert res["date"] == cols["order_date"]
    text = " ".join((ws / n).read_text(encoding="utf-8") for n in ("model.yaml", "project.yaml"))
    assert cols["net_sales"] in text and cols["region"] in text
    for guess in ("order_id", "currency", "revenue"):
        assert guess not in text, f"assemble must not fill in a guessed name or unit: {guess}"
    # whatever validate says about the baseline names, it says the same about the swapped ones
    def norm(problems, metric):
        return sorted(p.replace(metric, "<metric>") for p in problems)
    assert norm(validate.check(Workspace(ws))["problems"], cols["net_sales"]) == norm(
        validate.check(Workspace(base_ws))["problems"], "net_sales"
    )
