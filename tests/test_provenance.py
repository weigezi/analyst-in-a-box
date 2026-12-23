"""C1: one trust scale; inferred/default source kinds; quotes; ACCEPT_ALL_CONFIRMS=false."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import draft, evolve, intake, netpage, workspace
from aib.workspace import Workspace


def _write_single_table_ws(tmp: Path, answers: dict | None = None) -> Path:
    """Minimal single-table draft + confirm path used by several C1 cases."""
    data = tmp / "orders.csv"
    pd.DataFrame({
        "order_id": [f"o{i}" for i in range(20)],
        "order_date": ["2026-10-01"] * 10 + ["2026-10-08"] * 10,
        "channel": (["web", "app"] * 10),
        "revenue": [100.0] * 20,
    }).to_csv(data, index=False)
    ws = tmp / "ws"
    draft.init(data, ws, lang="en")
    dj = json.loads((ws / "draft.json").read_text(encoding="utf-8"))
    base = {
        "date_column": "order_date",
        "dimensions": ["channel"],
        "order_id": "order_id",
        "template": "orders",
        "north_star": "revenue",
    }
    for q in dj["questions"]:
        if q["id"].startswith("role:"):
            col = q["column"]
            base[q["id"]] = "amount" if col == "revenue" else "ignore"
        if q["id"].startswith("name:"):
            base[q["id"]] = q.get("suggested") or q["column"]
    if answers:
        base.update(answers)
    draft.confirm(ws, base, today=__import__("datetime").date(2026, 10, 1))
    return ws


# ----- source kinds and tiers -----

def test_source_kinds_include_inferred_and_default():
    assert "inferred" in workspace.SOURCE_KINDS
    assert "default" in workspace.SOURCE_KINDS


def test_inference_kinds_include_inferred():
    assert "inferred" in netpage.INFERENCE_KINDS


@pytest.mark.parametrize(
    "kind,status,tier",
    [
        ("inferred", "proposed", "inference"),
        ("user", "confirmed", "fact"),
        ("default", "proposed", "confirm"),
        ("inferred", "proposed", "inference"),  # outside-network candidate shape
        ("user", "confirmed", "fact"),  # confirmed candidate/finding
        ("inferred", "retired", "retired"),
        ("data", "retired", "retired"),
    ],
)
def test_tier_mapping_rows(kind, status, tier):
    rec = {"source": {"kind": kind}, "status": status}
    if kind == "user":
        rec["source"]["quote"] = "q"
    assert netpage.tier_of(rec) == tier


def test_inferred_confirmed_stays_inference():
    """Existing rule: inference kind stays inference even when marked confirmed."""
    assert netpage.tier_of({"source": {"kind": "inferred"}, "status": "confirmed"}) == "inference"


def test_accept_all_confirms_default_false():
    assert workspace.ACCEPT_ALL_CONFIRMS is False


def test_accepted_status_respects_switch():
    assert workspace.accepted_status(via="bulk_accept") == "proposed"
    assert workspace.accepted_status(via="picked") == "confirmed"
    # flip temporarily
    old = workspace.ACCEPT_ALL_CONFIRMS
    try:
        workspace.ACCEPT_ALL_CONFIRMS = True
        assert workspace.accepted_status(via="bulk_accept") == "confirmed"
    finally:
        workspace.ACCEPT_ALL_CONFIRMS = old


# ----- unknown / don't know → default -----

def test_single_point_share_options_include_unknown():
    qs = draft.questions(
        [{"column": "order_date", "shape": "date", "distinct": 10, "examples": ["2026-01-01"], "nulls": 0},
         {"column": "channel", "shape": "category", "distinct": 3, "examples": ["web"], "nulls": 0},
         {"column": "revenue", "shape": "number", "distinct": 20, "examples": ["10"], "nulls": 0, "filled": 20}],
        [],
        lang="en",
        quiet=[],
    )
    sp = next(q for q in qs if q["id"] == "single_point_share")
    assert "unknown" in sp["options"] or any(
        (isinstance(o, dict) and o.get("value") == "unknown") or o == "unknown" for o in sp["options"]
    )


def test_unknown_single_point_share_stores_default_proposed(tmp_path):
    ws = _write_single_table_ws(tmp_path, {"single_point_share": "unknown"})
    rules = yaml.safe_load((ws / "rules.yaml").read_text(encoding="utf-8"))
    p = rules["params"]["single_point_min_share"]
    assert p["value"] == 0.5
    assert p["source"]["kind"] == "default"
    assert "not answered" in (p["source"].get("note") or "")
    assert p["status"] == "proposed"


def test_missing_single_point_share_stores_default_proposed(tmp_path):
    ws = _write_single_table_ws(tmp_path, {})  # no single_point_share key
    rules = yaml.safe_load((ws / "rules.yaml").read_text(encoding="utf-8"))
    p = rules["params"]["single_point_min_share"]
    assert p["value"] == 0.5
    assert p["source"]["kind"] == "default"
    assert p["status"] == "proposed"


def test_picked_single_point_share_is_user_confirmed_with_auto_quote(tmp_path):
    ws = _write_single_table_ws(tmp_path, {"single_point_share": 0.6})
    rules = yaml.safe_load((ws / "rules.yaml").read_text(encoding="utf-8"))
    p = rules["params"]["single_point_min_share"]
    assert p["value"] == 0.6
    assert p["source"]["kind"] == "user"
    assert p["status"] == "confirmed"
    assert p["source"].get("quote")
    assert p["source"].get("quote_auto") is True


def test_bulk_accept_threshold_is_default_when_switch_false(tmp_path):
    ws = _write_single_table_ws(tmp_path, {
        "single_point_share": 0.5,
        "_via": {"single_point_share": "bulk_accept"},
    })
    rules = yaml.safe_load((ws / "rules.yaml").read_text(encoding="utf-8"))
    p = rules["params"]["single_point_min_share"]
    assert p["source"]["kind"] == "default"
    assert p["status"] == "proposed"


# ----- quote required -----

def test_evolve_apply_refuses_empty_quote(tmp_path):
    ws = _write_single_table_ws(tmp_path, {"single_point_share": 0.5})
    with pytest.raises(evolve.QuoteRequired) as ei:
        evolve.apply(ws, {
            "type": "add_mechanism",
            "quote": "",
            "entry": {"claim": {"en": "x", "zh": "x"}, "direction": "lower", "metrics": ["revenue"]},
        })
    assert ei.value.error_id == "quote_required"


def test_check_lists_user_without_quote_in_provenance(tmp_path):
    ws = _write_single_table_ws(tmp_path, {"single_point_share": 0.6})
    # hand-edit a user source without quote
    rules = yaml.safe_load((ws / "rules.yaml").read_text(encoding="utf-8"))
    rules["params"]["single_point_min_share"]["source"] = {"kind": "user", "date": "2026-10-01"}
    (ws / "rules.yaml").write_text(yaml.safe_dump(rules), encoding="utf-8")
    from aib import validate
    out = validate.check(Workspace(ws))
    assert out["provenance"]["by_kind"]["user"] == {"total": 1, "with_quote": 0, "without_quote": 1}
    assert any("single_point_min_share" in x for x in out["provenance"]["without_quote"])
    # provenance is evidence only: it never becomes a problem
    assert isinstance(out.get("problems"), list)
    assert not any("single_point_min_share" in x for x in out["problems"])


# ----- refuse inferred as definition -----

def test_refuse_inferred_metric_definition(tmp_path):
    ws = _write_single_table_ws(tmp_path, {"single_point_share": 0.5})
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    model["metrics"]["bogus"] = {
        "label": "Bogus", "measure": "revenue_m", "unit": "currency",
        "source": {"kind": "inferred", "by": "agent"}, "status": "proposed",
    }
    (ws / "model.yaml").write_text(yaml.safe_dump(model), encoding="utf-8")
    with pytest.raises(workspace.InferredNotADefinition) as ei:
        workspace.require_usable_definition(Workspace(ws).metrics["bogus"], what="metric")
    assert ei.value.error_id == "inferred_not_a_definition"


def test_refuse_inferred_filter_definition():
    item = {"source": {"kind": "inferred"}, "status": "proposed", "include": {"channel": ["web"]}}
    with pytest.raises(workspace.InferredNotADefinition) as ei:
        workspace.require_usable_definition(item, what="filter")
    assert ei.value.error_id == "inferred_not_a_definition"


def test_refuse_inferred_threshold():
    item = {"value": 0.5, "source": {"kind": "inferred"}, "status": "proposed"}
    with pytest.raises(workspace.InferredNotADefinition) as ei:
        workspace.require_usable_definition(item, what="threshold")
    assert ei.value.error_id == "inferred_not_a_definition"


def test_proposed_ratio_and_default_threshold_still_usable(tmp_path):
    """Legacy path: proposed ratio + default threshold are not refused."""
    ws = _write_single_table_ws(tmp_path, {"single_point_share": "unknown"})
    w = Workspace(ws)
    # auto-built proposed ratio on orders template (per_id / aov)
    ratio = next(m for m in w.metrics.values() if m.get("kind") == "ratio")
    assert ratio.get("status") == "proposed"
    assert (ratio.get("source") or {}).get("kind") != "inferred"
    workspace.require_usable_definition(ratio, what="metric")
    thr = yaml.safe_load((ws / "rules.yaml").read_text(encoding="utf-8"))["params"]["single_point_min_share"]
    assert thr["source"]["kind"] == "default"
    workspace.require_usable_definition(thr, what="threshold")


# ----- confirm on new buckets -----

def test_confirm_candidate_sets_user_source_and_fact_tier(tmp_path):
    ws = _write_single_table_ws(tmp_path, {"single_point_share": 0.5})
    world = yaml.safe_load((ws / "world.yaml").read_text(encoding="utf-8"))
    world["candidates"] = [{
        "id": "cand_channel2", "kind": "dimension", "column": "channel",
        "source": {"kind": "inferred", "by": "agent"}, "status": "proposed",
    }]
    (ws / "world.yaml").write_text(yaml.safe_dump(world), encoding="utf-8")
    evolve.apply(ws, {
        "type": "confirm", "bucket": "candidates", "id": "cand_channel2",
        "quote": "yes, channel belongs in the network",
    })
    world = yaml.safe_load((ws / "world.yaml").read_text(encoding="utf-8"))
    entry = next(x for x in world["candidates"] if x["id"] == "cand_channel2")
    assert entry["status"] == "confirmed"
    assert entry["source"]["kind"] == "user"
    assert entry["source"]["quote"]
    assert entry.get("history")
    assert netpage.tier_of(entry) == "fact"


def test_confirm_mechanism_leaves_source_unchanged(tmp_path):
    ws = _write_single_table_ws(tmp_path, {"single_point_share": 0.5})
    world = yaml.safe_load((ws / "world.yaml").read_text(encoding="utf-8"))
    world["mechanisms"] = [{
        "id": "mech_x", "claim": {"en": "fees rose", "zh": "费率上升"},
        "direction": "lower", "metrics": ["revenue"],
        "source": {"kind": "document", "quote": "fees rose"}, "status": "proposed",
    }]
    (ws / "world.yaml").write_text(yaml.safe_dump(world), encoding="utf-8")
    evolve.apply(ws, {
        "type": "confirm", "bucket": "mechanisms", "id": "mech_x",
        "quote": "confirmed fees rose",
    })
    world = yaml.safe_load((ws / "world.yaml").read_text(encoding="utf-8"))
    entry = next(x for x in world["mechanisms"] if x["id"] == "mech_x")
    assert entry["status"] == "confirmed"
    assert entry["source"]["kind"] == "document"  # unchanged


def test_confirm_family_in_model_yaml(tmp_path):
    ws = _write_single_table_ws(tmp_path, {"single_point_share": 0.5})
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    model["families"] = {
        "channel": {
            "id": "channel", "columns": ["channel"],
            "source": {"kind": "inferred", "by": "agent"}, "status": "proposed",
        }
    }
    (ws / "model.yaml").write_text(yaml.safe_dump(model), encoding="utf-8")
    evolve.apply(ws, {
        "type": "confirm", "bucket": "families", "id": "channel",
        "quote": "channel family is right",
    })
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    fam = model["families"]["channel"]
    assert fam["status"] == "confirmed"
    assert fam["source"]["kind"] == "user"
    assert netpage.tier_of(fam) == "fact"


# ----- report labels -----

def test_report_source_kind_labels_for_inferred_and_default():
    from aib import report
    assert "inferred" in report.SOURCE_KINDS["en"]
    assert "default" in report.SOURCE_KINDS["en"]
    assert "inferred" in report.SOURCE_KINDS["zh"]
    assert "default" in report.SOURCE_KINDS["zh"]


def test_skill_files_require_bulk_accept_when_user_accepts_all():
    root = Path(__file__).resolve().parent.parent / "skills" / "analyst-in-a-box"
    en = (root / "SKILL.md").read_text(encoding="utf-8")
    zh = (root / "SKILL.zh.md").read_text(encoding="utf-8")
    assert "bulk_accept" in en
    assert "accept all suggestions" in en
    assert "bulk_accept" in zh
    assert "全部接受建议" in zh


def test_suggestion_match_counts_n_and_m():
    questions = [
        {"id": "a", "suggested": "x"},
        {"id": "b", "suggested": "y"},
        {"id": "c", "suggested": "z"},
        {"id": "d"},  # no suggestion — ignored
    ]
    answers = {
        "a": "x",  # equals suggestion → N
        "b": "other",  # hand choice → M
        "c": "anything",
        "_via": {"c": "bulk_accept"},  # bulk → N even if not equal
    }
    n, m = workspace.suggestion_match_counts(questions, answers)
    assert n == 2
    assert m == 1
    assert workspace.suggestion_match_line(2, 1, "en") == "matches suggestion 2 / chosen by hand 1"
    assert "采纳建议 2" in workspace.suggestion_match_line(2, 1, "zh")


def test_intake_html_shows_match_counts_and_skips_via(tmp_path):
    from aib import netpage

    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "draft.json").write_text(json.dumps({
        "language": "en",
        "questions": [
            {"id": "date_column", "ask": "date?", "options": ["d1", "d2"], "suggested": "d1"},
            {"id": "north_star", "ask": "metric?", "options": ["revenue", "items"], "suggested": "revenue"},
        ],
        "rows": 3,
        "data": "t.csv",
    }), encoding="utf-8")
    answers = {
        "date_column": "d1",
        "north_star": "items",
        "_via": {"date_column": "picked"},
    }
    out = netpage.write_intake(ws, answers)
    page = Path(out["page"]).read_text(encoding="utf-8")
    assert "matches suggestion 1 / chosen by hand 1" in page
    assert out["matches_suggestion"] == 1
    assert out["chosen_by_hand"] == 1
    assert "_via" not in page


def test_report_footer_includes_suggestion_match_line(tmp_path):
    from aib import card

    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "draft.json").write_text(json.dumps({
        "language": "en",
        "questions": [
            {"id": "date_column", "ask": "date?", "suggested": "invoice_date"},
            {"id": "template", "ask": "template?", "suggested": "orders"},
        ],
    }), encoding="utf-8")
    (ws / "intake.json").write_text(json.dumps({
        "answers": {
            "date_column": "invoice_date",
            "template": "other",
            "_via": {"template": "picked"},
        },
    }), encoding="utf-8")
    line = card.suggestion_match_footer_line(ws, "en")
    assert line == "matches suggestion 1 / chosen by hand 1"
