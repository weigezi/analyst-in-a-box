"""L5: opening-list origins are shown as written, not rewritten as guesses.

Neutral fictional orders only. The opening list keeps the origin the record
wrote. guessed and unconfirmed stay labelled as guesses. Understanding-record
bad lines are counted in the report without changing source labels.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import yaml

from aib.defaults import rules as default_rules
from aib.run import run, write_run_outputs
from aib.workspace import Workspace

TODAY = "2026-12-22"
CUR = ["2026-10-01", "2026-10-07"]
BASE = ["2026-09-01", "2026-09-07"]

ZH_CONFIRMED = "你确认过，AI 记录"
EN_CONFIRMED = "You confirmed this (recorded by AI)"
ZH_INFERRED = "数据推断（待确认）"
EN_INFERRED = "Inferred from data (unconfirmed)"
ZH_GUESS = "AI 猜的"
EN_GUESS = "AI guess"
ZH_RAW = "来源标签："
EN_RAW = "source label:"
ZH_MISSING = "来源未标注"
EN_MISSING = "Source not labelled"
ZH_NO_QUOTE = "没有原话"
EN_NO_QUOTE = "no quote"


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
    html_zh, html_en = _read(tmp_path / "out", "zh", "html"), _read(tmp_path / "out", "en", "html")
    return rec, zh, en, html_zh, html_en


def test_opening_user_confirmed_with_quote_uses_confirmation_phrase(tmp_path):
    rec, zh, en, html_zh, html_en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "quoted_user", "include": {"region": "west"},
         "origin": "user_confirmed", "quote": "keep west"},
        {"item_type": "filter", "dimension": "channel", "values": "app",
         "origin": "guessed", "quote": ""},
    ])
    assert rec["blocked"] is False
    quoted_zh, quoted_en = _line_with(zh, "quoted_user"), _line_with(en, "quoted_user")
    assert ZH_CONFIRMED in quoted_zh and "keep west" in quoted_zh
    assert EN_CONFIRMED in quoted_en and "keep west" in quoted_en
    assert ZH_GUESS not in quoted_zh
    assert EN_GUESS not in quoted_en
    assert ZH_CONFIRMED in _line_with(html_zh, "quoted_user") and "keep west" in _line_with(html_zh, "quoted_user")
    assert EN_CONFIRMED in _line_with(html_en, "quoted_user") and "keep west" in _line_with(html_en, "quoted_user")
    assert ZH_GUESS in _line_with(zh, "channel=app")
    assert EN_GUESS in _line_with(en, "channel=app")
    _assert_conclusion_open(zh, en)


def test_opening_user_confirmed_without_quote_keeps_recorded_label(tmp_path):
    rec, zh, en, html_zh, html_en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "blank_user", "include": {"region": "east"},
         "origin": "user_confirmed", "quote": ""},
        {"item_type": "filter", "dimension": "region", "values": "north",
         "origin": "unconfirmed", "quote": ""},
    ])
    assert rec["blocked"] is False
    blank_zh, blank_en = _line_with(zh, "blank_user"), _line_with(en, "blank_user")
    assert f"{ZH_RAW}user_confirmed，{ZH_NO_QUOTE}" in blank_zh
    assert f"{EN_RAW} user_confirmed, {EN_NO_QUOTE}" in blank_en
    assert ZH_GUESS not in blank_zh and "你确认过" not in blank_zh
    assert EN_GUESS not in blank_en and "You confirmed" not in blank_en
    assert f"{ZH_RAW}user_confirmed，{ZH_NO_QUOTE}" in _line_with(html_zh, "blank_user")
    assert f"{EN_RAW} user_confirmed, {EN_NO_QUOTE}" in _line_with(html_en, "blank_user")
    assert ZH_GUESS in _line_with(zh, "region=north")
    assert EN_GUESS in _line_with(en, "region=north")
    _assert_conclusion_open(zh, en)


def test_opening_material_data_inferred_and_unknown_origins_are_shown_as_written(tmp_path):
    rec, zh, en, html_zh, html_en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "mat_scope", "include": {"region": "west"},
         "origin": "material", "quote": ""},
        {"item_type": "scope", "id": "data_scope", "include": {"region": "east"},
         "origin": "data_inferred", "quote": ""},
        {"item_type": "filter", "dimension": "channel", "values": "app",
         "origin": "odd_origin", "quote": ""},
        {"item_type": "filter", "dimension": "region", "values": "south",
         "origin": "guessed", "quote": ""},
    ])
    assert rec["blocked"] is False

    mat_zh, mat_en = _line_with(zh, "mat_scope"), _line_with(en, "mat_scope")
    assert f"{ZH_RAW}material" in mat_zh
    assert f"{EN_RAW} material" in mat_en
    assert ZH_GUESS not in mat_zh
    assert EN_GUESS not in mat_en
    assert f"{ZH_RAW}material" in _line_with(html_zh, "mat_scope")
    assert f"{EN_RAW} material" in _line_with(html_en, "mat_scope")

    data_zh, data_en = _line_with(zh, "data_scope"), _line_with(en, "data_scope")
    assert f"{ZH_RAW}data_inferred" in data_zh
    assert f"{EN_RAW} data_inferred" in data_en
    assert ZH_GUESS not in data_zh and ZH_INFERRED not in data_zh
    assert EN_GUESS not in data_en and EN_INFERRED not in data_en
    assert f"{ZH_RAW}data_inferred" in _line_with(html_zh, "data_scope")
    assert f"{EN_RAW} data_inferred" in _line_with(html_en, "data_scope")

    odd_zh, odd_en = _line_with(zh, "channel=app"), _line_with(en, "channel=app")
    assert f"{ZH_RAW}odd_origin" in odd_zh
    assert f"{EN_RAW} odd_origin" in odd_en
    assert ZH_GUESS not in odd_zh
    assert EN_GUESS not in odd_en
    assert f"{ZH_RAW}odd_origin" in html_zh
    assert f"{EN_RAW} odd_origin" in html_en

    assert ZH_GUESS in _line_with(zh, "region=south")
    assert EN_GUESS in _line_with(en, "region=south")
    _assert_conclusion_open(zh, en)


def test_opening_missing_origin_is_unlabelled(tmp_path):
    rec, zh, en, html_zh, html_en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "no_origin", "include": {"region": "west"},
         "quote": ""},
        {"item_type": "scope", "id": "empty_origin", "include": {"region": "east"},
         "origin": "", "quote": ""},
        {"item_type": "filter", "dimension": "channel", "values": "app",
         "origin": "unconfirmed", "quote": ""},
    ])
    assert rec["blocked"] is False
    missing_zh, missing_en = _line_with(zh, "no_origin"), _line_with(en, "no_origin")
    assert ZH_MISSING in missing_zh
    assert EN_MISSING in missing_en
    assert ZH_GUESS not in missing_zh
    assert EN_GUESS not in missing_en
    empty_zh, empty_en = _line_with(zh, "empty_origin"), _line_with(en, "empty_origin")
    assert ZH_MISSING in empty_zh
    assert EN_MISSING in empty_en
    assert ZH_GUESS not in empty_zh
    assert EN_GUESS not in empty_en
    assert ZH_MISSING in _line_with(html_zh, "no_origin")
    assert EN_MISSING in _line_with(html_en, "no_origin")
    assert ZH_GUESS in _line_with(zh, "channel=app")
    assert EN_GUESS in _line_with(en, "channel=app")
    _assert_conclusion_open(zh, en)


def test_opening_blank_confirmed_with_quote_keeps_recorded_label(tmp_path):
    rec, zh, en, html_zh, html_en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "blank_scope", "include": {"region": "west"},
         "origin": "confirmed_with_quote", "quote": ""},
        {"item_type": "scope", "id": "quoted_scope", "include": {"region": "east"},
         "origin": "confirmed_with_quote", "quote": "keep east"},
        {"item_type": "filter", "dimension": "channel", "values": "app",
         "origin": "guessed", "quote": ""},
        {"item_type": "filter", "dimension": "region", "values": "north",
         "origin": "unconfirmed", "quote": ""},
    ])
    assert rec["blocked"] is False
    blank_zh, blank_en = _line_with(zh, "blank_scope"), _line_with(en, "blank_scope")
    assert f"{ZH_RAW}confirmed_with_quote，{ZH_NO_QUOTE}" in blank_zh
    assert f"{EN_RAW} confirmed_with_quote, {EN_NO_QUOTE}" in blank_en
    assert ZH_GUESS not in blank_zh and "你确认过" not in blank_zh
    quoted_zh, quoted_en = _line_with(zh, "quoted_scope"), _line_with(en, "quoted_scope")
    assert ZH_CONFIRMED in quoted_zh and "keep east" in quoted_zh
    assert EN_CONFIRMED in quoted_en and "keep east" in quoted_en
    assert ZH_GUESS in _line_with(zh, "channel=app")
    assert EN_GUESS in _line_with(en, "channel=app")
    assert ZH_GUESS in _line_with(zh, "region=north")
    assert EN_GUESS in _line_with(en, "region=north")
    assert f"{ZH_RAW}confirmed_with_quote，{ZH_NO_QUOTE}" in html_zh
    assert f"{EN_RAW} confirmed_with_quote, {EN_NO_QUOTE}" in html_en
    _assert_conclusion_open(zh, en)


def test_understanding_bad_lines_are_counted_in_the_report(tmp_path):
    root = _write_ws(tmp_path / "ws")
    (root / "understanding.jsonl").write_text(
        json.dumps({
            "id": "u_ok", "content": "kept understanding note", "status": "inferred",
            "basis": {"type": "data"}, "quote": "", "applies_to": "orders.amount",
            "recorded": TODAY,
        }, ensure_ascii=False) + "\n"
        + '{"id": "cut off"\n'
        + "not json at all\n"
        + "[]\n"
        + "123\n"
        + "null\n"
        + '"str"\n',
        encoding="utf-8",
    )
    rec = _run(root, tmp_path / "out")
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh, html_en = _read(tmp_path / "out", "zh", "html"), _read(tmp_path / "out", "en", "html")
    assert rec["blocked"] is False
    kept_zh, kept_en = _line_with(zh, "kept understanding note"), _line_with(en, "kept understanding note")
    assert ZH_INFERRED in kept_zh
    assert EN_INFERRED in kept_en
    assert "理解记录有 6 条坏记录已跳过" in zh
    assert "理解记录有 6 条坏记录已跳过" in html_zh
    assert "6 unreadable understanding records skipped" in en
    assert "6 unreadable understanding records skipped" in html_en
    assert "知识档案有 6 条坏记录已跳过" not in zh
    assert "knowledge-archive" not in en
    _assert_conclusion_open(zh, en)
