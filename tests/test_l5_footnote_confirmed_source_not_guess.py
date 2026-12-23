"""L5: a written source kind is not a guess just because origin is guessed.

Neutral fictional orders only. Confirmed user and user_confirmed sources with
no quote keep the checked footnote. A guessed or unconfirmed item with no
separately written source kind still uses the looked-at footnote. Unknown and
missing origins keep the checked footnote.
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

ZH_CHECKED_EVENT = "没有核对任何外部事件（活动、节假日、调价）和这次变化的关系。"
EN_CHECKED_EVENT = "checked"
ZH_LOOKED = "看过"
EN_LOOKED = "looked at"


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


def _write_model_scope(root: Path, sid: str, body: dict) -> None:
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model.setdefault("scopes", {})[sid] = body
    _dump(root / "model.yaml", model)


def _run(root: Path, out: Path, **extra) -> dict:
    cfg = {"metric": "amount", "current": list(CUR), "base": list(BASE), "dimensions": ["region"]}
    cfg.update(extra)
    return run(root, cfg, out_dir=out)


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


def _assert_checked_footnote(zh: str, en: str) -> None:
    fn_zh, fn_en = _footnote(zh, "zh"), _footnote(en, "en")
    assert ZH_CHECKED_EVENT in fn_zh
    assert "核对" in fn_zh
    assert ZH_LOOKED not in fn_zh
    assert EN_CHECKED_EVENT in fn_en.lower()
    assert EN_LOOKED not in fn_en.lower()


def _render_sources(tmp_path, sources: list[dict]):
    root = _write_ws(tmp_path / "ws")
    rec = _run(root, tmp_path / "out")
    rec["sources_used"] = sources
    write_run_outputs(Workspace(root), rec, tmp_path / "out")
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    return rec, zh, en


def test_user_confirmed_without_quote_keeps_checked_footnote(tmp_path):
    root = _write_ws(tmp_path / "ws")
    _write_model_scope(root, "no_quote", {
        "include": {"region": "west"}, "exclude": {},
        "source": {"kind": "user", "date": TODAY},
        "status": "confirmed",
    })
    rec = _run(root, tmp_path / "out", scope="no_quote", dimensions=["channel"])
    item = next(x for x in rec["sources_used"] if x.get("id") == "no_quote")
    assert item.get("origin") == "guessed"
    assert item.get("source_kind") == "user"
    assert item.get("status") == "confirmed"
    assert not str(item.get("quote") or "").strip()
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    _assert_checked_footnote(zh, en)
    _assert_conclusion_open(zh, en)


def test_user_confirmed_kind_without_quote_keeps_checked_footnote(tmp_path):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "blank_user_confirmed", "include": {"region": "east"},
         "origin": "guessed", "source_kind": "user_confirmed", "status": "confirmed", "quote": ""},
    ])
    assert rec["blocked"] is False
    _assert_checked_footnote(zh, en)
    _assert_conclusion_open(zh, en)


def test_true_guessed_item_without_source_kind_still_uses_looked_footnote(tmp_path):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "filter", "dimension": "channel", "values": "app",
         "origin": "guessed", "quote": ""},
    ])
    assert rec["blocked"] is False
    fn_zh, fn_en = _footnote(zh, "zh"), _footnote(en, "en")
    assert ZH_LOOKED in fn_zh
    assert EN_LOOKED in fn_en.lower()
    _assert_conclusion_open(zh, en)


def test_unknown_origin_keeps_checked_footnote(tmp_path):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "mystery_scope", "include": {"region": "west"},
         "origin": "mystery_origin", "quote": ""},
    ])
    assert rec["blocked"] is False
    _assert_checked_footnote(zh, en)
    _assert_conclusion_open(zh, en)


def test_missing_origin_keeps_checked_footnote(tmp_path):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "no_origin", "include": {"region": "west"},
         "quote": ""},
    ])
    assert rec["blocked"] is False
    _assert_checked_footnote(zh, en)
    _assert_conclusion_open(zh, en)
