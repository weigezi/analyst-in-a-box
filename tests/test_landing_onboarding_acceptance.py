"""Acceptance tests for continuous-landing onboarding path (fictional data only).

Covers:
(a) onboarding via landing emits clearly fewer questions than old init on the same table;
(b) previously rejected question categories are suppressed on the same table with explicit evidence;
(c) every emitted question carries structured evidence fields, and check_questions flags missing evidence;
(d) source enum alignment across workspace, validate, knowledge, and assemble.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pandas as pd
import pytest

from aib import intake, validate, workspace
from aib.workspace import Workspace

# Observed legacy init question count on the fictional table below at base commit 60f073a:
# ['main_table', 'date_column', 'unit_price', 'sum_columns', 'measure_columns',
#  'order_id', 'template', 'north_star', 'dimensions', 'single_point_share', 'reversal_column']
LEGACY_INIT_QUESTION_COUNT = 11


def _write_fictional_sales(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    d0 = dt.date(2025, 1, 1)
    i = 0
    for day_off in range(90):
        day = d0 + dt.timedelta(days=day_off)
        if day.weekday() == 5:
            continue
        i += 1
        rows.append(
            {
                "tx_id": i,
                "order_date": day.isoformat(),
                "ship_date": (day + dt.timedelta(days=2)).isoformat(),
                "region": ["North", "South", "East", "West"][i % 4],
                "channel": ["Web", "App", "Store"][i % 3],
                "segment": ["Retail", "Wholesale"][i % 2],
                "category": ["Bread", "Pastry", "Drink", "Snack"][i % 4],
                "cancel_flag": 1 if i % 10 == 0 else 0,
                "net_sales": 100.0 + (i % 7) * 15.0,
                "gross_sales": 120.0 + (i % 7) * 15.0,
                "discount_amt": 20.0,
                "tax_amt": 8.0 + (i % 5),
                "shipping_fee": 5.0 + (i % 3),
                "unit_qty": 2 + (i % 6),
                "item_count": 1 + (i % 4),
                "refund_amt": 10.0 if i % 10 == 0 else 0.0,
                "cost_amt": 60.0 + (i % 7) * 8.0,
                "margin_amt": 40.0 + (i % 7) * 7.0,
            }
        )
    csv_path = folder / "fictional_sales.csv"
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    return csv_path


def test_onboarding_emits_clearly_fewer_questions_than_legacy_init(tmp_path):
    csv_path = _write_fictional_sales(tmp_path / "data")
    ws = tmp_path / "ws"
    out = intake.init([csv_path], ws, lang="en")

    # Landing markers and materials registry are created by onboarding.
    assert (ws / "landing.json").is_file()
    assert (ws / "materials.json").is_file()

    old_count = LEGACY_INIT_QUESTION_COUNT
    new_count = len(out["questions"])
    assert old_count == 11
    assert new_count <= 5, f"expected <= 5 onboarding questions, got {new_count}: {[q['id'] for q in out['questions']]}"
    assert new_count < old_count // 2, f"expected sharp drop from {old_count}, got {new_count}"

    # Legacy questionnaire dump items must not be emitted.
    qids = {q["id"] for q in out["questions"]}
    for retired in ("main_table", "template", "single_point_share", "reversal_column", "unit_price", "sum_columns", "measure_columns"):
        assert retired not in qids


def test_rejected_categories_suppressed_on_same_table_with_evidence(tmp_path):
    from aib import knowledge

    csv_path = _write_fictional_sales(tmp_path / "data")
    ws = tmp_path / "ws"

    first = intake.init([csv_path], ws, lang="en")
    first_cats = {q.get("category") or q["id"] for q in first["questions"]}
    assert "date_column" in first_cats
    assert "dimensions" in first_cats

    # User rejects date_column and dimensions on this table.
    knowledge.record_rejection(
        ws,
        category="date_column",
        table="fictional_sales",
        quote="Do not ask date column again for fictional_sales",
    )
    knowledge.record_rejection(
        ws,
        category="dimensions",
        table="fictional_sales",
        quote="Skip dimension questions on fictional_sales",
    )

    second = intake.init([csv_path], ws, lang="en")
    second_cats = {q.get("category") or q["id"] for q in second["questions"]}
    assert "date_column" not in second_cats
    assert "dimensions" not in second_cats

    suppressed = second.get("suppressed_questions") or []
    by_cat = {row["category"]: row for row in suppressed}
    assert "date_column" in by_cat
    assert "dimensions" in by_cat
    assert by_cat["date_column"]["reason"] == "suppressed by prior rejection"
    assert by_cat["dimensions"]["reason"] == "suppressed by prior rejection"

    # check_questions also flags a candidate question in a rejected category.
    mat_rel = json.loads((ws / "materials.json").read_text(encoding="utf-8"))[0]["path"]
    chk = knowledge.check_questions(
        ws,
        questions=[
            {
                "id": "q_rej_date",
                "category": "date_column",
                "table": "fictional_sales",
                "question": "Which date column should we use?",
                "evidence": {
                    "material": mat_rel,
                    "table": "fictional_sales",
                    "sample_size": 77,
                    "matched_rows": 77,
                },
            }
        ],
    )
    assert chk["ok"] is False
    assert any("suppressed by prior rejection" in f.get("reason", "") for f in chk["failures"])


def test_every_emitted_question_has_evidence_and_check_questions_flags_missing(tmp_path):
    from aib import knowledge

    csv_path = _write_fictional_sales(tmp_path / "data")
    ws = tmp_path / "ws"
    out = intake.init([csv_path], ws, lang="en")
    assert out["questions"], "expected at least one open question on ambiguous fictional table"

    for q in out["questions"]:
        ev = q.get("evidence")
        assert isinstance(ev, dict), f"question {q['id']} missing structured evidence dict"
        assert ev.get("material"), f"question {q['id']} missing material ref"
        assert isinstance(ev.get("sample_size"), int) and ev["sample_size"] > 0
        assert isinstance(ev.get("matched_rows"), int) and ev["matched_rows"] >= 0
        assert ev.get("table") == "fictional_sales"

    # All emitted onboarding questions must pass check_questions.
    ok_res = knowledge.check_questions(ws, questions=out["questions"])
    assert ok_res["ok"] is True, f"emitted questions failed check_questions: {ok_res}"

    # A question without evidence must be flagged (and input list is not mutated/reordered/filtered).
    bad_questions = [
        {"id": "q_no_ev", "question": "What is the target metric?"},
        {"id": "q_empty_ev", "question": "Which region matters?", "evidence": []},
    ]
    bad_res = knowledge.check_questions(ws, questions=bad_questions)
    assert bad_res["ok"] is False
    assert set(bad_res["missing_evidence"]) == {"q_no_ev", "q_empty_ev"}
    assert len(bad_questions) == 2


def test_source_enum_alignment_across_assemble_knowledge_validate(tmp_path):
    from aib import assemble, knowledge, landing_materials

    # Single shared source-kind definition: every value assemble/knowledge uses is in validate & workspace.
    assert set(assemble.SOURCE_KINDS) <= set(validate.SOURCE_KINDS)
    assert set(knowledge.SOURCE_KINDS) <= set(validate.SOURCE_KINDS)
    assert validate.SOURCE_KINDS is workspace.SOURCE_KINDS

    # End-to-end check: records assembled with all three landing source kinds pass validate.check().
    data_dir = tmp_path / "data"
    csv_path = _write_fictional_sales(data_dir)
    ws = tmp_path / "ws"
    (ws / "data").mkdir(parents=True, exist_ok=True)
    (ws / "data" / "fictional_sales.csv").write_text(csv_path.read_text(encoding="utf-8"), encoding="utf-8")
    notes = tmp_path / "metric_notes.md"
    notes.write_text("net_sales is the sum of net_sales\n", encoding="utf-8")
    landing_materials.register_materials([csv_path, notes], ws, landing=True)
    mats = json.loads((ws / "materials.json").read_text(encoding="utf-8"))
    note_mat = next(m for m in mats if m["path"].endswith("metric_notes.md"))
    probe = ws / "probe.txt"
    probe.write_text("distinct region=4\n", encoding="utf-8")

    knowledge.record(
        ws,
        {
            "id": "k_net",
            "topic": "metrics",
            "about": ["fictional_sales.net_sales"],
            "content": "net_sales = sum(net_sales)",
            "source": {"kind": "user_confirmed", "quote": "net_sales is total net sales"},
            "evidence": [f"{note_mat['path']}:1"],
            "status": "confirmed",
        },
    )
    knowledge.record(
        ws,
        {
            "id": "k_qty",
            "topic": "metrics",
            "about": ["fictional_sales.unit_qty"],
            "content": "unit_qty = sum(unit_qty)",
            "source": {"kind": "material", "material": note_mat["id"], "where": "1"},
            "evidence": [f"{note_mat['path']}:1"],
            "status": "confirmed",
        },
    )
    knowledge.record(
        ws,
        {
            "id": "k_region",
            "topic": "conventions",
            "about": ["fictional_sales.region"],
            "content": "region is a cut dimension",
            "source": {"kind": "data_inferred", "probe": "probe.txt"},
            "evidence": ["probe.txt:1"],
            "status": "inferred",
        },
    )

    res = assemble.assemble(
        ws,
        {
            "table": "fictional_sales",
            "date": "order_date",
            "metric": "net_sales",
            "dimensions": ["region"],
        },
    )
    assert res["ok"] is True
    chk = validate.check(Workspace(ws))
    assert chk["problems"] == []
    by_kind = chk["provenance"]["by_kind"]
    for kind in ("user_confirmed", "material", "data_inferred"):
        assert kind in by_kind, f"expected {kind} in provenance by_kind: {by_kind}"


def test_main_table_question_lists_tables_flat_without_prepick(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    orders = data_dir / "fictional_orders.csv"
    orders.write_text(
        "order_date,store_code,amount\n"
        "2026-01-01,S1,100\n"
        "2026-01-02,S2,200\n",
        encoding="utf-8",
    )
    stores = data_dir / "fictional_stores.csv"
    stores.write_text(
        "store_code,city\n"
        "S1,North\n"
        "S2,South\n",
        encoding="utf-8",
    )
    ws = tmp_path / "ws"
    out = intake.init([orders, stores], ws, lang="en")
    q = next((x for x in out["questions"] if x.get("id") == "main_table"), None)
    assert q is not None, "expected main_table question when multiple tables are provided"
    assert "suggested" not in q, f"main_table question must not pre-pick a table: {q}"
    assert "default" not in q, f"main_table question must not carry a default: {q}"
    assert set(q["options"]) == {"fictional_orders", "fictional_stores"}
    assert "Is '" not in q["question"]
