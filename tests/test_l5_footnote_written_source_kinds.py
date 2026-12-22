"""L5: a written source kind other than inferred is not a footnote guess.

Neutral fictional orders only. document, data, system_record, general_knowledge,
demo_setting, formula, default, and user plus proposed keep the checked footnote.
inferred, and guessed with no separately written source kind, still use looked at.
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

ZH_CHECKED_EVENT = "没有核对任何外部事件（活动、节假日、调价）和这次变化的关系。"
EN_CHECKED_EVENT = "checked"
ZH_LOOKED = "看过"
EN_LOOKED = "looked at"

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


def _assert_checked_footnote(zh: str, en: str) -> None:
    fn_zh, fn_en = _footnote(zh, "zh"), _footnote(en, "en")
    assert ZH_CHECKED_EVENT in fn_zh
    assert "核对" in fn_zh
    assert ZH_LOOKED not in fn_zh
    assert EN_CHECKED_EVENT in fn_en.lower()
    assert EN_LOOKED not in fn_en.lower()


@pytest.mark.parametrize("kind", WRITTEN_KINDS)
def test_written_source_kind_keeps_checked_footnote(tmp_path, kind):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": f"{kind}_scope", "include": {"region": "west"},
         "origin": "guessed", "source_kind": kind, "status": "proposed", "quote": ""},
    ])
    assert rec["blocked"] is False
    _assert_checked_footnote(zh, en)
    _assert_conclusion_open(zh, en)


def test_user_proposed_keeps_checked_footnote(tmp_path):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "user_proposed", "include": {"region": "west"},
         "origin": "guessed", "source_kind": "user", "status": "proposed", "quote": ""},
    ])
    assert rec["blocked"] is False
    _assert_checked_footnote(zh, en)
    _assert_conclusion_open(zh, en)


def test_inferred_source_kind_still_uses_looked_footnote(tmp_path):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "inferred_scope", "include": {"region": "west"},
         "origin": "guessed", "source_kind": "inferred", "status": "proposed", "quote": ""},
    ])
    assert rec["blocked"] is False
    fn_zh, fn_en = _footnote(zh, "zh"), _footnote(en, "en")
    assert ZH_LOOKED in fn_zh
    assert EN_LOOKED in fn_en.lower()
    _assert_conclusion_open(zh, en)


def test_guessed_without_source_kind_still_uses_looked_footnote(tmp_path):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "filter", "dimension": "channel", "values": "app",
         "origin": "guessed", "quote": ""},
    ])
    assert rec["blocked"] is False
    fn_zh, fn_en = _footnote(zh, "zh"), _footnote(en, "en")
    assert ZH_LOOKED in fn_zh
    assert EN_LOOKED in fn_en.lower()
    _assert_conclusion_open(zh, en)
