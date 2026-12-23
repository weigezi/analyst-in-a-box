"""Card 6: scripts return evidence; they do not guess, gate, or rewrite status."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import confirm_card, draft, explore
from aib.understanding import apply_relation_data_checks, exploration_data_checks, mix_composition_shifts
from aib.workspace import Workspace


def _shop_ws(tmp: Path, df: pd.DataFrame) -> Path:
    ws = tmp / "ws"
    ws.mkdir()
    df.to_csv(ws / "data.csv", index=False)
    draft._dump(ws / "project.yaml", {
        "name": "neutral_shop",
        "language": "en",
        "sources": {"data": {"type": "csv", "path": "data.csv"}},
    })
    draft._dump(ws / "model.yaml", {"north_star": "sales_total", "measures": {}, "metrics": {}, "dimensions": {}})
    draft._dump(ws / "rules.yaml", {"params": {}})
    draft._dump(ws / "world.yaml", {"entities": [], "relations": [], "mechanisms": [], "events": [], "actions": []})
    return ws


def _write_exploration(path: Path, payload: dict) -> Path:
    path.write_text(yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


def _base_shop_df() -> pd.DataFrame:
    return pd.DataFrame({
        "order_id": [1, 2, 3, 4],
        "region": ["north", "south", "north", "east"],
        "sales_total": [10.0, 20.0, 30.0, 40.0],
        "amount": [10.0, 20.0, 30.0, 40.0],
        "part_a": [4.0, 8.0, 12.0, 16.0],
        "part_b": [6.0, 12.0, 18.0, 24.0],
        "col_a": ["a1", "a2", "a1", "a3"],
        "col_b": ["b1", "b2", "b1", "b2"],
        "col_c": ["c1", "c2", "c3", "c1"],
        "col_d": ["d1", "d2", "d1", "d2"],
    })


def _minimal_exploration(**extra) -> dict:
    payload = {
        "process": {"key": ["order_id"]},
        "must_answer": {"grain": {"answer": "one row per order"}},
        "families": {
            "custom_x": {"columns": ["region"]},
        },
        "relations": [],
    }
    payload.update(extra)
    return payload


# --- explore: no family / must_answer / other-cap / relation-kind gates ---


def test_custom_family_name_is_accepted(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    exp = _write_exploration(tmp_path / "exp.yaml", _minimal_exploration())
    out = explore.explore(ws, exp)
    assert "custom_x" in (out.get("families") or [])
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert "custom_x" in (model.get("families") or {})


def test_incomplete_must_answer_keys_are_accepted(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    payload = _minimal_exploration(must_answer={"grain": {"answer": "order"}})
    exp = _write_exploration(tmp_path / "exp.yaml", payload)
    explore.explore(ws, exp)
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert "grain" in (model.get("must_answer") or {})
    assert "time_definition" not in (model.get("must_answer") or {})


def test_missing_process_must_answer_premortem_is_accepted(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    payload = {"families": {"custom_x": {"columns": ["region"]}}}
    exp = _write_exploration(tmp_path / "exp.yaml", payload)
    explore.explore(ws, exp)
    assert (ws / "model.yaml").exists()


def test_other_family_with_more_than_three_columns_is_accepted(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    payload = _minimal_exploration(families={
        "other": {"columns": ["region", "col_a", "col_b", "col_c", "col_d"]},
    })
    exp = _write_exploration(tmp_path / "exp.yaml", payload)
    explore.explore(ws, exp)
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert model["families"]["other"]["columns"] == ["region", "col_a", "col_b", "col_c", "col_d"]


def test_high_cardinality_column_is_not_blocked(tmp_path):
    df = _base_shop_df()
    df["col_a"] = [f"v{i}" for i in range(len(df))]
    extra = pd.DataFrame({
        "order_id": list(range(5, 60)),
        "region": ["north"] * 55,
        "sales_total": [1.0] * 55,
        "amount": [1.0] * 55,
        "part_a": [0.4] * 55,
        "part_b": [0.6] * 55,
        "col_a": [f"v{i}" for i in range(4, 59)],
        "col_b": ["b1"] * 55,
        "col_c": ["c1"] * 55,
        "col_d": ["d1"] * 55,
    })
    df = pd.concat([df, extra], ignore_index=True)
    assert df["col_a"].nunique() > 50
    ws = _shop_ws(tmp_path, df)
    payload = _minimal_exploration(families={"other": {"columns": ["col_a", "col_b", "col_c", "col_d"]}})
    exp = _write_exploration(tmp_path / "exp.yaml", payload)
    explore.explore(ws, exp)


def test_sales_total_column_is_not_required_to_match_english_measure_names(tmp_path):
    df = pd.DataFrame({
        "order_id": [1, 2, 3],
        "region": ["north", "south", "east"],
        "sales_amt": [11.0, 22.0, 33.0],
        "sales_total": [11.0, 22.0, 33.0],
        "col_a": ["a", "b", "c"],
        "col_b": ["x", "y", "z"],
        "col_c": ["p", "q", "r"],
        "col_d": ["m", "n", "o"],
    })
    ws = _shop_ws(tmp_path, df)
    payload = _minimal_exploration(families={
        "other": {"columns": ["region", "col_a", "col_b", "col_c"]},
    })
    exp = _write_exploration(tmp_path / "exp.yaml", payload)
    explore.explore(ws, exp)
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert "sales_total" in df.columns
    assert model["families"]["other"]["columns"] == ["region", "col_a", "col_b", "col_c"]


def test_arbitrary_relation_kind_is_accepted(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    payload = _minimal_exploration(relations=[{
        "kind": "approx_equal",
        "a": "col_a",
        "b": "col_b",
    }])
    exp = _write_exploration(tmp_path / "exp.yaml", payload)
    explore.explore(ws, exp)
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    kinds = [r.get("kind") for r in (model.get("relations") or [])]
    assert "approx_equal" in kinds


def test_explore_does_not_infer_industry_from_column_text(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    exp = _write_exploration(tmp_path / "exp.yaml", _minimal_exploration())
    out = explore.explore(ws, exp)
    industry = out.get("industry") or {}
    assert industry.get("suggested") in (None, "")
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert (model.get("industry") or {}).get("suggested") in (None, "")


# --- exclusive_additive: evidence only ---


def test_exclusive_additive_unclosed_returns_gap_and_sample_without_raising(tmp_path):
    df = pd.DataFrame({
        "order_id": [1, 2],
        "region": ["north", "south"],
        "sales_total": [100.0, 50.0],
        "amount": [100.0, 50.0],
        "part_a": [60.0, 20.0],
        "part_b": [30.0, 30.0],
        "col_a": ["a", "b"],
        "col_b": ["x", "y"],
    })
    ws = _shop_ws(tmp_path, df)
    payload = _minimal_exploration(relations=[{
        "kind": "exclusive_additive",
        "whole": "amount",
        "parts": ["part_a", "part_b"],
    }])
    exp = _write_exploration(tmp_path / "exp.yaml", payload)
    out = explore.explore(ws, exp)
    evidence = out.get("exclusive_additive") or out.get("relation_evidence") or []
    if isinstance(evidence, dict):
        evidence = [evidence]
    assert evidence, "explore must return exclusive_additive evidence"
    row = evidence[0]
    assert row["max_abs_diff"] == pytest.approx(10.0)
    assert row["unclosed_rows"] >= 1
    assert row["sample_rows"]
    sample = row["sample_rows"][0]
    assert sample["amount"] == pytest.approx(100.0)
    assert sample["part_a"] == pytest.approx(60.0)
    assert sample["part_b"] == pytest.approx(30.0)


def test_exclusive_additive_closed_gap_is_zero(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    payload = _minimal_exploration(relations=[{
        "kind": "exclusive_additive",
        "whole": "amount",
        "parts": ["part_a", "part_b"],
    }])
    exp = _write_exploration(tmp_path / "exp.yaml", payload)
    out = explore.explore(ws, exp)
    evidence = out.get("exclusive_additive") or out.get("relation_evidence") or []
    if isinstance(evidence, dict):
        evidence = [evidence]
    assert evidence
    assert evidence[0]["max_abs_diff"] == pytest.approx(0.0)
    assert evidence[0]["unclosed_rows"] == 0


def test_exclusive_additive_helper_returns_numeric_evidence():
    df = pd.DataFrame({
        "amount": [100.0, 40.0],
        "part_a": [60.0, 10.0],
        "part_b": [30.0, 30.0],
    })
    ev = explore.exclusive_additive_evidence(df, "amount", ["part_a", "part_b"])
    assert ev["max_abs_diff"] == pytest.approx(10.0)
    assert ev["unclosed_rows"] == 1
    assert 0 in ev["unclosed_row_indices"]
    assert ev["sample_rows"][0]["amount"] == pytest.approx(100.0)


# --- grain / key evidence ---


@pytest.mark.parametrize("must_answer", [
    {"key": {"answer": "唯一", "evidence": "主键唯一"}},
    {"key": {"answer": "unique", "evidence": "key is unique"}},
    {},
])
def test_duplicate_keys_return_objective_evidence_regardless_of_wording(tmp_path, must_answer):
    df = pd.DataFrame({
        "order_id": [1, 1, 2],
        "region": ["north", "south", "east"],
        "sales_total": [10.0, 20.0, 30.0],
        "amount": [10.0, 20.0, 30.0],
        "part_a": [4.0, 8.0, 12.0],
        "part_b": [6.0, 12.0, 18.0],
        "col_a": ["a", "b", "c"],
        "col_b": ["x", "y", "z"],
    })
    ws = _shop_ws(tmp_path, df)
    payload = _minimal_exploration(must_answer=must_answer)
    exp = _write_exploration(tmp_path / "exp.yaml", payload)
    out = explore.explore(ws, exp)
    grain = out["grain_suspect"]
    assert isinstance(grain, dict)
    assert grain["total_rows"] == 3
    assert grain["distinct_keys"] == 2
    assert grain["duplicate_rows"] == 1
    assert grain["sample_duplicates"]


def test_unique_keys_have_zero_duplicate_rows(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    exp = _write_exploration(tmp_path / "exp.yaml", _minimal_exploration())
    out = explore.explore(ws, exp)
    grain = out["grain_suspect"]
    assert isinstance(grain, dict)
    assert grain["duplicate_rows"] == 0
    assert grain["total_rows"] == grain["distinct_keys"] == 4


def test_grain_helper_counts_duplicates_without_reading_must_answer_text():
    df = pd.DataFrame({"order_id": [1, 1, 2], "sales_total": [1.0, 2.0, 3.0]})
    ev = explore.grain_suspect(df, ["order_id"])
    assert ev["total_rows"] == 3
    assert ev["distinct_keys"] == 2
    assert ev["duplicate_rows"] == 1
    assert 1 in ev["sample_duplicates"] or "1" in [str(x) for x in ev["sample_duplicates"]]


# --- confirm_card: no action whitelist, no not_explored, no unknown rewrite ---


def test_confirm_card_without_explore_does_not_raise_not_explored(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    out = confirm_card.confirm_card(ws, {"card": "approve_direction", "quote": "looks right"})
    assert out.get("approve_direction") is True
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    archive = model.get("direction_confirmation") or {}
    assert archive.get("quote") == "looks right"
    assert archive.get("confirmed_at")


def test_arbitrary_action_word_is_not_rejected(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    model["families"] = {
        "custom_x": {
            "id": "custom_x",
            "columns": ["region"],
            "status": "proposed",
            "source": {"kind": "inferred", "by": "agent"},
        }
    }
    draft._dump(ws / "model.yaml", model)
    confirm_card.confirm_card(ws, {"family:custom_x": {"action": "looks_ok", "quote": "region is fine"}})
    after = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert after["families"]["custom_x"]["columns"] == ["region"]


def test_unknown_does_not_rewrite_confirmed_user_item(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    model["exploration"] = {"stage": "E1"}
    model["families"] = {
        "custom_x": {
            "id": "custom_x",
            "columns": ["region"],
            "status": "confirmed",
            "source": {"kind": "user", "quote": "keep this", "date": "2026-12-01"},
        }
    }
    draft._dump(ws / "model.yaml", model)
    confirm_card.confirm_card(ws, {"family:custom_x": "unknown"})
    after = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    item = after["families"]["custom_x"]
    assert item["status"] == "confirmed"
    assert item["source"]["kind"] == "user"
    assert item["source"]["quote"] == "keep this"


def test_direction_confirm_archives_quote_without_rewriting_items(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    model["exploration"] = {"stage": "E1"}
    model["families"] = {
        "custom_x": {
            "id": "custom_x",
            "status": "proposed",
            "source": {"kind": "inferred", "by": "agent"},
        }
    }
    draft._dump(ws / "model.yaml", model)
    confirm_card.confirm_card(ws, {"card": "approve_direction", "quote": "direction stands"})
    after = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    archive = after.get("direction_confirmation") or {}
    assert archive.get("quote") == "direction stands"
    assert archive.get("confirmed_at")
    assert after["families"]["custom_x"]["status"] == "proposed"
    assert after["families"]["custom_x"]["source"]["kind"] == "inferred"
    approval = after.get("card_approval") or {}
    assert "card_hash" not in approval
    assert "columns_hash" not in approval
    assert "data_hash" not in approval


def test_direction_archive_can_be_read_back(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    confirm_card.confirm_card(ws, {
        "card": {"action": "approve_direction", "quote": "please keep this sentence"},
    })
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    archive = model["direction_confirmation"]
    assert archive["quote"] == "please keep this sentence"
    assert archive["confirmed_at"]
    w = Workspace(ws)
    assert w.model["direction_confirmation"]["quote"] == "please keep this sentence"


def test_candidate_answers_do_not_write_candidates_bucket(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    model["exploration"] = {"stage": "E1"}
    draft._dump(ws / "model.yaml", model)
    try:
        confirm_card.confirm_card(ws, {"candidate:shop_note": {"action": "confirm", "quote": "seen"}})
    except confirm_card.ConfirmCardError:
        pass
    world_after = yaml.safe_load((ws / "world.yaml").read_text(encoding="utf-8"))
    assert world_after.get("candidates") in (None, [])


def test_confirm_card_does_not_apply_industry_pack(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    model["exploration"] = {"stage": "E1"}
    model["families"] = {
        "geography": {"id": "geography", "columns": ["col_b", "region"], "status": "proposed"},
    }
    draft._dump(ws / "model.yaml", model)
    confirm_card.confirm_card(ws, {"card": "approve_direction", "industry": "travel", "quote": "ok"})
    after = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert after["families"]["geography"]["columns"] == ["col_b", "region"]
    assert "pack_promoted" not in after["families"]["geography"]


# --- understanding: evidence only ---


def test_relation_mismatch_does_not_retire_and_returns_counts():
    df = pd.DataFrame({
        "col_a": ["x", "y", "z"],
        "col_b": ["x", "q", "z"],
    })
    model = {
        "relations": [{
            "a": "col_a",
            "b": "col_b",
            "kind": "same",
            "status": "proposed",
            "source": {"kind": "inferred", "by": "agent"},
        }]
    }
    judged = apply_relation_data_checks(model, df)
    rel = model["relations"][0]
    assert rel["status"] == "proposed"
    assert rel.get("status") != "retired"
    assert judged
    row = judged[0]
    assert row["mismatch_rows"] == 1
    assert row["match_rows"] == 2
    assert row["sample_mismatches"]


def test_confirmed_user_relation_is_still_checked():
    df = pd.DataFrame({
        "col_a": ["x", "y"],
        "col_b": ["x", "no"],
    })
    model = {
        "relations": [{
            "a": "col_a",
            "b": "col_b",
            "kind": "same",
            "status": "confirmed",
            "source": {"kind": "user", "quote": "same cols", "date": "2026-12-01"},
        }]
    }
    judged = apply_relation_data_checks(model, df)
    rel = model["relations"][0]
    assert rel["status"] == "confirmed"
    assert rel["source"]["kind"] == "user"
    assert judged[0]["mismatch_rows"] == 1
    assert judged[0]["match_rows"] == 1


def test_identical_columns_have_zero_mismatch_rows():
    df = pd.DataFrame({
        "col_a": ["x", "y", "z"],
        "col_b": ["x", "y", "z"],
    })
    model = {
        "relations": [{
            "a": "col_a",
            "b": "col_b",
            "kind": "same",
            "status": "proposed",
            "source": {"kind": "inferred"},
        }]
    }
    judged = apply_relation_data_checks(model, df)
    assert judged[0]["mismatch_rows"] == 0
    assert judged[0]["match_rows"] == 3
    assert model["relations"][0]["status"] == "proposed"


def test_mix_composition_shifts_returns_shares_including_small_change():
    rec = {
        "cuts": [{
            "dimension": "region",
            "result": {
                "segments": [
                    {"key": "north", "base": 50.0, "cur": 51.9},
                    {"key": "south", "base": 50.0, "cur": 48.1},
                ]
            },
        }]
    }
    ev = mix_composition_shifts(rec, "region")
    assert isinstance(ev, dict)
    assert ev["max_share_change"] == pytest.approx(0.019)
    by_key = {row["key"]: row for row in ev["segments"]}
    assert by_key["north"]["base_share"] == pytest.approx(0.5)
    assert by_key["north"]["cur_share"] == pytest.approx(0.519)
    assert by_key["north"]["share_change"] == pytest.approx(0.019)
    assert by_key["south"]["base_share"] == pytest.approx(0.5)
    assert by_key["south"]["cur_share"] == pytest.approx(0.481)


def test_mix_composition_shifts_zero_when_shares_unchanged():
    rec = {
        "cuts": [{
            "dimension": "region",
            "result": {
                "segments": [
                    {"key": "north", "base": 40.0, "cur": 80.0},
                    {"key": "south", "base": 60.0, "cur": 120.0},
                ]
            },
        }]
    }
    ev = mix_composition_shifts(rec, "region")
    assert ev["max_share_change"] == pytest.approx(0.0)
    by_key = {row["key"]: row for row in ev["segments"]}
    assert by_key["north"]["base_share"] == pytest.approx(0.4)
    assert by_key["north"]["cur_share"] == pytest.approx(0.4)


# --- added with the implementation: format-only errors, evidence in the explore result, archive-only confirm ---


def test_missing_column_error_names_the_column(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    payload = _minimal_exploration(families={"custom_x": {"columns": ["region", "no_such_col"]}})
    exp = _write_exploration(tmp_path / "exp.yaml", payload)
    with pytest.raises(explore.ExploreError) as ei:
        explore.explore(ws, exp)
    assert "no_such_col" in str(ei.value)
    assert ei.value.details == ["family custom_x references missing column no_such_col"]


def test_existing_columns_raise_nothing(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    payload = _minimal_exploration(families={"custom_x": {"columns": ["region", "col_a"]}})
    exp = _write_exploration(tmp_path / "exp.yaml", payload)
    out = explore.explore(ws, exp)
    assert out["problems"] == []


def test_family_level_exclusive_additive_gap_is_returned_as_evidence(tmp_path):
    df = pd.DataFrame({
        "order_id": [1, 2],
        "region": ["north", "south"],
        "amount": [100.0, 50.0],
        "part_a": [60.0, 20.0],
        "part_b": [30.0, 30.0],
    })
    ws = _shop_ws(tmp_path, df)
    payload = _minimal_exploration(families={"custom_x": {
        "columns": ["region"],
        "relations": [{"kind": "exclusive_additive", "whole": "amount", "parts": ["part_a", "part_b"]}],
    }})
    out = explore.explore(ws, _write_exploration(tmp_path / "exp.yaml", payload))
    row = out["exclusive_additive"][0]
    assert row["scope"] == "family custom_x"
    assert row["max_abs_diff"] == pytest.approx(10.0)
    assert row["unclosed_rows"] == 1


def test_explore_returns_relation_evidence_and_adds_no_status(tmp_path):
    df = _base_shop_df()
    df["col_e"] = ["a1", "zz", "a1", "a3"]
    ws = _shop_ws(tmp_path, df)
    payload = _minimal_exploration(relations=[{"kind": "same", "a": "col_a", "b": "col_e"}])
    out = explore.explore(ws, _write_exploration(tmp_path / "exp.yaml", payload))
    row = out["relation_evidence"][0]
    assert row["id"] == "col_a~col_e"
    assert row["mismatch_rows"] == 1
    assert row["match_rows"] == 3
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert "status" not in model["relations"][0]
    assert "check" not in model["relations"][0]


def test_relation_evidence_does_not_depend_on_the_kind_word():
    df = pd.DataFrame({"col_a": ["x", "y"], "col_b": ["x", "q"]})
    model = {"relations": [{"a": "col_a", "b": "col_b", "kind": "approx_equal", "status": "proposed"}]}
    judged = apply_relation_data_checks(model, df)
    assert judged[0]["kind"] == "approx_equal"
    assert judged[0]["mismatch_rows"] == 1
    assert model["relations"][0]["status"] == "proposed"


def test_relation_with_missing_column_only_names_the_column():
    df = pd.DataFrame({"col_a": ["x"]})
    model = {"relations": [{"a": "col_a", "b": "col_zz", "kind": "same", "status": "confirmed",
                            "source": {"kind": "user", "quote": "q", "date": "2026-12-01"}}]}
    judged = apply_relation_data_checks(model, df)
    assert judged[0]["missing_columns"] == ["col_zz"]
    assert model["relations"][0]["status"] == "confirmed"


def test_exploration_data_checks_returns_evidence_and_writes_nothing(tmp_path):
    df = pd.DataFrame({
        "order_id": [1, 1, 2],
        "col_a": ["x", "y", "z"],
        "col_b": ["x", "q", "z"],
        "sales_total": [1.0, 2.0, 3.0],
    })
    ws = _shop_ws(tmp_path, df)
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    model["process"] = {"key": ["order_id"]}
    model["relations"] = [{"a": "col_a", "b": "col_b", "kind": "same", "status": "proposed"}]
    draft._dump(ws / "model.yaml", model)
    before = (ws / "model.yaml").read_text(encoding="utf-8")
    out = exploration_data_checks(ws)
    assert out["relation_evidence"][0]["mismatch_rows"] == 1
    assert out["grain_suspect"]["duplicate_rows"] == 1
    assert (ws / "model.yaml").read_text(encoding="utf-8") == before


def test_mix_shift_with_no_matching_cut_returns_empty_evidence():
    ev = mix_composition_shifts({"cuts": []}, "region")
    assert ev["segments"] == []
    assert ev["max_share_change"] is None


def test_confirm_card_writes_no_approval_block_or_hashes(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    confirm_card.confirm_card(ws, {"card": "approve_direction", "quote": "fine"})
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert "card_approval" not in model
    assert model["direction_confirmation"]["quote"] == "fine"


def test_edited_card_yaml_is_ignored_by_confirm_card(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    model["families"] = {"custom_x": {"id": "custom_x", "columns": ["region"], "status": "proposed"}}
    draft._dump(ws / "model.yaml", model)
    (ws / "card.yaml").write_text("families:\n  custom_x:\n    columns: [tampered]\n", encoding="utf-8")
    confirm_card.confirm_card(ws, {"card": "approve_direction", "quote": "ok"})
    after = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert after["families"]["custom_x"]["columns"] == ["region"]


def test_bulk_accept_switch_does_not_promote_items(tmp_path, monkeypatch):
    monkeypatch.setattr("aib.workspace.ACCEPT_ALL_CONFIRMS", True)
    monkeypatch.setattr(confirm_card, "ACCEPT_ALL_CONFIRMS", True, raising=False)
    ws = _shop_ws(tmp_path, _base_shop_df())
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    model["families"] = {"custom_x": {"id": "custom_x", "status": "proposed",
                                      "source": {"kind": "inferred", "by": "agent"}}}
    draft._dump(ws / "model.yaml", model)
    confirm_card.confirm_card(ws, {"card": "approve_direction", "quote": "all"})
    after = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert after["families"]["custom_x"]["status"] == "proposed"
    assert after["families"]["custom_x"]["source"]["kind"] == "inferred"


def test_not_yet_and_edit_leave_earlier_archive_in_place(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    confirm_card.confirm_card(ws, {"card": "approve_direction", "quote": "first"})
    confirm_card.confirm_card(ws, {"card": "not_yet"})
    confirm_card.confirm_card(ws, {"family:custom_x": {"action": "edit", "columns": ["region"], "quote": "edit"}})
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert model["direction_confirmation"]["quote"] == "first"


def test_unrecognised_answer_key_is_listed_not_raised(tmp_path):
    ws = _shop_ws(tmp_path, _base_shop_df())
    out = confirm_card.confirm_card(ws, {"zzz:one": "confirm"})
    assert out["unhandled_keys"] == ["zzz:one"]


def test_explore_does_not_infer_industry_from_words_a_template_would_match(tmp_path):
    signals = explore.load_industry_packs()["travel"]["signals"]
    df = pd.DataFrame({
        "order_id": [1, 2, 3, 4],
        signals[0]: ["a", "b", "a", "b"],
        signals[1]: ["c", "d", "c", "d"],
        signals[2]: ["e", "f", "e", "f"],
        signals[3]: ["g", "h", "g", "h"],
        "amount": [1.0, 2.0, 3.0, 4.0],
    })
    ws = _shop_ws(tmp_path, df)
    payload = _minimal_exploration(families={"custom_x": {"columns": [signals[0]]}})
    out = explore.explore(ws, _write_exploration(tmp_path / "exp.yaml", payload))
    assert (out.get("industry") or {}).get("suggested") in (None, "")
    assert (out.get("industry") or {}).get("template") in (None, "")
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    assert (model.get("industry") or {}) == {}
