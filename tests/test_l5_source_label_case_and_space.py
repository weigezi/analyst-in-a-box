"""L5: case and surrounding spaces do not change guess presentation.

Neutral fictional orders only. Inferred and spaced guessed or inferred labels
match the lowercase unspaced forms in both the opening and the footnote.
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

ZH_GUESS = "AI 猜的"
EN_GUESS = "AI guess"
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


def _opening_and_footnote(zh: str, en: str, needle: str) -> tuple[str, str, str, str]:
    return (
        _line_with(zh, needle),
        _line_with(en, needle),
        _footnote(zh, "zh"),
        _footnote(en, "en"),
    )


def _assert_guess_presentation(zh: str, en: str, needle: str) -> None:
    line_zh, line_en, fn_zh, fn_en = _opening_and_footnote(zh, en, needle)
    assert ZH_GUESS in line_zh
    assert EN_GUESS in line_en
    assert ZH_LOOKED in fn_zh
    assert EN_LOOKED in fn_en.lower()
    assert "核对" not in fn_zh
    assert "checked" not in fn_en.lower()


def test_inferred_case_variant_matches_lowercase_guess(tmp_path):
    rec_l, zh_l, en_l = _render_sources(tmp_path / "lower", [
        {"item_type": "scope", "id": "inferred_scope", "include": {"region": "west"},
         "origin": "guessed", "source_kind": "inferred", "status": "proposed", "quote": ""},
    ])
    rec_c, zh_c, en_c = _render_sources(tmp_path / "case", [
        {"item_type": "scope", "id": "Inferred_scope", "include": {"region": "west"},
         "origin": "guessed", "source_kind": "Inferred", "status": "proposed", "quote": ""},
    ])
    assert rec_l["blocked"] is False and rec_c["blocked"] is False
    _assert_guess_presentation(zh_l, en_l, "inferred_scope")
    _assert_guess_presentation(zh_c, en_c, "Inferred_scope")
    _assert_conclusion_open(zh_c, en_c)


def test_inferred_surrounding_spaces_match_unspaced_guess(tmp_path):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "scope", "id": "spaced_inferred", "include": {"region": "west"},
         "origin": "guessed", "source_kind": " inferred ", "status": "proposed", "quote": ""},
    ])
    assert rec["blocked"] is False
    _assert_guess_presentation(zh, en, "spaced_inferred")
    _assert_conclusion_open(zh, en)


def test_guessed_origin_surrounding_spaces_match_unspaced_guess(tmp_path):
    rec_plain, zh_plain, en_plain = _render_sources(tmp_path / "plain", [
        {"item_type": "scope", "id": "plain_guess", "include": {"region": "west"},
         "origin": "guessed", "quote": ""},
    ])
    rec_spaced, zh_spaced, en_spaced = _render_sources(tmp_path / "spaced", [
        {"item_type": "scope", "id": "spaced_guess", "include": {"region": "west"},
         "origin": " guessed ", "quote": ""},
    ])
    assert rec_plain["blocked"] is False and rec_spaced["blocked"] is False
    _assert_guess_presentation(zh_plain, en_plain, "plain_guess")
    _assert_guess_presentation(zh_spaced, en_spaced, "spaced_guess")
    _assert_conclusion_open(zh_spaced, en_spaced)


def test_unconfirmed_origin_surrounding_spaces_match_unspaced_guess(tmp_path):
    rec, zh, en = _render_sources(tmp_path, [
        {"item_type": "filter", "dimension": "channel", "values": "app",
         "origin": " unconfirmed ", "quote": ""},
    ])
    assert rec["blocked"] is False
    _assert_guess_presentation(zh, en, "channel=app")
    _assert_conclusion_open(zh, en)
