"""L5 follow-up: knowledge source labels are presented, not reclassified by the report script.

Neutral fictional orders only. Unknown or missing labels stay as recorded. Historical
workspace labels keep their original wording. The report still concludes unless a real
math or definition check failed.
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
ZH_MATERIAL = "材料/SQL 提取（出处："
EN_MATERIAL = "Extracted from material/SQL (source:"
ZH_RAW = "来源标签："
EN_RAW = "source label:"
ZH_MISSING = "来源未标注"
EN_MISSING = "Source not labelled"
ZH_HIST_USER = "用户原话"
EN_HIST_USER = "user's words"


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


def _assert_conclusion_open(zh: str, en: str) -> None:
    assert "## 结论" in zh
    assert "## Conclusion" in en
    assert "交付前自检没通过" not in zh
    assert "不下结论" not in zh
    assert "Pre-delivery checks failed" not in en
    assert "Not a finding yet" not in en


def test_unknown_and_missing_source_labels_are_shown_as_recorded(tmp_path):
    root = _write_ws(tmp_path / "ws")
    (root / "materials.json").write_text(json.dumps([
        {"id": "sql1", "path": "extract.sql", "received": TODAY},
    ]), encoding="utf-8")
    (root / "extract.sql").write_text("select 1;\n", encoding="utf-8")
    _write_knowledge(root, [
        _knowledge_row(id="k_user", content="enum confirmed note", status="confirmed",
                       source={"kind": "user_confirmed", "quote": "keep west"}),
        _knowledge_row(id="k_mat", content="enum material note", status="inferred",
                       source={"kind": "material", "material": "sql1", "where": "extract.sql:1"}),
        _knowledge_row(id="k_data", content="enum inferred note", status="inferred",
                       source={"kind": "data_inferred", "probe": "probe/xxx.txt"}),
        _knowledge_row(id="k_hist", content="historical user note", status="confirmed",
                       source={"kind": "user", "quote": "legacy keep west"}),
        _knowledge_row(id="k_mystery", content="mystery tag note", status="inferred",
                       source={"kind": "mystery_tag"}),
        _knowledge_row(id="k_sys", content="system record note", status="inferred",
                       source={"kind": "system_record"}),
        _knowledge_row(id="k_formula", content="formula tag note", status="inferred",
                       source={"kind": "formula"}),
        _knowledge_row(id="k_gk", content="general knowledge note", status="inferred",
                       source={"kind": "general_knowledge"}),
        _knowledge_row(id="k_missing", content="missing kind note", status="inferred",
                       source={"quote": "no kind field"}),
    ])
    rec = _run(root, tmp_path / "out")
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh, html_en = _read(tmp_path / "out", "zh", "html"), _read(tmp_path / "out", "en", "html")
    assert rec["blocked"] is False
    assert ZH_CONFIRMED in _line_with(zh, "enum confirmed note")
    assert EN_CONFIRMED in _line_with(en, "enum confirmed note")
    assert ZH_MATERIAL in _line_with(zh, "enum material note")
    assert EN_MATERIAL in _line_with(en, "enum material note")
    assert ZH_INFERRED in _line_with(zh, "enum inferred note")
    assert EN_INFERRED in _line_with(en, "enum inferred note")
    hist_zh, hist_en = _line_with(zh, "historical user note"), _line_with(en, "historical user note")
    assert ZH_HIST_USER in hist_zh and "legacy keep west" in hist_zh
    assert EN_HIST_USER in hist_en and "legacy keep west" in hist_en
    assert ZH_CONFIRMED not in hist_zh
    for content, raw in (
        ("mystery tag note", "mystery_tag"),
        ("system record note", "system_record"),
        ("formula tag note", "formula"),
        ("general knowledge note", "general_knowledge"),
    ):
        line_zh, line_en = _line_with(zh, content), _line_with(en, content)
        assert f"{ZH_RAW}{raw}" in line_zh
        assert f"{EN_RAW} {raw}" in line_en
        assert ZH_INFERRED not in line_zh
        assert EN_INFERRED not in line_en
        assert f"{ZH_RAW}{raw}" in html_zh
        assert f"{EN_RAW} {raw}" in html_en
    miss_zh, miss_en = _line_with(zh, "missing kind note"), _line_with(en, "missing kind note")
    assert ZH_MISSING in miss_zh and ZH_INFERRED not in miss_zh
    assert EN_MISSING in miss_en and EN_INFERRED not in miss_en
    assert ZH_RAW not in en and EN_RAW not in zh
    assert ZH_MISSING not in en and EN_MISSING not in zh
    _assert_conclusion_open(zh, en)


def test_unknown_source_label_does_not_block_when_math_checks_pass(tmp_path):
    root = _write_ws(tmp_path / "ws")
    _write_knowledge(root, [
        _knowledge_row(id="k_mystery", content="mystery tag note", status="inferred",
                       source={"kind": "mystery_tag"}),
    ])
    rec = _run(root, tmp_path / "out")
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    assert rec["blocked"] is False
    assert f"{ZH_RAW}mystery_tag" in zh
    assert f"{EN_RAW} mystery_tag" in en
    _assert_conclusion_open(zh, en)


def test_math_self_check_failure_still_blocks_despite_unknown_label(tmp_path):
    root = _write_ws(tmp_path / "ws")
    _write_knowledge(root, [
        _knowledge_row(id="k_mystery", content="mystery tag note", status="inferred",
                       source={"kind": "mystery_tag"}),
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
