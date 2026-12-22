"""L5 follow-up: recommended knowledge kinds missing a quote or source keep the recorded label.

Neutral fictional orders only. Line-level checks: user_confirmed without a quote and
material without a source keep the recorded label and say what is missing.
Quoted confirmation, sourced material, and unknown labels keep their own wording.
The report still concludes when math checks pass.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import yaml

from aib.defaults import rules as default_rules
from aib.run import run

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
EN_MATERIAL_BARE = "Extracted from material/SQL"
ZH_RAW = "来源标签："
EN_RAW = "source label:"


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


def test_blank_quote_and_missing_material_ref_render_as_inferred_on_their_own_lines(tmp_path):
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
        _knowledge_row(id="k_mystery", content="mystery tag note", status="inferred",
                       source={"kind": "mystery_tag"}),
    ])
    rec = _run(root, tmp_path / "out")
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh, html_en = _read(tmp_path / "out", "zh", "html"), _read(tmp_path / "out", "en", "html")
    assert rec["blocked"] is False

    quoted_zh, quoted_en = _line_with(zh, "quoted confirmed note"), _line_with(en, "quoted confirmed note")
    assert ZH_CONFIRMED in quoted_zh and "keep west" in quoted_zh
    assert EN_CONFIRMED in quoted_en and "keep west" in quoted_en
    assert ZH_INFERRED not in quoted_zh
    assert EN_INFERRED not in quoted_en

    blank_zh, blank_en = _line_with(zh, "confirmed without quote"), _line_with(en, "confirmed without quote")
    assert "来源标签：user_confirmed，没有原话" in blank_zh
    assert "source label: user_confirmed, no quote" in blank_en
    assert "数据推断" not in blank_zh and "你确认过" not in blank_zh
    assert "Inferred from data" not in blank_en and "You confirmed" not in blank_en
    assert "来源标签：user_confirmed，没有原话" in _line_with(html_zh, "confirmed without quote")
    assert "source label: user_confirmed, no quote" in _line_with(html_en, "confirmed without quote")

    sourced_zh, sourced_en = _line_with(zh, "sourced material note"), _line_with(en, "sourced material note")
    assert ZH_MATERIAL in sourced_zh and "sql1" in sourced_zh
    assert EN_MATERIAL in sourced_en and "sql1" in sourced_en
    assert ZH_INFERRED not in sourced_zh
    assert EN_INFERRED not in sourced_en

    bare_zh, bare_en = _line_with(zh, "material without ref"), _line_with(en, "material without ref")
    assert "来源标签：material，没有出处" in bare_zh
    assert "source label: material, no source" in bare_en
    assert "数据推断" not in bare_zh and ZH_MATERIAL_BARE not in bare_zh
    assert "Inferred from data" not in bare_en and EN_MATERIAL_BARE not in bare_en
    assert "来源标签：material，没有出处" in _line_with(html_zh, "material without ref")
    assert "source label: material, no source" in _line_with(html_en, "material without ref")

    mystery_zh, mystery_en = _line_with(zh, "mystery tag note"), _line_with(en, "mystery tag note")
    assert f"{ZH_RAW}mystery_tag" in mystery_zh
    assert f"{EN_RAW} mystery_tag" in mystery_en
    assert ZH_INFERRED not in mystery_zh
    assert EN_INFERRED not in mystery_en
    _assert_conclusion_open(zh, en)


def test_incomplete_recommended_kinds_do_not_block_when_math_checks_pass(tmp_path):
    root = _write_ws(tmp_path / "ws")
    _write_knowledge(root, [
        _knowledge_row(id="k_blank", content="confirmed without quote", status="confirmed",
                       source={"kind": "user_confirmed", "quote": ""}),
        _knowledge_row(id="k_mat_empty", content="material without ref", status="inferred",
                       source={"kind": "material", "material": "", "where": ""}),
        _knowledge_row(id="k_mystery", content="mystery tag note", status="inferred",
                       source={"kind": "mystery_tag"}),
    ])
    rec = _run(root, tmp_path / "out")
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    assert rec["blocked"] is False
    blank_zh = _line_with(zh, "confirmed without quote")
    bare_zh = _line_with(zh, "material without ref")
    assert "来源标签：user_confirmed，没有原话" in blank_zh
    assert "数据推断" not in blank_zh and "你确认过" not in blank_zh
    assert "来源标签：material，没有出处" in bare_zh
    assert "数据推断" not in bare_zh
    assert f"{ZH_RAW}mystery_tag" in _line_with(zh, "mystery tag note")
    blank_en = _line_with(en, "confirmed without quote")
    bare_en = _line_with(en, "material without ref")
    assert "source label: user_confirmed, no quote" in blank_en
    assert "Inferred from data" not in blank_en and "You confirmed" not in blank_en
    assert "source label: material, no source" in bare_en
    assert "Inferred from data" not in bare_en
    assert f"{EN_RAW} mystery_tag" in _line_with(en, "mystery tag note")
    _assert_conclusion_open(zh, en)
