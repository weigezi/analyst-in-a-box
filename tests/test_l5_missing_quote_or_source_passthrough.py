"""L5: missing quote or source is shown as the recorded label, not rewritten.

Neutral fictional orders only. Confirmed rows without a quote and material rows
without a reference keep the label the record wrote, and say the quote or source
is missing. They are not rewritten as inferred, confirmed, or guessed.
"""

from __future__ import annotations

import json
import re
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
ZH_MATERIAL = "材料/SQL 提取（出处："
EN_MATERIAL = "Extracted from material/SQL (source:"
ZH_MATERIAL_BARE = "材料/SQL 提取"
ZH_GUESS = "AI 猜的"
EN_GUESS = "AI guess"
ZH_RAW = "来源标签："
EN_RAW = "source label:"
ZH_MISSING = "来源未标注"
EN_MISSING = "Source not labelled"
ZH_NO_QUOTE = "没有原话"
EN_NO_QUOTE = "no quote"
ZH_NO_SOURCE = "没有出处"
EN_NO_SOURCE = "no source"
ZH_LOOKED = "看过"
ZH_CHECKED = "核对过"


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


def _knowledge_row(**extra) -> dict:
    row = {
        "id": extra.pop("id"),
        "topic": extra.pop("topic", "slice"),
        "about": extra.pop("about", "orders"),
        "content": extra.pop("content"),
        "source": extra.pop("source"),
        "evidence": extra.pop("evidence", ""),
        "status": extra.pop("status", "confirmed"),
        "supersedes": extra.pop("supersedes", None),
        "recorded": extra.pop("recorded", TODAY),
    }
    row.update(extra)
    return row


def _write_knowledge(root: Path, rows: list[dict]) -> None:
    path = root / "knowledge"
    path.mkdir(parents=True, exist_ok=True)
    (path / "records.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )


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


def _prepare_footnote(rec: dict) -> None:
    rec["outside_network"] = {"status": "ok", "columns": [{"dimension": "channel"}], "top": [], "skipped": []}
    rec["network_coverage"] = rec.get("network_coverage") or {
        "family_order": [], "family_order_source": "default",
        "in_network_dimensions": [], "drilled": [], "in_network_share": None,
    }


def test_knowledge_missing_quote_or_source_keeps_recorded_label(tmp_path):
    root = _write_ws(tmp_path / "ws")
    (root / "materials.json").write_text(json.dumps([
        {"id": "sql1", "path": "extract.sql", "received": TODAY},
    ]), encoding="utf-8")
    (root / "extract.sql").write_text("select 1;\n", encoding="utf-8")
    _write_knowledge(root, [
        _knowledge_row(id="k_user", content="quoted confirmed note", status="confirmed",
                       source={"kind": "user_confirmed", "quote": "keep west"}),
        _knowledge_row(id="k_blank", content="confirmed without quote", status="confirmed",
                       source={"kind": "user_confirmed", "quote": ""}),
        _knowledge_row(id="k_mat", content="sourced material note", status="inferred",
                       source={"kind": "material", "material": "sql1", "where": "extract.sql:1"}),
        _knowledge_row(id="k_mat_empty", content="material without ref", status="inferred",
                       source={"kind": "material", "material": "", "where": ""}),
        _knowledge_row(id="k_data", content="enum inferred note", status="inferred",
                       source={"kind": "data_inferred", "probe": "probe/xxx.txt"}),
        _knowledge_row(id="k_mystery", content="mystery tag note", status="inferred",
                       source={"kind": "mystery_tag"}),
        _knowledge_row(id="k_missing", content="missing kind note", status="inferred",
                       source={"quote": "no kind field"}),
    ])
    rec = _run(root, tmp_path / "out")
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh, html_en = _read(tmp_path / "out", "zh", "html"), _read(tmp_path / "out", "en", "html")
    assert rec["blocked"] is False

    quoted_zh, quoted_en = _line_with(zh, "quoted confirmed note"), _line_with(en, "quoted confirmed note")
    assert ZH_CONFIRMED in quoted_zh and "keep west" in quoted_zh
    assert EN_CONFIRMED in quoted_en and "keep west" in quoted_en

    blank_zh, blank_en = _line_with(zh, "confirmed without quote"), _line_with(en, "confirmed without quote")
    assert f"{ZH_RAW}user_confirmed，{ZH_NO_QUOTE}" in blank_zh
    assert f"{EN_RAW} user_confirmed, {EN_NO_QUOTE}" in blank_en
    assert ZH_INFERRED not in blank_zh and "你确认过" not in blank_zh
    assert EN_INFERRED not in blank_en and "You confirmed" not in blank_en
    assert f"{ZH_RAW}user_confirmed，{ZH_NO_QUOTE}" in _line_with(html_zh, "confirmed without quote")
    assert f"{EN_RAW} user_confirmed, {EN_NO_QUOTE}" in _line_with(html_en, "confirmed without quote")

    sourced_zh, sourced_en = _line_with(zh, "sourced material note"), _line_with(en, "sourced material note")
    assert ZH_MATERIAL in sourced_zh and "sql1" in sourced_zh
    assert EN_MATERIAL in sourced_en and "sql1" in sourced_en

    bare_zh, bare_en = _line_with(zh, "material without ref"), _line_with(en, "material without ref")
    assert f"{ZH_RAW}material，{ZH_NO_SOURCE}" in bare_zh
    assert f"{EN_RAW} material, {EN_NO_SOURCE}" in bare_en
    assert ZH_INFERRED not in bare_zh and ZH_MATERIAL_BARE not in bare_zh
    assert EN_INFERRED not in bare_en
    assert f"{ZH_RAW}material，{ZH_NO_SOURCE}" in _line_with(html_zh, "material without ref")
    assert f"{EN_RAW} material, {EN_NO_SOURCE}" in _line_with(html_en, "material without ref")

    assert ZH_INFERRED in _line_with(zh, "enum inferred note")
    assert EN_INFERRED in _line_with(en, "enum inferred note")
    assert f"{ZH_RAW}mystery_tag" in _line_with(zh, "mystery tag note")
    assert f"{EN_RAW} mystery_tag" in _line_with(en, "mystery tag note")
    assert ZH_MISSING in _line_with(zh, "missing kind note")
    assert EN_MISSING in _line_with(en, "missing kind note")
    _assert_conclusion_open(zh, en)


def test_understanding_missing_quote_or_source_keeps_recorded_label(tmp_path):
    root = _write_ws(tmp_path / "ws")
    (root / "materials.json").write_text(json.dumps([
        {"id": "m1", "path": "notes.txt", "received": TODAY},
    ]), encoding="utf-8")
    (root / "notes.txt").write_text("west is the slice\n", encoding="utf-8")
    (root / "probe").mkdir()
    (root / "probe" / "amount.txt").write_text("sum\n", encoding="utf-8")
    rows = [
        {"id": "u1", "content": "west confirmed slice", "status": "user_confirmed",
         "basis": {"type": "material", "material": "m1"}, "quote": "west is the slice",
         "applies_to": "orders.region", "recorded": TODAY},
        {"id": "u2", "content": "blank quote stays unconfirmed", "status": "user_confirmed",
         "basis": {"type": "data"}, "quote": "  ",
         "applies_to": "orders.region", "recorded": TODAY},
        {"id": "u3", "content": "from the notes file", "status": "inferred",
         "basis": {"type": "material", "material": "m1", "where": "notes.txt:1"},
         "quote": "", "applies_to": "orders.region", "recorded": TODAY},
        {"id": "u4", "content": "material missing ref", "status": "inferred",
         "basis": {"type": "material"}, "quote": "",
         "applies_to": "orders.region", "recorded": TODAY},
        {"id": "u5", "content": "only from amounts", "status": "inferred",
         "basis": {"type": "data", "recalc": "probe/amount.txt"}, "quote": "",
         "applies_to": "orders.amount", "recorded": TODAY},
    ]
    (root / "understanding.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    rec = _run(root, tmp_path / "out")
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh, html_en = _read(tmp_path / "out", "zh", "html"), _read(tmp_path / "out", "en", "html")
    assert rec["blocked"] is False

    quoted_zh, quoted_en = _line_with(zh, "west confirmed slice"), _line_with(en, "west confirmed slice")
    assert ZH_CONFIRMED in quoted_zh and "west is the slice" in quoted_zh
    assert EN_CONFIRMED in quoted_en and "west is the slice" in quoted_en

    blank_zh, blank_en = _line_with(zh, "blank quote stays unconfirmed"), _line_with(en, "blank quote stays unconfirmed")
    assert f"{ZH_RAW}user_confirmed，{ZH_NO_QUOTE}" in blank_zh
    assert f"{EN_RAW} user_confirmed, {EN_NO_QUOTE}" in blank_en
    assert ZH_INFERRED not in blank_zh and "你确认过" not in blank_zh
    assert EN_INFERRED not in blank_en and "You confirmed" not in blank_en
    assert f"{ZH_RAW}user_confirmed，{ZH_NO_QUOTE}" in _line_with(html_zh, "blank quote stays unconfirmed")

    sourced_zh, sourced_en = _line_with(zh, "from the notes file"), _line_with(en, "from the notes file")
    assert ZH_MATERIAL in sourced_zh and "m1" in sourced_zh
    assert EN_MATERIAL in sourced_en and "m1" in sourced_en

    bare_zh, bare_en = _line_with(zh, "material missing ref"), _line_with(en, "material missing ref")
    assert f"{ZH_RAW}material，{ZH_NO_SOURCE}" in bare_zh
    assert f"{EN_RAW} material, {EN_NO_SOURCE}" in bare_en
    assert "inferred" not in bare_zh.lower()
    assert "inferred" not in bare_en.lower()
    assert ZH_INFERRED not in bare_zh
    assert EN_INFERRED not in bare_en
    assert f"{ZH_RAW}material，{ZH_NO_SOURCE}" in _line_with(html_zh, "material missing ref")
    assert f"{EN_RAW} material, {EN_NO_SOURCE}" in _line_with(html_en, "material missing ref")

    assert ZH_INFERRED in _line_with(zh, "only from amounts")
    assert EN_INFERRED in _line_with(en, "only from amounts")
    _assert_conclusion_open(zh, en)


def test_opening_confirmed_with_quote_missing_quote_is_not_guessed(tmp_path):
    root = _write_ws(tmp_path / "ws")
    rec = _run(root, tmp_path / "out")
    rec["sources_used"] = [
        {"item_type": "scope", "id": "quoted_scope", "include": {"region": "west"},
         "origin": "confirmed_with_quote", "quote": "keep west"},
        {"item_type": "scope", "id": "blank_scope", "include": {"region": "east"},
         "origin": "confirmed_with_quote", "quote": ""},
        {"item_type": "filter", "dimension": "channel", "values": "app",
         "origin": "guessed", "quote": ""},
        {"item_type": "filter", "dimension": "region", "values": "north",
         "origin": "unconfirmed", "quote": ""},
        {"item_type": "filter", "dimension": "region", "values": "south",
         "origin": "question_stated", "quote": ""},
    ]
    write_run_outputs(Workspace(root), rec, tmp_path / "out")
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh, html_en = _read(tmp_path / "out", "zh", "html"), _read(tmp_path / "out", "en", "html")
    assert rec["blocked"] is False

    quoted_zh, quoted_en = _line_with(zh, "quoted_scope"), _line_with(en, "quoted_scope")
    assert ZH_CONFIRMED in quoted_zh and "keep west" in quoted_zh
    assert EN_CONFIRMED in quoted_en and "keep west" in quoted_en

    blank_zh, blank_en = _line_with(zh, "blank_scope"), _line_with(en, "blank_scope")
    assert f"{ZH_RAW}confirmed_with_quote，{ZH_NO_QUOTE}" in blank_zh
    assert f"{EN_RAW} confirmed_with_quote, {EN_NO_QUOTE}" in blank_en
    assert ZH_GUESS not in blank_zh and "你确认过" not in blank_zh
    assert EN_GUESS not in blank_en and "You confirmed" not in blank_en
    assert f"{ZH_RAW}confirmed_with_quote，{ZH_NO_QUOTE}" in html_zh
    assert f"{EN_RAW} confirmed_with_quote, {EN_NO_QUOTE}" in html_en

    assert ZH_GUESS in _line_with(zh, "channel=app")
    assert EN_GUESS in _line_with(en, "channel=app")
    assert ZH_GUESS in _line_with(zh, "region=north")
    assert EN_GUESS in _line_with(en, "region=north")
    _assert_conclusion_open(zh, en)


def test_missing_quote_alone_does_not_soften_footnote(tmp_path):
    root = _write_ws(tmp_path / "ws")
    rec = _run(root, tmp_path / "out")
    rec["sources_used"] = [
        {"item_type": "scope", "id": "blank_scope", "include": {"region": "west"},
         "origin": "confirmed_with_quote", "quote": ""},
        {"item_type": "filter", "dimension": "region", "values": "west",
         "origin": "question_stated", "quote": ""},
    ]
    _prepare_footnote(rec)
    write_run_outputs(Workspace(root), rec, tmp_path / "out")
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    fn_zh, fn_en = _footnote(zh, "zh"), _footnote(en, "en")
    assert ZH_CHECKED in fn_zh
    assert "checked" in fn_en.lower()
    assert ZH_LOOKED not in fn_zh
    assert "looked at" not in fn_en.lower()
    _assert_conclusion_open(zh, en)


def test_true_guessed_item_still_softens_footnote(tmp_path):
    root = _write_ws(tmp_path / "ws")
    rec = _run(root, tmp_path / "out")
    rec["sources_used"] = [
        {"item_type": "filter", "dimension": "channel", "values": "app",
         "origin": "guessed", "quote": ""},
    ]
    _prepare_footnote(rec)
    write_run_outputs(Workspace(root), rec, tmp_path / "out")
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    fn_zh, fn_en = _footnote(zh, "zh"), _footnote(en, "en")
    assert ZH_LOOKED in fn_zh
    assert "looked at" in fn_en.lower()
    assert "核对" not in fn_zh
    _assert_conclusion_open(zh, en)


def test_missing_quote_or_source_does_not_block_when_math_checks_pass(tmp_path):
    root = _write_ws(tmp_path / "ws")
    _write_knowledge(root, [
        _knowledge_row(id="k_blank", content="confirmed without quote", status="confirmed",
                       source={"kind": "user_confirmed", "quote": ""}),
        _knowledge_row(id="k_mat_empty", content="material without ref", status="inferred",
                       source={"kind": "material", "material": "", "where": ""}),
    ])
    rec = _run(root, tmp_path / "out")
    rec["sources_used"] = list(rec.get("sources_used") or []) + [{
        "item_type": "scope", "id": "blank_scope", "include": {"region": "west"},
        "origin": "confirmed_with_quote", "quote": "",
    }]
    write_run_outputs(Workspace(root), rec, tmp_path / "out")
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    assert rec["blocked"] is False
    assert f"{ZH_RAW}user_confirmed，{ZH_NO_QUOTE}" in _line_with(zh, "confirmed without quote")
    assert f"{ZH_RAW}material，{ZH_NO_SOURCE}" in _line_with(zh, "material without ref")
    assert f"{ZH_RAW}confirmed_with_quote，{ZH_NO_QUOTE}" in _line_with(zh, "blank_scope")
    _assert_conclusion_open(zh, en)


def test_math_self_check_failure_still_blocks_despite_missing_quote(tmp_path):
    root = _write_ws(tmp_path / "ws")
    _write_knowledge(root, [
        _knowledge_row(id="k_blank", content="confirmed without quote", status="confirmed",
                       source={"kind": "user_confirmed", "quote": ""}),
    ])
    rec = _run(root, tmp_path / "out")
    rec["blocked"] = True
    for check in rec.get("checks") or []:
        if check.get("check") == "segments_add_up_to_total":
            check["pass"] = False
            check["tier"] = "wrong"
            check["detail"] = "groups do not add up to the total"
    write_run_outputs(Workspace(root), rec, tmp_path / "out")
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh = _read(tmp_path / "out", "zh", "html")
    assert "交付前自检没通过" in zh and "不下结论" in zh
    assert "交付前自检没通过" in html_zh
    assert "Pre-delivery checks failed" in en
    assert "Not a finding yet" in en
