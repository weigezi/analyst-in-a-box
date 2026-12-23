"""Card 6 follow-up: answers are stored exactly as the user gave them; no verdict is made up for them."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import confirm_card, draft


def _ws(tmp: Path) -> Path:
    ws = tmp / "ws"
    ws.mkdir()
    pd.DataFrame({"order_id": [1, 2], "region": ["north", "south"], "col_a": ["x", "y"], "col_b": ["x", "q"]}).to_csv(
        ws / "data.csv", index=False)
    draft._dump(ws / "project.yaml", {"name": "neutral_shop", "language": "en",
                                      "sources": {"data": {"type": "csv", "path": "data.csv"}}})
    draft._dump(ws / "model.yaml", {"north_star": "sales_total", "measures": {}, "metrics": {}, "dimensions": {},
                                    "families": {"custom_x": {"id": "custom_x", "columns": ["region"],
                                                              "status": "proposed",
                                                              "source": {"kind": "inferred", "by": "agent"}}}})
    draft._dump(ws / "rules.yaml", {"params": {}})
    draft._dump(ws / "world.yaml", {"entities": [], "relations": [], "mechanisms": [], "events": [], "actions": []})
    return ws


def _model(ws: Path) -> dict:
    return yaml.safe_load((ws / "model.yaml").read_text(encoding="utf-8"))


# --- an answer is stored as the word the user wrote ---


@pytest.mark.parametrize("word", ["yes", "confirm", "no", "reject", "不对", "maybe later"])
def test_family_answer_word_is_kept_and_no_status_is_made_from_it(tmp_path, word):
    ws = _ws(tmp_path)
    confirm_card.confirm_card(ws, {"family:custom_x": word})
    item = _model(ws)["families"]["custom_x"]
    assert item["status"] == "proposed"
    assert item["answered"] == word
    assert item["source"] == {"kind": "inferred", "by": "agent"}


@pytest.mark.parametrize("word", ["reject", "不对", "yes"])
@pytest.mark.parametrize("flag,status", [(True, "confirmed"), (False, "rejected")])
def test_mapping_answer_keeps_the_whole_original_and_the_users_quote(tmp_path, word, flag, status):
    ws = _ws(tmp_path)
    raw = {"confirmed": flag, "action": word, "quote": "this is what I said"}
    confirm_card.confirm_card(ws, {"must:grain": raw, "relation:col_a~col_b": raw, "decomp:d1": raw})
    model = _model(ws)
    items = [model["must_answer"]["grain"], model["relations"][0], model["decompositions"][0]]
    for item in items:
        assert item["status"] == status
        assert item["answered"] == raw
        assert item["source"] == {"kind": "user", "date": item["source"]["date"], "quote": "this is what I said"}


def test_rejected_answer_is_not_turned_into_confirmed_user_item(tmp_path):
    ws = _ws(tmp_path)
    confirm_card.confirm_card(ws, {"family:custom_x": {"confirmed": False, "quote": "wrong grouping"}})
    item = _model(ws)["families"]["custom_x"]
    assert item["status"] != "confirmed"
    assert item["columns"] == ["region"]


def test_unknown_changes_no_status_or_source_but_the_answer_is_kept(tmp_path):
    ws = _ws(tmp_path)
    before = _model(ws)["families"]["custom_x"]
    confirm_card.confirm_card(ws, {"family:custom_x": "unknown"})
    item = _model(ws)["families"]["custom_x"]
    assert item["status"] == before["status"]
    assert item["source"] == before["source"]
    assert item["answered"] == "unknown"


def test_mapping_without_a_word_makes_no_verdict(tmp_path):
    ws = _ws(tmp_path)
    confirm_card.confirm_card(ws, {"family:custom_x": {"quote": "only a remark"}})
    item = _model(ws)["families"]["custom_x"]
    assert item["status"] == "proposed"
    assert item["source"]["kind"] == "inferred"
    assert item["answered"] == {"quote": "only a remark"}


def test_edit_merges_the_users_fields_and_keeps_the_original(tmp_path):
    ws = _ws(tmp_path)
    raw = {"action": "edit", "columns": ["region", "col_a"], "quote": "add col_a"}
    out = confirm_card.confirm_card(ws, {"family:custom_x": raw})
    item = _model(ws)["families"]["custom_x"]
    assert out["edited"] is True
    assert item["columns"] == ["region", "col_a"]
    assert item["answered"] == raw
    assert item["status"] == "proposed"  # an edit alone is not a confirmation


def test_a_second_answer_replaces_the_first_with_what_was_just_written(tmp_path):
    ws = _ws(tmp_path)
    confirm_card.confirm_card(ws, {"family:custom_x": {"confirmed": True, "quote": "yes"}})
    confirm_card.confirm_card(ws, {"family:custom_x": {"confirmed": False, "quote": "no"}})
    item = _model(ws)["families"]["custom_x"]
    assert item["status"] == "rejected"
    assert item["answered"] == {"confirmed": False, "quote": "no"}


def test_industry_answer_with_a_word_is_stored_as_given(tmp_path):
    ws = _ws(tmp_path)
    confirm_card.confirm_card(ws, {"industry": {"select": "travel", "confirmed": False, "quote": "not travel"}})
    ind = _model(ws)["industry"]
    assert ind["status"] == "rejected"
    assert ind["answered"] == {"select": "travel", "confirmed": False, "quote": "not travel"}


# --- no quote is made up ---


def test_no_quote_is_invented_when_the_user_gave_no_text(tmp_path):
    ws = _ws(tmp_path)
    confirm_card.confirm_card(ws, {"family:custom_x": {"confirmed": True}})
    item = _model(ws)["families"]["custom_x"]
    assert item["status"] == "confirmed"
    assert item["source"]["quote"] is None
    assert "family:custom_x" not in str(item["source"])


def test_users_own_quote_is_kept_verbatim(tmp_path):
    ws = _ws(tmp_path)
    confirm_card.confirm_card(ws, {"family:custom_x": {"confirmed": True, "quote": "keep region as is"}})
    assert _model(ws)["families"]["custom_x"]["source"]["quote"] == "keep region as is"


# --- one unknown key does not sink the batch ---


def test_unknown_keys_are_listed_and_the_rest_is_stored(tmp_path):
    ws = _ws(tmp_path)
    out = confirm_card.confirm_card(ws, {"zzz:one": "yes", "family:custom_x": {"confirmed": True}, "candidate:n1": "yes", "qqq": 1})
    assert out["unhandled_keys"] == ["zzz:one", "candidate:n1", "qqq"]
    assert _model(ws)["families"]["custom_x"]["status"] == "confirmed"
    world = yaml.safe_load((ws / "world.yaml").read_text(encoding="utf-8"))
    assert "candidates" not in world


def test_no_unknown_keys_gives_an_empty_list(tmp_path):
    ws = _ws(tmp_path)
    out = confirm_card.confirm_card(ws, {"family:custom_x": "yes"})
    assert out["unhandled_keys"] == []


def test_answers_that_are_not_a_mapping_still_say_so(tmp_path):
    ws = _ws(tmp_path)
    with pytest.raises(confirm_card.ConfirmCardError) as ei:
        confirm_card.confirm_card(ws, ["family:custom_x"])
    assert ei.value.error_id == "answers_invalid"


# --- explore: evidence for any kind word, items stored as sent, user answers of any word survive a re-run ---

from aib import explore  # noqa: E402


def _explore_ws(tmp: Path, df: pd.DataFrame) -> Path:
    ws = tmp / "ws2"
    ws.mkdir()
    df.to_csv(ws / "data.csv", index=False)
    draft._dump(ws / "project.yaml", {"name": "neutral_shop", "language": "en",
                                      "sources": {"data": {"type": "csv", "path": "data.csv"}}})
    draft._dump(ws / "model.yaml", {"north_star": "amount", "measures": {}, "metrics": {}, "dimensions": {}})
    draft._dump(ws / "rules.yaml", {"params": {}})
    draft._dump(ws / "world.yaml", {"entities": [], "relations": [], "mechanisms": [], "events": [], "actions": []})
    return ws


def _df() -> pd.DataFrame:
    return pd.DataFrame({
        "order_id": [1, 2, 3],
        "region": ["north", "south", "east"],
        "amount": [100.0, 50.0, 30.0],
        "part_a": [60.0, 20.0, 10.0],
        "part_b": [30.0, 30.0, 20.0],
        "col_a": ["x", "y", "z"],
    })


def _write(path: Path, payload: dict) -> Path:
    path.write_text(yaml.safe_dump(payload, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


@pytest.mark.parametrize("kind", ["sum_of", "exclusive_additive", None])
def test_whole_and_parts_get_evidence_whatever_the_kind_word(tmp_path, kind):
    ws = _explore_ws(tmp_path, _df())
    rel = {"whole": "amount", "parts": ["part_a", "part_b"]}
    if kind:
        rel["kind"] = kind
    out = explore.explore(ws, _write(tmp_path / "e.yaml", {"families": {"custom_x": {"columns": ["region"]}},
                                                             "relations": [rel]}))
    assert len(out["exclusive_additive"]) == 1
    row = out["exclusive_additive"][0]
    assert row["max_abs_diff"] == pytest.approx(10.0)
    assert row["unclosed_rows"] == 1


def test_relation_without_whole_and_parts_gets_no_closure_evidence(tmp_path):
    ws = _explore_ws(tmp_path, _df())
    out = explore.explore(ws, _write(tmp_path / "e.yaml", {"families": {"custom_x": {"columns": ["region"]}},
                                                             "relations": [{"kind": "same", "a": "col_a", "b": "region"}]}))
    assert out["exclusive_additive"] == []


def test_items_are_stored_exactly_as_the_ai_sent_them(tmp_path):
    ws = _explore_ws(tmp_path, _df())
    sent = {
        "families": {"custom_x": {"columns": ["region"]}, "custom_y": {"columns": ["col_a"], "status": "my_word"}},
        "dimensions": {"region": {"family": "custom_x"}},
        "decompositions": [{"id": "d1", "whole": "amount", "parts": ["part_a", "part_b"]}],
        "relations": [{"kind": "same", "a": "col_a", "b": "region"}],
        "industry": {"selected": "somewhere"},
    }
    explore.explore(ws, _write(tmp_path / "e.yaml", sent))
    model = _model(ws)
    assert model["families"]["custom_x"] == {"columns": ["region"], "id": "custom_x"}
    assert model["families"]["custom_y"] == {"columns": ["col_a"], "status": "my_word", "id": "custom_y"}
    assert model["dimension_fields"]["region"] == {"family": "custom_x", "column": "region"}
    assert model["decompositions"] == sent["decompositions"]
    assert model["relations"] == sent["relations"]
    assert model["industry"] == sent["industry"]


@pytest.mark.parametrize("word", ["no", "reject", "不对", "maybe later", "yes"])
def test_rerun_keeps_an_item_the_user_answered_with_any_word(tmp_path, word):
    ws = _explore_ws(tmp_path, _df())
    first = {"families": {"custom_x": {"columns": ["region"]}},
             "decompositions": [{"id": "d1", "whole": "amount", "parts": ["part_a"]}]}
    explore.explore(ws, _write(tmp_path / "e.yaml", first))
    confirm_card.confirm_card(ws, {"family:custom_x": word, "decomp:d1": word})
    kept = _model(ws)
    second = {"families": {"custom_x": {"columns": ["col_a"]}},
              "decompositions": [{"id": "d1", "whole": "amount", "parts": ["part_b"]}]}
    explore.explore(ws, _write(tmp_path / "e2.yaml", second))
    after = _model(ws)
    assert after["families"]["custom_x"] == kept["families"]["custom_x"]
    assert after["families"]["custom_x"]["columns"] == ["region"]
    assert after["decompositions"] == kept["decompositions"]


def test_rerun_still_replaces_an_item_nobody_answered(tmp_path):
    ws = _explore_ws(tmp_path, _df())
    explore.explore(ws, _write(tmp_path / "e.yaml", {"families": {"custom_x": {"columns": ["region"]}}}))
    explore.explore(ws, _write(tmp_path / "e2.yaml", {"families": {"custom_x": {"columns": ["col_a"]}}}))
    assert _model(ws)["families"]["custom_x"]["columns"] == ["col_a"]


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_card_text_does_not_teach_a_fixed_answer_list(tmp_path, lang):
    ws = _explore_ws(tmp_path, _df())
    proj = yaml.safe_load((ws / "project.yaml").read_text(encoding="utf-8"))
    proj["language"] = lang
    draft._dump(ws / "project.yaml", proj)
    explore.explore(ws, _write(tmp_path / "e.yaml", {"families": {"custom_x": {"columns": ["region"]}}}))
    card = yaml.safe_load((ws / "card.yaml").read_text(encoding="utf-8"))
    body = next(s for s in card["sections"] if s["id"] == "approval")["body"][lang]
    assert "not_yet" not in body
    assert "confirm|edit|unknown" not in body
    assert "stored" in body or "原样" in body


# --- tools/eval_understanding.py: imports, runs, and prints numbers only ---

import importlib.util  # noqa: E402
import json  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "eval_understanding.py"


def _load_tool():
    spec = importlib.util.spec_from_file_location("eval_understanding_tool", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_eval_understanding_tool_imports():
    mod = _load_tool()
    assert callable(mod.main)
    assert callable(mod.eval_table)


def test_eval_understanding_tool_runs_on_one_fictional_table_and_gives_numbers_only(tmp_path, monkeypatch, capsys):
    import aib.card

    # the old run gate belongs to another change; the tool is exercised without it
    monkeypatch.setattr(aib.card, "check_card_gate", lambda ws, config, *, gate_caller=None: {
        "state": "absent", "reason": "not under test", "approved_at": None, "card_hash": None,
        "data_changed_since_approval": False, "exempt_reason": None}, raising=False)
    mod = _load_tool()
    monkeypatch.setattr(mod, "TABLES", ["03_travel_bookings"])
    assert mod.main(["--tmpdir", str(tmp_path / "tmp")]) == 0
    payload = json.loads(capsys.readouterr().out)
    row = payload["per_table"][0]
    assert row["table_id"] == "03_travel_bookings"
    for gone in ("relations_expected_pass", "relations_active"):
        assert gone not in row
        assert gone not in payload["totals"]
    by_id = {r["id"]: r for r in row["relation_evidence"]}
    ev = by_id["booking_id~ticket_id"]
    assert ev["match_rows"] + ev["mismatch_rows"] + ev["null_rows"] == 660
    assert row["relations_judged"] == len(row["relation_evidence"])


# --- the options list shown on the card still exists (it replaces the deleted travel-options assertion) ---


def test_card_lists_the_industry_options_and_suggests_nothing_unless_the_file_did(tmp_path):
    ws = _explore_ws(tmp_path, _df())
    explore.explore(ws, _write(tmp_path / "e.yaml", {"families": {"custom_x": {"columns": ["region"]}}}))
    card = yaml.safe_load((ws / "card.yaml").read_text(encoding="utf-8"))
    body = next(s for s in card["sections"] if s["id"] == "industry_prior")["body"]
    assert body["options"] == explore.INDUSTRY_CARD_OPTIONS
    assert "travel" in body["options"]
    assert body["suggested"] is None
