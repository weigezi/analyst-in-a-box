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


@pytest.mark.parametrize("word,status", [
    ("yes", "confirmed"),
    ("confirm", "confirmed"),
    ("no", "rejected"),
    ("reject", "rejected"),
    ("不对", "不对"),
    ("maybe later", "maybe later"),
])
def test_family_answer_status_follows_the_word_and_original_is_kept(tmp_path, word, status):
    ws = _ws(tmp_path)
    confirm_card.confirm_card(ws, {"family:custom_x": word})
    item = _model(ws)["families"]["custom_x"]
    assert item["status"] == status
    assert item["answered"] == word
    assert item["source"]["kind"] == "user"
    assert item["source"]["quote"] == word


@pytest.mark.parametrize("word,status", [("reject", "rejected"), ("不对", "不对"), ("yes", "confirmed")])
def test_mapping_answer_keeps_the_whole_original_and_the_users_quote(tmp_path, word, status):
    ws = _ws(tmp_path)
    raw = {"action": word, "quote": "this is what I said"}
    confirm_card.confirm_card(ws, {"must:grain": raw, "relation:col_a~col_b": raw, "decomp:d1": raw})
    model = _model(ws)
    items = [model["must_answer"]["grain"], model["relations"][0], model["decompositions"][0]]
    for item in items:
        assert item["status"] == status
        assert item["answered"] == raw
        assert item["source"] == {"kind": "user", "date": item["source"]["date"], "quote": "this is what I said"}


def test_rejected_answer_is_not_turned_into_confirmed_user_item(tmp_path):
    ws = _ws(tmp_path)
    confirm_card.confirm_card(ws, {"family:custom_x": {"action": "reject", "quote": "wrong grouping"}})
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
    assert item["status"] == "confirmed"


def test_a_second_answer_replaces_the_first_with_what_was_just_written(tmp_path):
    ws = _ws(tmp_path)
    confirm_card.confirm_card(ws, {"family:custom_x": "yes"})
    confirm_card.confirm_card(ws, {"family:custom_x": "no"})
    item = _model(ws)["families"]["custom_x"]
    assert item["status"] == "rejected"
    assert item["answered"] == "no"


def test_industry_answer_with_a_word_is_stored_as_given(tmp_path):
    ws = _ws(tmp_path)
    confirm_card.confirm_card(ws, {"industry": {"select": "travel", "action": "reject", "quote": "not travel"}})
    ind = _model(ws)["industry"]
    assert ind["status"] == "rejected"
    assert ind["answered"] == {"select": "travel", "action": "reject", "quote": "not travel"}


# --- no quote is made up ---


def test_no_quote_is_invented_when_the_user_gave_no_text(tmp_path):
    ws = _ws(tmp_path)
    confirm_card.confirm_card(ws, {"family:custom_x": {"action": "yes"}})
    item = _model(ws)["families"]["custom_x"]
    assert item["status"] == "confirmed"
    assert item["source"]["quote"] is None
    assert "family:custom_x" not in str(item["source"])


def test_users_own_quote_is_kept_verbatim(tmp_path):
    ws = _ws(tmp_path)
    confirm_card.confirm_card(ws, {"family:custom_x": {"action": "yes", "quote": "keep region as is"}})
    assert _model(ws)["families"]["custom_x"]["source"]["quote"] == "keep region as is"


# --- one unknown key does not sink the batch ---


def test_unknown_keys_are_listed_and_the_rest_is_stored(tmp_path):
    ws = _ws(tmp_path)
    out = confirm_card.confirm_card(ws, {"zzz:one": "yes", "family:custom_x": "yes", "candidate:n1": "yes", "qqq": 1})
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
