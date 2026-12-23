"""L5: a written source with a quote keeps the source, status, and quote.

Neutral fictional orders only. guessed or unconfirmed items with a written
source kind other than inferred show the saved label and quote. They are not
labelled as guesses or confirmations. Confirmed quotes keep the confirmation
phrase. inferred and guessed items with no source kind stay guesses.
"""

from __future__ import annotations

import json
import re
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
ZH_NO_QUOTE = "没有原话"
EN_NO_QUOTE = "no quote"
ZH_CHECKED_EVENT = "没有核对任何外部事件（活动、节假日、调价）和这次变化的关系。"
ZH_LOOKED = "看过"

WRITTEN_KINDS = (
    "document",
    "data",
    "system_record",
    "general_knowledge",
    "demo_setting",
    "formula",
    "default",
    "user",
    "user_confirmed",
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


def _footnote(text: str, lang: str) -> str:
    heading = "这份报告没有检查什么" if lang == "zh" else "What this report did not check"
    parts = text.split(heading, 1)
    assert len(parts) == 2, heading
    rest = parts[1]
    nxt = re.search(r"(?:^## |<h[1-4]\b)", rest, flags=re.M)
    return rest[:nxt.start()] if nxt else rest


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


def _assert_quoted_opening(zh: str, en: str, item_id: str, kind: str, status: str | None, quote: str) -> None:
    line_zh, line_en = _line_with(zh, item_id), _line_with(en, item_id)
    if status:
        assert f"来源标签：{kind}，状态：{status}，原话：{quote}" in line_zh
        assert f"source label: {kind}, status: {status}, quote: {quote}" in line_en
    else:
        assert f"来源标签：{kind}，原话：{quote}" in line_zh
        assert f"source label: {kind}, quote: {quote}" in line_en
        assert "状态：" not in line_zh
        assert "status:" not in line_en
    assert quote in line_zh and quote in line_en
    assert ZH_GUESS not in line_zh and ZH_CONFIRMED not in line_zh and ZH_NO_QUOTE not in line_zh
    assert EN_GUESS not in line_en and EN_CONFIRMED not in line_en and EN_NO_QUOTE not in line_en
    assert "AI 记录" not in line_zh
    fn_zh, fn_en = _footnote(zh, "zh"), _footnote(en, "en")
    assert ZH_CHECKED_EVENT in fn_zh
    assert "核对" in fn_zh
    assert ZH_LOOKED not in fn_zh
    assert "checked" in fn_en.lower()
    assert "looked at" not in fn_en.lower()


@pytest.mark.parametrize("kind", WRITTEN_KINDS)
@pytest.mark.parametrize("origin", ("guessed", "unconfirmed"))
def test_quoted_written_source_opening_keeps_label_status_and_quote(tmp_path, kind, origin):
    item_id = f"{kind}_{origin}"
    quote = f"keep {kind}"
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": item_id, "include": {"region": "west"},
         "origin": origin, "source_kind": kind, "status": "proposed", "quote": quote},
    ])
    assert rec["blocked"] is False
    _assert_quoted_opening(zh, en, item_id, kind, "proposed", quote)
    _assert_conclusion_open(zh, en)


def test_quoted_written_source_without_status_does_not_invent_status(tmp_path):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "doc_no_status", "include": {"region": "west"},
         "origin": "guessed", "source_kind": "document", "quote": "from the note"},
    ])
    assert rec["blocked"] is False
    _assert_quoted_opening(zh, en, "doc_no_status", "document", None, "from the note")
    _assert_conclusion_open(zh, en)


def test_user_confirmed_proposed_with_quote_keeps_source_status_and_quote(tmp_path):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "uc_proposed_quote", "include": {"region": "west"},
         "origin": "guessed", "source_kind": "user_confirmed", "status": "proposed",
         "quote": "keep west"},
    ])
    assert rec["blocked"] is False
    _assert_quoted_opening(zh, en, "uc_proposed_quote", "user_confirmed", "proposed", "keep west")
    _assert_conclusion_open(zh, en)


def test_inferred_and_plain_guesses_stay_guess_openings(tmp_path):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "inferred_scope", "include": {"region": "west"},
         "origin": "guessed", "source_kind": "inferred", "status": "proposed", "quote": ""},
        {"item_type": "filter", "dimension": "channel", "values": "app",
         "origin": "guessed", "quote": ""},
        {"item_type": "filter", "dimension": "region", "values": "north",
         "origin": "unconfirmed", "quote": ""},
    ])
    assert rec["blocked"] is False
    assert ZH_GUESS in _line_with(zh, "inferred_scope")
    assert EN_GUESS in _line_with(en, "inferred_scope")
    assert ZH_GUESS in _line_with(zh, "channel=app")
    assert EN_GUESS in _line_with(en, "channel=app")
    assert ZH_GUESS in _line_with(zh, "region=north")
    assert EN_GUESS in _line_with(en, "region=north")
    _assert_conclusion_open(zh, en)


def test_confirmed_quote_keeps_confirmation_phrase(tmp_path):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "quoted_ok", "include": {"region": "west"},
         "origin": "confirmed_with_quote", "source_kind": "user", "status": "confirmed",
         "quote": "keep west"},
    ])
    assert rec["blocked"] is False
    line_zh, line_en = _line_with(zh, "quoted_ok"), _line_with(en, "quoted_ok")
    assert "你确认过，AI 记录：keep west" in line_zh
    assert "You confirmed this (recorded by AI): keep west" in line_en
    _assert_conclusion_open(zh, en)
