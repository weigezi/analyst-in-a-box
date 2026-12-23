"""L5: confirmed sources without a quote keep the written source and status.

Neutral fictional orders only. A guessed origin does not rewrite a confirmed
user source that has no quote. data_checked with a data basis keeps the written
status. Guessed and unconfirmed origins without a written source kind stay guesses.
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
ZH_GUESS = "AI 猜的"
EN_GUESS = "AI guess"
ZH_RAW = "来源标签："
EN_RAW = "source label:"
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


def test_engine_user_source_confirmed_without_quote_keeps_source_and_status(tmp_path):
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
    html_zh, html_en = _read(tmp_path / "out", "zh", "html"), _read(tmp_path / "out", "en", "html")
    line_zh, line_en = _line_with(zh, "no_quote"), _line_with(en, "no_quote")
    assert "来源标签：user，状态：confirmed，没有原话" in line_zh
    assert "source label: user, status: confirmed, no quote" in line_en
    assert ZH_GUESS not in line_zh and "你确认过" not in line_zh
    assert EN_GUESS not in line_en and "You confirmed" not in line_en
    assert "来源标签：user，状态：confirmed，没有原话" in _line_with(html_zh, "no_quote")
    assert "source label: user, status: confirmed, no quote" in _line_with(html_en, "no_quote")
    _assert_conclusion_open(zh, en)


def test_user_confirmed_status_confirmed_without_quote_shows_status(tmp_path):
    rec, zh, en, html_zh, html_en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "blank_user_confirmed", "include": {"region": "east"},
         "origin": "guessed", "source_kind": "user_confirmed", "status": "confirmed", "quote": ""},
        {"item_type": "scope", "id": "blank_user_no_status", "include": {"region": "west"},
         "origin": "user_confirmed", "quote": ""},
        {"item_type": "filter", "dimension": "channel", "values": "app",
         "origin": "guessed", "quote": ""},
    ])
    assert rec["blocked"] is False
    status_zh, status_en = _line_with(zh, "blank_user_confirmed"), _line_with(en, "blank_user_confirmed")
    assert "来源标签：user_confirmed，状态：confirmed，没有原话" in status_zh
    assert "source label: user_confirmed, status: confirmed, no quote" in status_en
    assert ZH_GUESS not in status_zh and "你确认过" not in status_zh
    assert EN_GUESS not in status_en and "You confirmed" not in status_en
    assert "状态：confirmed" in status_zh
    bare_zh, bare_en = _line_with(zh, "blank_user_no_status"), _line_with(en, "blank_user_no_status")
    assert f"{ZH_RAW}user_confirmed，{ZH_NO_QUOTE}" in bare_zh
    assert f"{EN_RAW} user_confirmed, {EN_NO_QUOTE}" in bare_en
    assert "状态：" not in bare_zh
    assert "status:" not in bare_en
    assert ZH_GUESS not in bare_zh and "你确认过" not in bare_zh
    assert "来源标签：user_confirmed，状态：confirmed，没有原话" in _line_with(html_zh, "blank_user_confirmed")
    assert "source label: user_confirmed, status: confirmed, no quote" in _line_with(html_en, "blank_user_confirmed")
    assert ZH_GUESS in _line_with(zh, "channel=app")
    assert EN_GUESS in _line_with(en, "channel=app")
    _assert_conclusion_open(zh, en)


def test_quoted_user_source_and_plain_guesses_keep_current_wording(tmp_path):
    rec, zh, en, html_zh, html_en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "quoted_user_kind", "include": {"region": "west"},
         "origin": "confirmed_with_quote", "source_kind": "user", "status": "confirmed",
         "quote": "keep west"},
        {"item_type": "scope", "id": "quoted_user_confirmed", "include": {"region": "east"},
         "origin": "user_confirmed", "source_kind": "user_confirmed", "status": "confirmed",
         "quote": "keep east"},
        {"item_type": "filter", "dimension": "channel", "values": "app",
         "origin": "guessed", "quote": ""},
        {"item_type": "filter", "dimension": "region", "values": "north",
         "origin": "unconfirmed", "quote": ""},
    ])
    assert rec["blocked"] is False
    quoted_zh, quoted_en = _line_with(zh, "quoted_user_kind"), _line_with(en, "quoted_user_kind")
    assert f"{ZH_CONFIRMED}：keep west" in quoted_zh or f"{ZH_CONFIRMED}: keep west" in quoted_zh
    assert EN_CONFIRMED in quoted_en and "keep west" in quoted_en
    confirmed_zh, confirmed_en = _line_with(zh, "quoted_user_confirmed"), _line_with(en, "quoted_user_confirmed")
    assert ZH_CONFIRMED in confirmed_zh and "keep east" in confirmed_zh
    assert EN_CONFIRMED in confirmed_en and "keep east" in confirmed_en
    assert ZH_GUESS in _line_with(zh, "channel=app")
    assert EN_GUESS in _line_with(en, "channel=app")
    assert ZH_GUESS in _line_with(zh, "region=north")
    assert EN_GUESS in _line_with(en, "region=north")
    assert ZH_CONFIRMED in html_zh and "keep west" in html_zh
    _assert_conclusion_open(zh, en)


def test_data_checked_with_data_basis_shows_written_status(tmp_path):
    root = _write_ws(tmp_path / "ws")
    (root / "understanding.jsonl").write_text(
        json.dumps({
            "id": "u_checked", "content": "checked from amounts", "status": "data_checked",
            "basis": {"type": "data"}, "quote": "", "applies_to": "orders.amount",
            "recorded": TODAY,
        }, ensure_ascii=False) + "\n"
        + json.dumps({
            "id": "u_material", "content": "material missing ref", "status": "data_checked",
            "basis": {"type": "material"}, "quote": "", "applies_to": "orders.region",
            "recorded": TODAY,
        }, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    rec = _run(root, tmp_path / "out")
    zh, en = _read(tmp_path / "out", "zh", "md"), _read(tmp_path / "out", "en", "md")
    html_zh, html_en = _read(tmp_path / "out", "zh", "html"), _read(tmp_path / "out", "en", "html")
    assert rec["blocked"] is False
    checked_zh, checked_en = _line_with(zh, "checked from amounts"), _line_with(en, "checked from amounts")
    assert f"{ZH_RAW}data_checked" in checked_zh
    assert f"{EN_RAW} data_checked" in checked_en
    assert f"{ZH_RAW}data" not in checked_zh.replace(f"{ZH_RAW}data_checked", "")
    assert "来源标签：data，" not in checked_zh
    assert "source label: data," not in checked_en
    assert "source label: data " not in checked_en
    material_zh, material_en = _line_with(zh, "material missing ref"), _line_with(en, "material missing ref")
    assert "来源标签：material，没有出处" in material_zh
    assert "source label: material, no source" in material_en
    assert f"{ZH_RAW}data_checked" in _line_with(html_zh, "checked from amounts")
    assert f"{EN_RAW} data_checked" in _line_with(html_en, "checked from amounts")
    _assert_conclusion_open(zh, en)
