"""L5: opening list shows a written source kind that is not a guess.

Neutral fictional orders only. A non-guess item with no quote shows the saved
source kind and status. inferred, and guessed with no separately written source
kind, stay labelled as guesses.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
import yaml

from aib.defaults import rules as default_rules
from aib.run import run, write_run_outputs
from aib.workspace import Workspace

TODAY = "2026-12-22"
CUR = ["2026-10-01", "2026-10-07"]
BASE = ["2026-09-01", "2026-09-07"]

ZH_GUESS = "AI 猜的"
EN_GUESS = "AI guess"
ZH_CONFIRMED = "你确认过"
EN_CONFIRMED = "You confirmed"

WRITTEN_KINDS = (
    "document",
    "data",
    "system_record",
    "general_knowledge",
    "demo_setting",
    "formula",
    "default",
)


def _dump(path: Path, obj) -> None:
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _jump_rows(*, days=7):
    rows = []
    for month, current in (("2026-09", False), ("2026-10", True)):
        for day in range(1, days + 1):
            for region in ("east", "west", "north", "south"):
                amt = 40 if current and region == "west" else (12 if current else 10)
                rows.append({
                    "day": f"{month}-{day:02d}",
                    "region": region,
                    "channel": "app",
                    "amount": amt,
                    "qty": 2,
                })
    return pd.DataFrame(rows)


def _write_ws(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _jump_rows().to_csv(root / "orders.csv", index=False)
    _dump(root / "project.yaml", {
        "name": "neutral-orders",
        "language": "en",
        "sources": {"orders": {"type": "csv", "path": "orders.csv", "date_columns": ["day"]}},
    })
    _dump(root / "model.yaml", {
        "north_star": "amount",
        "measures": {
            "amount_m": {
                "source": "orders", "agg": "sum", "column": "amount", "date": "day",
                "dimensions": ["region", "channel"],
            },
        },
        "metrics": {"amount": {"label": "Amount", "measure": "amount_m", "unit": "currency"}},
        "dimensions": {
            "region": {"label": "Region", "column": "region"},
            "channel": {"label": "Channel", "column": "channel"},
        },
        "priorities": {},
        "comparisons": [],
        "scopes": {},
    })
    _dump(root / "rules.yaml", default_rules())
    _dump(root / "world.yaml", {"entities": [], "relations": [], "mechanisms": [], "events": [], "actions": []})
    (root / "new_route.json").write_text(json.dumps({"route": "new", "created": TODAY}), encoding="utf-8")
    return root


def _run(root: Path, out: Path) -> dict:
    return run(root, {"metric": "amount", "current": list(CUR), "base": list(BASE), "dimensions": ["region"]}, out_dir=out)


def _read(out: Path, lang: str, kind: str) -> str:
    return (out / f"report.{lang}.{kind}").read_text(encoding="utf-8")


def _line_with(text: str, needle: str) -> str:
    return next(line for line in text.splitlines() if needle in line)


def _assert_conclusion_open(zh: str, en: str) -> None:
    assert "## 结论" in zh
    assert "## Conclusion" in en
    assert "交付前自检没通过" not in zh
    assert "不下结论" not in zh
    assert "Pre-delivery checks failed" not in en
    assert "Not a finding yet" not in en


def _render_sources(tmp_path, sources: list[dict]):
    root = _write_ws(tmp_path / "ws")
    rec = _run(root, tmp_path / "out")
    rec["sources_used"] = sources
    write_run_outputs(Workspace(root), rec, tmp_path / "out")
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    return rec, zh, en


def _assert_written_opening(zh: str, en: str, item_id: str, kind: str, status: str | None) -> None:
    line_zh, line_en = _line_with(zh, item_id), _line_with(en, item_id)
    if status:
        assert f"来源标签：{kind}，状态：{status}，没有原话" in line_zh
        assert f"source label: {kind}, status: {status}, no quote" in line_en
    else:
        assert f"来源标签：{kind}，没有原话" in line_zh
        assert f"source label: {kind}, no quote" in line_en
        assert "状态：" not in line_zh
        assert "status:" not in line_en
    assert ZH_GUESS not in line_zh and ZH_CONFIRMED not in line_zh
    assert EN_GUESS not in line_en and EN_CONFIRMED not in line_en


@pytest.mark.parametrize("kind", WRITTEN_KINDS)
def test_written_source_kind_opening_shows_label_and_status(tmp_path, kind):
    item_id = f"{kind}_scope"
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": item_id, "include": {"region": "west"},
         "origin": "guessed", "source_kind": kind, "status": "proposed", "quote": ""},
    ])
    assert rec["blocked"] is False
    _assert_written_opening(zh, en, item_id, kind, "proposed")
    _assert_conclusion_open(zh, en)


def test_user_proposed_opening_shows_label_and_status(tmp_path):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "user_proposed", "include": {"region": "west"},
         "origin": "guessed", "source_kind": "user", "status": "proposed", "quote": ""},
    ])
    assert rec["blocked"] is False
    _assert_written_opening(zh, en, "user_proposed", "user", "proposed")
    _assert_conclusion_open(zh, en)


def test_user_confirmed_proposed_opening_shows_label_and_status(tmp_path):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "uc_proposed", "include": {"region": "west"},
         "origin": "guessed", "source_kind": "user_confirmed", "status": "proposed", "quote": ""},
    ])
    assert rec["blocked"] is False
    _assert_written_opening(zh, en, "uc_proposed", "user_confirmed", "proposed")
    _assert_conclusion_open(zh, en)


def test_user_confirmed_without_status_opening_does_not_invent_status(tmp_path):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "uc_no_status", "include": {"region": "west"},
         "origin": "guessed", "source_kind": "user_confirmed", "quote": ""},
    ])
    assert rec["blocked"] is False
    _assert_written_opening(zh, en, "uc_no_status", "user_confirmed", None)
    _assert_conclusion_open(zh, en)


def test_user_confirmed_retired_opening_shows_label_and_status(tmp_path):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "uc_retired", "include": {"region": "west"},
         "origin": "guessed", "source_kind": "user_confirmed", "status": "retired", "quote": ""},
    ])
    assert rec["blocked"] is False
    _assert_written_opening(zh, en, "uc_retired", "user_confirmed", "retired")
    _assert_conclusion_open(zh, en)


def test_inferred_opening_stays_guess(tmp_path):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "inferred_scope", "include": {"region": "west"},
         "origin": "guessed", "source_kind": "inferred", "status": "proposed", "quote": ""},
    ])
    assert rec["blocked"] is False
    assert ZH_GUESS in _line_with(zh, "inferred_scope")
    assert EN_GUESS in _line_with(en, "inferred_scope")
    _assert_conclusion_open(zh, en)


def test_guessed_without_source_kind_opening_stays_guess(tmp_path):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "filter", "dimension": "channel", "values": "app",
         "origin": "guessed", "quote": ""},
    ])
    assert rec["blocked"] is False
    assert ZH_GUESS in _line_with(zh, "channel=app")
    assert EN_GUESS in _line_with(en, "channel=app")
    _assert_conclusion_open(zh, en)
