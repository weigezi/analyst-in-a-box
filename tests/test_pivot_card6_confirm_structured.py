"""Card 6: only a structured boolean in the "confirmed" field confirms or rejects an answer.

The user's words are stored exactly as given for the reader; no script reads them, and an answer without a boolean
leaves the item as it was, with a record of what was received. Every table here is invented.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib import confirm_card, draft


def _ws(tmp: Path) -> Path:
    ws = tmp / "ws"
    ws.mkdir()
    pd.DataFrame({"order_id": [1, 2], "region": ["north", "south"], "col_a": ["x", "y"]}).to_csv(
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


def _item(ws: Path) -> dict:
    return _model(ws)["families"]["custom_x"]


KEY = "family:custom_x"


# (a) words alone, no boolean field: nothing is confirmed, the words are kept

@pytest.mark.parametrize("word", ["yes", "confirm", "Yes", "是", "确认", "ok"])
def test_a_bare_word_without_a_boolean_leaves_the_item_unconfirmed_and_is_kept(tmp_path, word):
    ws = _ws(tmp_path)
    out = confirm_card.confirm_card(ws, {KEY: word})
    item = _item(ws)
    assert item["status"] == "proposed"
    assert item["source"] == {"kind": "inferred", "by": "agent"}
    assert item["answered"] == word
    assert out["received"][KEY]["confirmed"] is None
    assert out["received"][KEY]["received"]["value"] == repr(word)


@pytest.mark.parametrize("word", ["yes", "confirm", "edit-free words"])
def test_a_mapping_with_only_an_action_word_leaves_the_item_unconfirmed(tmp_path, word):
    ws = _ws(tmp_path)
    raw = {"action": word, "quote": "this is what I said"}
    confirm_card.confirm_card(ws, {KEY: raw, "must:grain": raw, "relation:col_a~region": raw, "decomp:d1": raw})
    model = _model(ws)
    for item in (model["families"]["custom_x"], model["must_answer"]["grain"], model["relations"][0],
                 model["decompositions"][0]):
        assert item.get("status") in (None, "proposed")
        assert item["answered"] == raw


# (b) a refusing word without a boolean is not a veto

@pytest.mark.parametrize("word", ["no", "reject", "否", "不对", "No"])
def test_b_a_refusing_word_without_a_boolean_is_not_a_rejection(tmp_path, word):
    ws = _ws(tmp_path)
    out = confirm_card.confirm_card(ws, {KEY: word})
    item = _item(ws)
    assert item["status"] == "proposed"
    assert item["answered"] == word
    assert out["received"][KEY]["confirmed"] is None


def test_b_a_mapping_with_a_refusing_action_word_is_not_a_rejection(tmp_path):
    ws = _ws(tmp_path)
    raw = {"action": "reject", "quote": "wrong grouping"}
    confirm_card.confirm_card(ws, {KEY: raw})
    item = _item(ws)
    assert item["status"] == "proposed"
    assert item["answered"] == raw


# (c) the boolean decides; the words are stored as they are

def test_c_confirmed_true_confirms_even_when_the_words_say_no(tmp_path):
    ws = _ws(tmp_path)
    raw = {"confirmed": True, "quote": "no"}
    out = confirm_card.confirm_card(ws, {KEY: raw})
    item = _item(ws)
    assert item["status"] == "confirmed"
    assert item["answered"] == raw
    assert item["source"]["kind"] == "user"
    assert item["source"]["quote"] == "no"
    assert out["received"][KEY]["confirmed"] is True


def test_c_confirmed_true_with_a_conflicting_action_word_still_confirms(tmp_path):
    ws = _ws(tmp_path)
    raw = {"confirmed": True, "action": "reject", "quote": "不对"}
    confirm_card.confirm_card(ws, {KEY: raw, "must:grain": raw})
    assert _item(ws)["status"] == "confirmed"
    assert _model(ws)["must_answer"]["grain"]["status"] == "confirmed"
    assert _item(ws)["answered"] == raw


# (d) confirmed false rejects

def test_d_confirmed_false_rejects_even_when_the_words_say_yes(tmp_path):
    ws = _ws(tmp_path)
    raw = {"confirmed": False, "quote": "yes"}
    out = confirm_card.confirm_card(ws, {KEY: raw})
    item = _item(ws)
    assert item["status"] == "rejected"
    assert item["answered"] == raw
    assert item["source"]["quote"] == "yes"
    assert out["received"][KEY]["confirmed"] is False


def test_d_a_later_boolean_replaces_the_earlier_one_and_a_later_word_changes_nothing(tmp_path):
    ws = _ws(tmp_path)
    confirm_card.confirm_card(ws, {KEY: {"confirmed": True}})
    confirm_card.confirm_card(ws, {KEY: "no"})
    assert _item(ws)["status"] == "confirmed"
    assert _item(ws)["answered"] == "no"
    confirm_card.confirm_card(ws, {KEY: {"confirmed": False}})
    assert _item(ws)["status"] == "rejected"


# (e) a mapping with no recognised field: unconfirmed, evidence, no error

def test_e_an_unrelated_mapping_is_unconfirmed_has_evidence_and_does_not_raise(tmp_path):
    ws = _ws(tmp_path)
    out = confirm_card.confirm_card(ws, {KEY: {"foo": "bar"}, "zzz:one": {"foo": "bar"}})
    item = _item(ws)
    assert item["status"] == "proposed"
    assert item["answered"] == {"foo": "bar"}
    ev = out["received"][KEY]
    assert ev["confirmed"] is None
    assert ev["received"]["field"] is None
    assert ev["received"]["type"] == "dict"
    assert "foo" in ev["received"]["value"]
    assert out["received"]["zzz:one"]["confirmed"] is None
    assert out["unhandled_keys"] == ["zzz:one"]


def test_e_industry_bare_pick_is_recorded_but_not_confirmed(tmp_path):
    ws = _ws(tmp_path)
    out = confirm_card.confirm_card(ws, {"industry": "travel"})
    ind = _model(ws)["industry"]
    assert ind["selected"] == "travel"
    assert ind["answered"] == "travel"
    assert ind.get("status") != "confirmed"
    assert out["received"]["industry"]["confirmed"] is None


# (f) a boolean-looking value that is not a boolean does not count

@pytest.mark.parametrize("value", ["true", "True", "false", "yes", 1, 0, None, [], {"x": 1}])
def test_f_a_confirmed_field_that_is_not_a_boolean_changes_nothing(tmp_path, value):
    ws = _ws(tmp_path)
    raw = {"confirmed": value, "quote": "as said"}
    out = confirm_card.confirm_card(ws, {KEY: raw})
    item = _item(ws)
    assert item["status"] == "proposed"
    assert item["answered"] == raw
    ev = out["received"][KEY]
    assert ev["confirmed"] is None
    assert ev["received"]["field"] == "confirmed"
    assert ev["received"]["type"] == type(value).__name__


def test_f_an_edit_changes_the_fields_but_only_a_boolean_sets_the_status(tmp_path):
    ws = _ws(tmp_path)
    raw = {"action": "edit", "columns": ["region", "col_a"], "quote": "add col_a"}
    out = confirm_card.confirm_card(ws, {KEY: raw})
    assert out["edited"] is True
    assert _item(ws)["columns"] == ["region", "col_a"]
    assert _item(ws)["status"] == "proposed"
    confirm_card.confirm_card(ws, {KEY: {**raw, "confirmed": True}})
    assert _item(ws)["status"] == "confirmed"


def test_unknown_is_just_another_word_and_changes_nothing_by_itself(tmp_path):
    ws = _ws(tmp_path)
    before = _item(ws)
    confirm_card.confirm_card(ws, {KEY: "unknown"})
    item = _item(ws)
    assert item["status"] == before["status"]
    assert item["source"] == before["source"]
    assert item["answered"] == "unknown"


# (g)(h) an industry answer given as a bare string is a pick, never a confirmation

@pytest.mark.parametrize("word", ["no", "不对"], ids=["g_no", "h_bu_dui"])
def test_g_h_industry_bare_word_stays_unconfirmed_is_kept_and_has_evidence(tmp_path, word):
    ws = _ws(tmp_path)
    out = confirm_card.confirm_card(ws, {"industry": word})
    ind = _model(ws)["industry"]
    assert ind.get("status") not in ("confirmed", "rejected")
    assert "source" not in ind
    assert ind["answered"] == word
    assert out["received"]["industry"]["confirmed"] is None
    got = out["received"]["industry"]["received"]
    assert (got["field"], got["value"], got["type"]) == (None, repr(word), "str")


def test_industry_mapping_with_only_a_word_stays_unconfirmed_and_a_boolean_decides(tmp_path):
    ws = _ws(tmp_path)
    raw = {"select": "travel", "action": "no", "quote": "no"}
    confirm_card.confirm_card(ws, {"industry": raw})
    ind = _model(ws)["industry"]
    assert ind.get("status") not in ("confirmed", "rejected")
    assert ind["answered"] == raw
    confirm_card.confirm_card(ws, {"industry": {**raw, "confirmed": True}})
    assert _model(ws)["industry"]["status"] == "confirmed"


# a card-level answer that is not approve_direction is kept, never dropped

@pytest.mark.parametrize("raw", ["同意", "not_yet", {"action": "not_yet", "quote": "later"}, {"confirmed": True}])
def test_card_level_answer_other_than_approve_direction_is_kept_as_received(tmp_path, raw):
    ws = _ws(tmp_path)
    out = confirm_card.confirm_card(ws, {"card": raw})
    model = _model(ws)
    assert model["card_answered"]["answered"] == raw
    assert "direction_confirmation" not in model
    assert out["approve_direction"] is False
    assert out["direction_confirmation"] is None
    assert "card" in out["received"]
    assert "E2_confirmed" not in (yaml.safe_load((ws / "project.yaml").read_text(encoding="utf-8")).get("onboarding") or {})


def test_card_level_non_approval_leaves_an_earlier_archive_in_place(tmp_path):
    ws = _ws(tmp_path)
    confirm_card.confirm_card(ws, {"card": "approve_direction", "quote": "first"})
    confirm_card.confirm_card(ws, {"card": "同意"})
    model = _model(ws)
    assert model["direction_confirmation"]["quote"] == "first"
    assert model["card_answered"]["answered"] == "同意"


# the type of what arrived is reported, so a word turned into a boolean by YAML is visible

@pytest.mark.parametrize("raw,type_name", [(False, "bool"), (True, "bool"), (0, "int"), ("no", "str"), (None, "NoneType")])
def test_evidence_reports_the_type_of_a_bare_answer(tmp_path, raw, type_name):
    ws = _ws(tmp_path)
    out = confirm_card.confirm_card(ws, {KEY: raw})
    assert out["received"][KEY]["received"]["type"] == type_name
    assert out["received"][KEY]["confirmed"] is None
    assert _item(ws)["status"] == "proposed"


def test_evidence_reports_the_type_of_each_field_of_a_mapping_answer(tmp_path):
    ws = _ws(tmp_path)
    out = confirm_card.confirm_card(ws, {KEY: {"action": False, "quote": "no", "n": 1}})
    got = out["received"][KEY]["received"]
    assert got["type"] == "dict"
    assert got["field_types"] == {"action": "bool", "quote": "str", "n": "int"}
    assert _item(ws)["status"] == "proposed"
