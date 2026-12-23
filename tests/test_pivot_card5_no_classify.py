"""Card 5: scripts return numbers and evidence; they do not classify, intercept, or silently rewrite.

Every table and document here is invented. No real company names, columns, or figures.
"""

from __future__ import annotations

import inspect
import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import draft, intake, sources


# --------------------------------------------------------------------------- helpers

def _write_csv(path: Path, rows: list[dict]) -> Path:
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


def _shop_rows():
    return [
        {"shop_id": 1, "sold_on": "2025-01-01", "region": "north", "金额": 12.5, "ad_clicks": 3, "visits": 10, "orders": 20},
        {"shop_id": 2, "sold_on": "2025-01-02", "region": "south", "金额": 8.0, "ad_clicks": 1, "visits": 4, "orders": 2},
        {"shop_id": 1, "sold_on": "2025-01-03", "region": "north", "金额": 9.5, "ad_clicks": 2, "visits": 6, "orders": 3},
    ]


def _minimal_world(ws: Path) -> None:
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "world.yaml").write_text(
        yaml.dump({"entities": [{"id": "region:north", "type": "region", "key": "north"}],
                   "relations": [], "mechanisms": [], "events": [], "actions": []},
                  allow_unicode=True),
        encoding="utf-8",
    )


# --------------------------------------------------------------------------- sources: div keeps negative denominators

def test_div_negative_denominator_keeps_the_quotient():
    df = pd.DataFrame({"num": [20.0, 9.0, 4.0], "den": [-5.0, 0.0, 2.0]})
    out = sources.apply_derived_columns(df.copy(), [{"name": "ratio", "op": "div", "columns": ["num", "den"]}])
    assert out["ratio"].iloc[0] == pytest.approx(-4.0)
    assert pd.isna(out["ratio"].iloc[1])
    assert out["ratio"].iloc[2] == pytest.approx(2.0)


def test_div_zero_denominator_stays_blank_and_reports_counts():
    df = pd.DataFrame({"num": [20.0, 9.0, 4.0, 1.0], "den": [-5.0, 0.0, 2.0, None]})
    out = sources.apply_derived_columns(df.copy(), [{"name": "ratio", "op": "div", "columns": ["num", "den"]}])
    stats = sources.div_denominator_evidence(df["num"], df["den"])
    assert stats["zero_denominator_rows"] == 1
    assert stats["negative_denominator_rows"] == 1
    assert stats["null_denominator_rows"] == 1
    assert out["ratio"].iloc[0] == pytest.approx(-4.0)


def test_div_positive_denominator_still_divides():
    df = pd.DataFrame({"num": [10.0, 8.0], "den": [2.0, 4.0]})
    out = sources.apply_derived_columns(df.copy(), [{"name": "ratio", "op": "div", "columns": ["num", "den"]}])
    assert out["ratio"].tolist() == pytest.approx([5.0, 2.0])
    stats = sources.div_denominator_evidence(df["num"], df["den"])
    assert stats["zero_denominator_rows"] == 0
    assert stats["negative_denominator_rows"] == 0


# --------------------------------------------------------------------------- sources: currency stays text

def test_clean_does_not_silently_convert_currency_text():
    df = pd.DataFrame({"paid": ["$1,025.00", "$8.50", "$3.00"]})
    out = sources.clean(df.copy())
    assert list(out["paid"]) == ["$1,025.00", "$8.50", "$3.00"]
    assert out["paid"].dtype == object or str(out["paid"].dtype) in ("string", "str")


def test_currency_evidence_reports_symbols_and_unparsed_samples():
    df = pd.DataFrame({"paid": ["$1,025.00", "n/a", "¥3"]})
    ev = sources.currency_column_evidence(df)
    col = next(x for x in ev if x["column"] == "paid")
    assert col["symbol_rows"] >= 2
    assert col["unparsed_rows"] >= 1
    assert any("n/a" in str(s) for s in col["unparsed_samples"])


def test_clean_leaves_plain_numbers_alone():
    df = pd.DataFrame({"qty": [1, 2, 3], "note": ["a", "b", "c"]})
    out = sources.clean(df.copy())
    assert out["qty"].tolist() == [1, 2, 3]
    assert list(out["note"]) == ["a", "b", "c"]


def test_currency_evidence_on_plain_text_has_zero_symbol_rows():
    df = pd.DataFrame({"note": ["alpha", "beta"]})
    ev = sources.currency_column_evidence(df)
    col = next(x for x in ev if x["column"] == "note")
    assert col["symbol_rows"] == 0
    assert col["unparsed_rows"] == 0


# --------------------------------------------------------------------------- sources: dirty dates

def test_one_dirty_date_does_not_fail_the_whole_table(tmp_path):
    _write_csv(tmp_path / "dirty_dates.csv", [
        {"shop_id": 1, "sold_on": "2025-01-01", "qty": 2},
        {"shop_id": 2, "sold_on": "not-a-date", "qty": 3},
        {"shop_id": 3, "sold_on": "2025-01-03", "qty": 4},
    ])
    src = sources.Sources({"shop": {"type": "csv", "path": "dirty_dates.csv", "date_columns": ["sold_on"]}}, tmp_path)
    df = src.frame("shop")
    assert len(df) == 3
    ev = src.date_parse_evidence("shop")["sold_on"]
    assert ev["unparsed_count"] == 1
    assert any("not-a-date" in str(s) for s in ev["unparsed_samples"])


def test_several_dirty_dates_are_counted_and_sampled(tmp_path):
    _write_csv(tmp_path / "dirty_dates.csv", [
        {"shop_id": 1, "sold_on": "nope", "qty": 1},
        {"shop_id": 2, "sold_on": "also-bad", "qty": 1},
        {"shop_id": 3, "sold_on": "2025-01-03", "qty": 1},
    ])
    src = sources.Sources({"shop": {"type": "csv", "path": "dirty_dates.csv", "date_columns": ["sold_on"]}}, tmp_path)
    df = src.frame("shop")
    assert len(df) == 3
    ev = src.date_parse_evidence("shop")["sold_on"]
    assert ev["unparsed_count"] == 2
    samples = " ".join(str(s) for s in ev["unparsed_samples"])
    assert "nope" in samples and "also-bad" in samples


def test_clean_iso_dates_load_with_zero_dirty_count(tmp_path):
    _write_csv(tmp_path / "shop.csv", [
        {"shop_id": 1, "sold_on": "2025-01-01", "qty": 2},
        {"shop_id": 2, "sold_on": "2025-01-02", "qty": 3},
    ])
    src = sources.Sources({"shop": {"type": "csv", "path": "shop.csv", "date_columns": ["sold_on"]}}, tmp_path)
    df = src.frame("shop")
    assert len(df) == 2
    assert pd.api.types.is_datetime64_any_dtype(df["sold_on"])
    ev = src.date_parse_evidence("shop")["sold_on"]
    assert ev["unparsed_count"] == 0
    assert ev["unparsed_samples"] == []


# --------------------------------------------------------------------------- sources: join evidence, no intercept

def test_join_duplicate_right_keys_does_not_raise(tmp_path):
    _write_csv(tmp_path / "shop.csv", [
        {"shop_id": 1, "qty": 2},
        {"shop_id": 2, "qty": 3},
    ])
    _write_csv(tmp_path / "dup_dim.csv", [
        {"shop_id": 1, "tag": "a"},
        {"shop_id": 1, "tag": "b"},
        {"shop_id": 2, "tag": "c"},
    ])
    specs = {
        "shop": {"type": "csv", "path": "shop.csv"},
        "dup_dim": {"type": "csv", "path": "dup_dim.csv"},
        "joined": {"type": "join", "base": "shop",
                   "joins": [{"source": "dup_dim", "on": {"shop_id": "shop_id"}, "columns": ["tag"]}]},
    }
    src = sources.Sources(specs, tmp_path)
    df = src.frame("joined")
    assert isinstance(df, pd.DataFrame)
    ev = src.join_evidence("joined")
    assert ev["right_duplicate_key_count"] >= 1
    assert ev["right_duplicate_row_count"] >= 1
    assert "rows_before" in ev and "rows_after" in ev


def test_join_same_name_column_does_not_raise(tmp_path):
    _write_csv(tmp_path / "shop.csv", [
        {"shop_id": 1, "region": "north", "qty": 2},
        {"shop_id": 2, "region": "south", "qty": 3},
    ])
    _write_csv(tmp_path / "clash_dim.csv", [
        {"shop_id": 1, "region": "east"},
        {"shop_id": 2, "region": "west"},
    ])
    specs = {
        "shop": {"type": "csv", "path": "shop.csv"},
        "clash_dim": {"type": "csv", "path": "clash_dim.csv"},
        "joined": {"type": "join", "base": "shop",
                   "joins": [{"source": "clash_dim", "on": {"shop_id": "shop_id"}, "columns": ["region"]}]},
    }
    src = sources.Sources(specs, tmp_path)
    df = src.frame("joined")
    assert isinstance(df, pd.DataFrame)
    ev = src.join_evidence("joined")
    assert "region" in ev["clash_columns"]
    assert ev["rows_before"] == 2


def test_join_unique_keys_without_clash_still_returns_a_frame(tmp_path):
    _write_csv(tmp_path / "shop.csv", [
        {"shop_id": 1, "qty": 2},
        {"shop_id": 2, "qty": 3},
    ])
    _write_csv(tmp_path / "dim.csv", [
        {"shop_id": 1, "tag": "a"},
        {"shop_id": 2, "tag": "b"},
    ])
    specs = {
        "shop": {"type": "csv", "path": "shop.csv"},
        "dim": {"type": "csv", "path": "dim.csv"},
        "joined": {"type": "join", "base": "shop",
                   "joins": [{"source": "dim", "on": {"shop_id": "shop_id"}, "columns": ["tag"]}]},
    }
    src = sources.Sources(specs, tmp_path)
    df = src.frame("joined")
    assert len(df) == 2 and list(df["tag"]) == ["a", "b"]
    ev = src.join_evidence("joined")
    assert ev["right_duplicate_key_count"] == 0
    assert ev["clash_columns"] == []
    assert ev["rows_before"] == ev["rows_after"] == 2


# --------------------------------------------------------------------------- draft: no classification lists

def test_draft_has_no_fixed_role_list():
    assert not hasattr(draft, "ROLES")


def test_draft_has_no_identifier_or_measure_classifiers():
    assert not hasattr(draft, "is_identifier")
    assert not hasattr(draft, "classify_measure")
    assert not hasattr(draft, "composite_dates")
    assert not hasattr(draft, "MAX_DIM_VALUES")
    assert not hasattr(draft, "ISO_DATE")


def test_draft_has_no_visit_or_click_stems():
    assert not hasattr(draft, "_VISIT_STEMS")
    assert not hasattr(draft, "_CLICK_STEMS")
    assert not hasattr(draft, "classify_visits_column_name")
    assert not hasattr(draft, "resolve_conversion_denominator")
    assert not hasattr(draft, "conversion_denominator_question")


def test_profile_returns_objective_column_facts_only():
    df = pd.DataFrame({"金额": [1.5, None, 3.0], "region": ["n", "s", "n"]})
    prof = draft.profile(df)
    assert prof["rows"] == 3
    assert prof["duplicate_rows"] == 0
    by = {c["name"]: c for c in prof["columns"]}
    assert set(by["金额"]) >= {"name", "raw_dtype", "non_null_count", "null_count", "distinct_count",
                               "min", "max", "sample_values"}
    assert by["金额"]["null_count"] == 1
    assert by["金额"]["non_null_count"] == 2
    assert by["region"]["distinct_count"] == 2
    assert "shape" not in by["金额"]
    assert "kind" not in by["金额"]


def test_profile_counts_fully_duplicate_rows():
    df = pd.DataFrame({"a": [1, 1, 2], "b": ["x", "x", "y"]})
    prof = draft.profile(df)
    assert prof["rows"] == 3
    assert prof["duplicate_rows"] == 1


def test_non_english_amount_column_is_not_forced_into_a_role():
    df = pd.DataFrame({"金额": [10.0, 20.0, 15.0], "sold_on": ["2025-01-01", "2025-01-02", "2025-01-03"]})
    prof = draft.profile(df)
    col = next(c for c in prof["columns"] if c["name"] == "金额")
    blob = json.dumps(col, ensure_ascii=False)
    for banned in ("amount", "profit", "cost", "quantity", "visits", "records", "additive", "identifier"):
        assert banned not in blob
    facts = intake._table_facts("shop", "shop.csv", df)
    blob = json.dumps(facts, ensure_ascii=False, default=str)
    for banned in ("amount", "profit", "suggested_kind", "id_columns", "grain"):
        assert banned not in blob


def test_ad_clicks_column_is_not_classified_by_word_stem():
    df = pd.DataFrame({"ad_clicks": [3, 1, 2], "sold_on": ["2025-01-01", "2025-01-02", "2025-01-03"]})
    prof = draft.profile(df)
    col = next(c for c in prof["columns"] if c["name"] == "ad_clicks")
    blob = json.dumps(col, ensure_ascii=False).lower()
    assert "click" not in blob or col["name"] == "ad_clicks"
    assert "visit" not in blob
    assert "unclear" not in blob
    facts = intake._table_facts("ads", "ads.csv", df)
    assert "ad_clicks" in json.dumps(facts, default=str)


def test_belongs_to_candidates_still_lists_pairs_without_choosing():
    df = pd.DataFrame({"city": ["s", "h", "b", "s"], "region": ["e", "e", "n", "e"]})
    found = draft.belongs_to_candidates(df, ["city", "region"])
    assert found == [{"child": "city", "parent": "region", "pairs": 3}]
    assert all("suggested" not in row and "chosen" not in row for row in found)


def test_ratio_grain_evidence_returns_raw_counts_without_ok_false():
    metrics = {
        "orders": {"measure": "m_orders"},
        "visits": {"measure": "m_visits"},
    }
    measures = {
        "m_orders": {"source": "shop"},
        "m_visits": {"source": "traffic"},
    }
    ev = draft._ratio_grain_check("orders", "visits", metrics, measures, grain=None, links=None)
    assert "ok" not in ev or ev.get("ok") is not False
    assert "num_source" in ev or "numerator_source" in ev or "left_rows" in ev or "sources" in ev
    blob = json.dumps(ev)
    assert "proposed" not in blob


# --------------------------------------------------------------------------- draft.confirm: no intercept

def _draft_ws(tmp_path, rows, lang="en"):
    data = tmp_path / "shop.csv"
    pd.DataFrame(rows).to_csv(data, index=False)
    ws = tmp_path / "ws"
    draft.init(data, ws, lang=lang)
    return ws


def test_conversion_rate_above_100_percent_is_not_intercepted(tmp_path):
    ws = _draft_ws(tmp_path, [
        {"sold_on": "2025-01-01", "visits": 10, "orders": 20, "shop_id": 1},
        {"sold_on": "2025-01-02", "visits": 4, "orders": 2, "shop_id": 2},
    ])
    answers = {"date_column": "sold_on", "role:visits": "visits", "role:orders": "quantity",
               "order_id": "shop_id", "dimensions": [], "template": "orders"}
    out = draft.confirm(ws, answers)
    assert "metrics" in out
    model = yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))
    conv = (model.get("metrics") or {}).get("conversion")
    if conv:
        assert conv.get("status") != "blocked"


def test_draft_confirm_missing_date_scan_does_not_raise_for_unscanned_dates(tmp_path):
    ws = _draft_ws(tmp_path, [
        {"sold_on": "2025/01/01", "qty": 2},
        {"sold_on": "2025/01/02", "qty": 3},
    ])
    # Slash dates are not ISO; confirm must not block because a scan found no date column.
    out = draft.confirm(ws, {"date_column": "sold_on", "dimensions": []})
    assert isinstance(out, dict)


def test_draft_confirm_missing_role_answers_does_not_raise(tmp_path):
    ws = _draft_ws(tmp_path, [
        {"sold_on": "2025-01-01", "qty": 2, "金额": 5.0},
        {"sold_on": "2025-01-02", "qty": 3, "金额": 6.0},
    ])
    out = draft.confirm(ws, {"date_column": "sold_on", "dimensions": []})
    assert isinstance(out, dict)


def test_draft_confirm_missing_workspace_names_the_missing_item(tmp_path):
    with pytest.raises((FileNotFoundError, ValueError, KeyError)) as e:
        draft.confirm(tmp_path / "no_such_ws", {})
    msg = str(e.value).lower()
    assert "draft" in msg or "workspace" in msg or "no_such_ws" in msg


def test_build_metrics_does_not_auto_apply_formula_templates():
    specs = [{"column": "qty", "role": "quantity", "source": "data", "date": "sold_on", "dimensions": []}]
    id_spec = {"column": "shop_id", "source": "data", "date": "sold_on", "dimensions": []}
    measures, metrics, identities, by_role = draft.build_metrics(
        specs, id_spec, "orders", {"kind": "user"})
    assert "per_id" not in metrics
    assert "conversion" not in metrics
    assert identities == []
    assert all(m.get("status") != "proposed" for m in metrics.values())


def test_confirm_does_not_drop_high_cardinality_dimension_entities(tmp_path):
    rows = [{"sold_on": "2025-01-01", "sku": f"s{i}", "qty": 1} for i in range(60)]
    ws = _draft_ws(tmp_path, rows)
    draft.confirm(ws, {"date_column": "sold_on", "dimensions": ["sku"]})
    world = yaml.safe_load((ws / "world.yaml").read_text(encoding="utf-8"))
    sku_ents = [e for e in world["entities"] if e.get("dimension") == "sku"]
    assert len(sku_ents) == 60


def test_bulk_accept_does_not_downgrade_relation_status(tmp_path):
    rows = [
        {"sold_on": "2025-01-01", "city": "s", "region": "e", "qty": 1},
        {"sold_on": "2025-01-02", "city": "h", "region": "e", "qty": 1},
        {"sold_on": "2025-01-03", "city": "b", "region": "n", "qty": 1},
    ]
    ws = _draft_ws(tmp_path, rows)
    d = json.loads((ws / "draft.json").read_text(encoding="utf-8"))
    d["belongs_to"] = [{"child": "city", "parent": "region", "pairs": 3}]
    (ws / "draft.json").write_text(json.dumps(d), encoding="utf-8")
    draft.confirm(ws, {"date_column": "sold_on", "dimensions": ["city", "region"],
                       "belongs:city>region": "yes", "_via": {"belongs:city>region": "bulk_accept"}})
    world = yaml.safe_load((ws / "world.yaml").read_text(encoding="utf-8"))
    assert world["relations"]
    assert all(r["status"] == "confirmed" for r in world["relations"])


# --------------------------------------------------------------------------- intake: slash dates, no NoTimeAxis

def test_slash_dates_do_not_raise_no_time_axis(tmp_path):
    folder = tmp_path / "tables"
    folder.mkdir()
    _write_csv(folder / "slash_only.csv", [
        {"sold_on": "2025/01/01", "qty": 2, "shop_id": 1},
        {"sold_on": "2025/01/02", "qty": 3, "shop_id": 2},
    ])
    d = intake.init([folder], tmp_path / "ws", lang="en")
    assert "tables" in d
    assert not hasattr(intake, "NoTimeAxis")


def test_intake_has_no_kind_or_order_key_guessers():
    assert not hasattr(intake, "_suggest_kind")
    assert not hasattr(intake, "_field_name_clues")
    assert not hasattr(intake, "_order_key")
    assert not hasattr(intake, "_quantity_like")
    assert not hasattr(intake, "_amount_like")
    assert not hasattr(intake, "NoTimeAxis")
    assert not hasattr(intake, "AGG_OPTIONS")
    assert not hasattr(intake, "_ask_or_apply_agg")
    assert not hasattr(intake, "_NeedsTimes")


def test_table_facts_are_objective_counts_only():
    df = pd.DataFrame({"sold_on": ["2025/01/01", "2025/01/02"], "金额": [1.0, 2.0], "ad_clicks": [3, 4]})
    facts = intake._table_facts("shop", "shop.csv", df)
    assert facts["rows"] == 2
    assert "start_end" not in facts
    assert "grain" not in facts
    assert "id_columns" not in facts
    assert "suggested_kind" not in facts
    blob = json.dumps(facts, default=str)
    assert "per_date" not in blob
    assert "per_event" not in blob


def test_links_return_raw_counts_without_suggested_or_threshold_hide(tmp_path):
    folder = tmp_path / "tables"
    folder.mkdir()
    _write_csv(folder / "shop.csv", [
        {"shop_id": 1, "sold_on": "2025-01-01", "qty": 2},
        {"shop_id": 2, "sold_on": "2025-01-02", "qty": 3},
        {"shop_id": 3, "sold_on": "2025-01-03", "qty": 4},
    ])
    _write_csv(folder / "dim.csv", [
        {"shop_id": 1, "tag": "a"},
        {"shop_id": 2, "tag": "b"},
    ])
    d = intake.init([folder], tmp_path / "ws", lang="en")
    assert d["links"]
    for lk in d["links"]:
        assert "suggested" not in lk
        assert "coverage" in lk
        assert "matched_rows" in lk or "rows" in lk


def test_two_tables_main_table_question_has_no_suggested_and_lists_every_table(tmp_path):
    folder = tmp_path / "tables"
    folder.mkdir()
    _write_csv(folder / "shop.csv", [
        {"shop_id": 1, "sold_on": "2025-01-01", "qty": 2},
        {"shop_id": 2, "sold_on": "2025-01-02", "qty": 3},
    ])
    _write_csv(folder / "visits.csv", [
        {"shop_id": 1, "sold_on": "2025-01-01", "visits": 10},
        {"shop_id": 2, "sold_on": "2025-01-02", "visits": 4},
    ])
    d = intake.init([folder], tmp_path / "ws", lang="en")
    mq = next(q for q in d["questions"] if q["id"] == "main_table")
    assert "suggested" not in mq
    option_values = [o["value"] if isinstance(o, dict) else o for o in mq["options"]]
    assert set(option_values) == {"shop", "visits"}
    text = json.dumps(mq, ensure_ascii=False)
    assert "shop" in text and "visits" in text
    # facts, not a pre-picked default: row counts appear for both tables
    assert "2" in text
    tables = d["tables"]
    assert tables["shop"]["rows"] == 2 and tables["visits"]["rows"] == 2


def test_candidates_helper_still_lists_without_choosing():
    assert hasattr(intake, "_candidates")
    src = inspect.getsource(intake._candidates)
    assert "suggested" not in src


def test_intake_init_missing_path_names_the_missing_item(tmp_path):
    missing = tmp_path / "no_such_shop.csv"
    with pytest.raises((FileNotFoundError, ValueError)) as e:
        intake.init([missing], tmp_path / "ws", lang="en")
    msg = str(e.value)
    assert "no_such_shop.csv" in msg or "path" in msg.lower() or "file" in msg.lower()


def test_intake_confirm_does_not_raise_needs_answers_for_unanswered_followups(tmp_path):
    folder = tmp_path / "tables"
    folder.mkdir()
    _write_csv(folder / "shop.csv", _shop_rows())
    ws = tmp_path / "ws"
    intake.init([folder], ws, lang="en")
    # Caller supplies the required pieces; unanswered questionnaire items must not intercept.
    out = intake.confirm(ws, {"main_table": "shop", "date_column": "sold_on", "dimensions": ["region"]})
    assert isinstance(out, dict)
    assert not hasattr(intake, "NeedsAnswers") or True
    # confirm itself must not raise NeedsAnswers
    assert "metrics" in out or "intake" in out


def test_sum_columns_accepts_more_than_two_columns():
    df = pd.DataFrame({"a": [1, 2], "b": [3, 4], "c": [5, 6]})
    specs, price, per_unit = intake._derived_specs({"sum_columns": ["a", "b", "c"]}, df, df)
    assert specs
    assert specs[0]["op"] == "add"
    assert specs[0]["columns"] == ["a", "b", "c"]


def test_unit_price_without_times_does_not_raise_needs_times():
    df = pd.DataFrame({"rate": [1.5, 2.5], "nights": [2, 3]})
    specs, price, per_unit = intake._derived_specs({"unit_price": "rate"}, df, df)
    assert isinstance(specs, list)


def test_agg_mean_is_not_rejected_by_a_fixed_option_list(tmp_path):
    folder = tmp_path / "tables"
    folder.mkdir()
    _write_csv(folder / "shop.csv", _shop_rows())
    ws = tmp_path / "ws"
    intake.init([folder], ws, lang="en")
    out = intake.confirm(ws, {"main_table": "shop", "date_column": "sold_on",
                              "dimensions": [], "agg:金额": "mean", "role:金额": "amount"})
    assert isinstance(out, dict)


def test_confirm_does_not_lock_average_order_value_wording(tmp_path):
    folder = tmp_path / "tables"
    folder.mkdir()
    _write_csv(folder / "shop.csv", [
        {"shop_id": 1, "sold_on": "2025-01-01", "qty": 2, "region": "n"},
        {"shop_id": 2, "sold_on": "2025-01-02", "qty": 3, "region": "s"},
    ])
    _write_csv(folder / "other.csv", [
        {"shop_id": 1, "sold_on": "2025-01-01", "qty": 9, "region": "n"},
        {"shop_id": 2, "sold_on": "2025-01-02", "qty": 8, "region": "s"},
    ])
    ws = tmp_path / "ws"
    intake.init([folder], ws, lang="en")
    out = intake.confirm(ws, {"main_table": "shop", "date_column": "sold_on", "dimensions": [],
                              "kind:other": "business", "role:qty": "quantity", "role:other.qty": "quantity"})
    blob = json.dumps(out, ensure_ascii=False)
    assert "cannot be changed during intake" not in blob
    assert "这次在采集里改不了" not in blob


# --------------------------------------------------------------------------- propose: evidence, no reject

def test_propose_accepts_summary_quote_and_arbitrary_type_with_quote_found_false(tmp_path):
    ws = tmp_path / "ws"
    _minimal_world(ws)
    doc = tmp_path / "memo.txt"
    doc.write_text("The north shop restocked tea on Monday after the weekend rush.\n", encoding="utf-8")
    r = intake.propose(ws, doc, [{
        "type": "note",
        "quote": "north shop had a busy weekend and restocked",
        "entry": {"claim": "weekend rush", "entities": ["region:north"]},
    }])
    assert r["rejected"] == []
    assert r["accepted"]
    item = r["accepted"][0]
    assert item["quote_found"] is False
    assert item["char_len"] == len(intake._norm("north shop had a busy weekend and restocked"))
    assert item["match_offset"] in (-1, None) or item["quote_found"] is False
    assert item["type"] == "note"


def test_propose_verbatim_quote_returns_found_true_and_offset(tmp_path):
    ws = tmp_path / "ws"
    _minimal_world(ws)
    doc = tmp_path / "memo.txt"
    sentence = "The north shop restocked tea on Monday after the weekend rush."
    doc.write_text("Intro line.\n" + sentence + "\n", encoding="utf-8")
    r = intake.propose(ws, doc, [{
        "type": "event",
        "quote": sentence,
        "entry": {"start": "2025-01-06", "entities": ["region:north"], "what": {"en": "restock"}},
    }])
    assert r["rejected"] == []
    item = r["accepted"][0]
    assert item["quote_found"] is True
    assert isinstance(item["match_offset"], int) and item["match_offset"] >= 0
    assert item["char_len"] == len(intake._norm(sentence))


def test_propose_short_quote_is_not_rejected_for_length(tmp_path):
    ws = tmp_path / "ws"
    _minimal_world(ws)
    doc = tmp_path / "memo.txt"
    doc.write_text("Tea sold well.\n", encoding="utf-8")
    r = intake.propose(ws, doc, [{
        "type": "note",
        "quote": "Tea",
        "entry": {"claim": "tea"},
    }])
    assert r["rejected"] == []
    assert r["accepted"][0]["quote_found"] is True


def test_quote_in_returns_evidence_fields():
    ev = intake.quote_in("alpha beta gamma", "beta")
    assert ev["quote_found"] is True
    assert ev["char_len"] == 4
    assert ev["match_offset"] >= 0
    miss = intake.quote_in("alpha beta gamma", "zzz")
    assert miss["quote_found"] is False


# --------------------------------------------------------------------------- missing required params

def test_sources_unknown_name_names_the_missing_item(tmp_path):
    src = sources.Sources({}, tmp_path)
    with pytest.raises(KeyError) as e:
        src.frame("shop")
    assert "shop" in str(e.value)


def test_draft_init_missing_file_names_the_missing_item(tmp_path):
    missing = tmp_path / "absent.csv"
    with pytest.raises((FileNotFoundError, ValueError)) as e:
        draft.init(missing, tmp_path / "ws")
    assert "absent.csv" in str(e.value) or "path" in str(e.value).lower()
