"""Landing materials registration and full-table null/dirty tolerance.

Neutral fiction only. Warehouse null placeholders and dirty typed values are
exercised here; old workspaces without landing.json must keep prior behavior.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path

import pandas as pd
import pytest

from aib import intake, sources
from aib.landing_materials import register_materials, verify_materials


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _chmod_tree_writable(root: Path) -> None:
    """Readonly materials must not block pytest tmp cleanup."""
    if not root.exists():
        return
    for p in root.rglob("*"):
        if p.is_file():
            try:
                p.chmod(0o644)
            except OSError:
                pass
        elif p.is_dir():
            try:
                p.chmod(0o755)
            except OSError:
                pass


@pytest.fixture
def ws_cleanup(tmp_path):
    yield tmp_path
    _chmod_tree_writable(tmp_path)


def _mixed_inbox(tmp_path: Path) -> Path:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "orders.csv").write_text(
        "book_date,region,amount\n2026-05-01,east,10\n2026-05-02,west,20\n",
        encoding="utf-8",
    )
    (inbox / "metrics.sql").write_text(
        "SELECT region, SUM(amount) AS total FROM orders GROUP BY region;\n",
        encoding="utf-8",
    )
    (inbox / "schema.md").write_text(
        "# schema\n\n- book_date: calendar day of the booking\n- amount: money\n",
        encoding="utf-8",
    )
    (inbox / "weekly_report.md").write_text(
        "# weekly report\n\nBookings held steady in the sample week.\n",
        encoding="utf-8",
    )
    return inbox


def test_register_mixed_materials_readonly_and_verify(ws_cleanup):
    tmp_path = ws_cleanup
    inbox = _mixed_inbox(tmp_path)
    ws = tmp_path / "ws"
    result = register_materials([inbox], ws, landing=True)

    assert (ws / "landing.json").is_file()
    landing = json.loads((ws / "landing.json").read_text(encoding="utf-8"))
    assert landing.get("route") == "landing"

    materials = json.loads((ws / "materials.json").read_text(encoding="utf-8"))
    assert len(materials) == 4
    by_name = {Path(m["path"]).name: m for m in materials}
    assert set(by_name) == {"orders.csv", "metrics.sql", "schema.md", "weekly_report.md"}

    assert by_name["orders.csv"]["kind"] == "table"
    assert by_name["orders.csv"]["path"].startswith("materials/tables/")
    assert by_name["metrics.sql"]["kind"] == "sql"
    assert by_name["metrics.sql"]["path"].startswith("materials/sql/")
    assert by_name["schema.md"]["kind"] == "schema_doc"
    assert by_name["schema.md"]["path"].startswith("materials/docs/")
    assert by_name["weekly_report.md"]["kind"] == "report"
    assert by_name["weekly_report.md"]["path"].startswith("materials/reports/")

    for row in materials:
        assert set(row) >= {"id", "path", "kind", "sha256", "received_at"}
        stored = ws / row["path"]
        assert stored.is_file()
        mode = stored.stat().st_mode
        assert mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH) == 0
        assert oct(mode & 0o777) == "0o444"
        assert row["sha256"] == _sha256_file(stored)

    verify_materials(ws)
    assert result["materials"] == materials


def test_verify_materials_detects_tamper(ws_cleanup):
    tmp_path = ws_cleanup
    inbox = _mixed_inbox(tmp_path)
    ws = tmp_path / "ws"
    register_materials([inbox], ws, landing=True)
    materials = json.loads((ws / "materials.json").read_text(encoding="utf-8"))
    target = ws / materials[0]["path"]
    os.chmod(target, 0o644)
    target.write_text(target.read_text(encoding="utf-8") + "#tampered\n", encoding="utf-8")
    os.chmod(target, 0o444)
    with pytest.raises((ValueError, RuntimeError, OSError)) as exc:
        verify_materials(ws)
    msg = str(exc.value).lower()
    assert "sha" in msg or "hash" in msg or "mismatch" in msg or "tamper" in msg or "changed" in msg


def test_verify_materials_detects_missing_and_path_escape(ws_cleanup):
    tmp_path = ws_cleanup
    inbox = _mixed_inbox(tmp_path)
    ws = tmp_path / "ws"
    register_materials([inbox], ws, landing=True)
    materials = json.loads((ws / "materials.json").read_text(encoding="utf-8"))
    missing = ws / materials[0]["path"]
    os.chmod(missing, 0o644)
    missing.unlink()
    with pytest.raises((ValueError, RuntimeError, OSError)) as exc_missing:
        verify_materials(ws)
    assert "missing" in str(exc_missing.value).lower() or "not found" in str(exc_missing.value).lower()

    # restore a materials.json that points outside materials/
    outside = tmp_path / "outside.txt"
    outside.write_text("secret\n", encoding="utf-8")
    bad = [{
        "id": "m1",
        "path": "../outside.txt",
        "kind": "other",
        "sha256": _sha256_file(outside),
        "received_at": "2026-05-01T00:00:00+00:00",
    }]
    (ws / "materials.json").write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises((ValueError, RuntimeError, OSError)) as exc_escape:
        verify_materials(ws)
    msg = str(exc_escape.value).lower()
    assert "path" in msg or "escape" in msg or "outside" in msg or "invalid" in msg or "materials" in msg


def _landing_sources(root: Path, specs: dict) -> sources.Sources:
    """Landing (or explicit) mode: full-table placeholder / dirty tolerance is on."""
    (root / "landing.json").write_text(
        json.dumps({"route": "landing", "created": "2026-05-01"}), encoding="utf-8"
    )
    return sources.Sources(specs, root)


def test_dirty_book_date_coerced_and_counted(ws_cleanup):
    tmp_path = ws_cleanup
    root = tmp_path / "data"
    root.mkdir()
    # \N is a common warehouse null export token
    (root / "orders.csv").write_text(
        "book_date,amount\n"
        "2026-05-01,10\n"
        "null,20\n"
        "NULL,30\n"
        "\\N,40\n"
        "N/A,50\n"
        ",60\n"
        "bad-date,70\n"
        "2026-05-03,80\n",
        encoding="utf-8",
    )
    specs = {"orders": {"type": "csv", "path": "orders.csv", "date_columns": ["book_date"]}}
    src = _landing_sources(root, specs)
    frame = src.frame("orders")
    assert pd.api.types.is_datetime64_any_dtype(frame["book_date"])
    valid = frame["book_date"].notna()
    assert int(valid.sum()) == 2
    assert set(frame.loc[valid, "book_date"].dt.strftime("%Y-%m-%d")) == {
        "2026-05-01",
        "2026-05-03",
    }
    pitfalls = getattr(src, "pitfalls", None)
    assert pitfalls, "dirty / placeholder dates must be recorded as pitfalls"
    hit = next(p for p in pitfalls if p.get("column") == "book_date" or p.get("field") == "book_date")
    assert hit.get("column_type", hit.get("type")) in ("date", "datetime")
    # placeholders: null, NULL, \N, N/A, "" ; dirty: bad-date
    placeholder = hit.get("placeholder_count", 0)
    dirty = hit.get("dirty_count", hit.get("unparseable_count", 0))
    assert placeholder + dirty >= 6
    assert dirty >= 1
    assert hit.get("valid_count", 2) == 2


def test_all_unparseable_dates_are_exposed(ws_cleanup):
    tmp_path = ws_cleanup
    root = tmp_path / "data"
    root.mkdir()
    (root / "orders.csv").write_text(
        "book_date,amount\nnull,10\nbad-date,20\nNULL,30\n",
        encoding="utf-8",
    )
    specs = {"orders": {"type": "csv", "path": "orders.csv", "date_columns": ["book_date"]}}
    src = _landing_sources(root, specs)
    frame = src.frame("orders")
    assert int(frame["book_date"].notna().sum()) == 0
    pitfalls = getattr(src, "pitfalls", None) or []
    hit = next(
        (
            p for p in pitfalls
            if (p.get("column") == "book_date" or p.get("field") == "book_date")
            and (
                p.get("valid_count") == 0
                or p.get("all_invalid")
                or p.get("severity") in ("all_invalid", "no_valid_dates", "empty_after_parse")
            )
        ),
        None,
    )
    assert hit is not None, "an all-invalid date column must be exposed, not swallowed"


def test_dirty_numeric_coerced_and_counted(ws_cleanup):
    tmp_path = ws_cleanup
    root = tmp_path / "data"
    root.mkdir()
    (root / "orders.csv").write_text(
        "book_date,net_sales\n"
        "2026-05-01,120.5\n"
        "2026-05-02,null\n"
        "2026-05-03,\\N\n"
        "2026-05-04,N/A\n"
        "2026-05-05,bad-num\n"
        "2026-05-06,80\n",
        encoding="utf-8",
    )
    specs = {"orders": {"type": "csv", "path": "orders.csv", "date_columns": ["book_date"]}}
    src = _landing_sources(root, specs)
    frame = src.frame("orders")
    assert pd.api.types.is_numeric_dtype(frame["net_sales"])
    valid = frame["net_sales"].notna()
    assert int(valid.sum()) == 2
    assert sorted(frame.loc[valid, "net_sales"].tolist()) == pytest.approx([80.0, 120.5])
    pitfalls = getattr(src, "pitfalls", None) or []
    hit = next(p for p in pitfalls if p.get("column") == "net_sales" or p.get("field") == "net_sales")
    assert hit.get("column_type", hit.get("type")) in ("number", "numeric", "float")
    assert hit.get("placeholder_count", 0) + hit.get("dirty_count", 0) >= 4
    assert hit.get("dirty_count", 0) >= 1


def test_leading_zero_ids_and_pure_text_not_forced_numeric(ws_cleanup):
    tmp_path = ws_cleanup
    root = tmp_path / "data"
    root.mkdir()
    (root / "orders.csv").write_text(
        "book_date,sku_code,note\n"
        "2026-05-01,00123,gift wrap\n"
        "2026-05-02,00124,fragile\n"
        "2026-05-03,00125,late\n",
        encoding="utf-8",
    )
    specs = {"orders": {"type": "csv", "path": "orders.csv", "date_columns": ["book_date"]}}
    src = _landing_sources(root, specs)
    frame = src.frame("orders")
    # leading zeros must survive as text identifiers
    assert list(frame["sku_code"].astype(str)) == ["00123", "00124", "00125"]
    assert list(frame["note"].astype(str)) == ["gift wrap", "fragile", "late"]
    pitfalls = getattr(src, "pitfalls", None) or []
    assert not any(
        (p.get("column") in ("sku_code", "note") or p.get("field") in ("sku_code", "note"))
        and p.get("column_type", p.get("type")) in ("number", "numeric", "float")
        for p in pitfalls
    )


def test_dimension_placeholders_become_missing_under_landing(ws_cleanup):
    tmp_path = ws_cleanup
    root = tmp_path / "data"
    root.mkdir()
    (root / "orders.csv").write_text(
        "book_date,channel,amount\n"
        "2026-05-01,web,10\n"
        "2026-05-02,app,20\n"
        "2026-05-03,null,30\n"
        "2026-05-04,NULL,40\n"
        "2026-05-05,\\N,50\n"
        "2026-05-06,None,60\n"
        "2026-05-07,N/A,70\n"
        "2026-05-08,   ,80\n",
        encoding="utf-8",
    )
    specs = {"orders": {"type": "csv", "path": "orders.csv", "date_columns": ["book_date"]}}
    src = _landing_sources(root, specs)
    frame = src.frame("orders")
    vals = {str(v).strip().lower() for v in frame["channel"].dropna().unique()}
    assert vals == {"web", "app"}
    for banned in ("null", "none", "n/a", r"\n", "nan"):
        assert banned not in vals
    assert int(frame["channel"].isna().sum()) >= 6
    pitfalls = getattr(src, "pitfalls", None) or []
    hit = next(p for p in pitfalls if p.get("column") == "channel" or p.get("field") == "channel")
    assert hit.get("column_type", hit.get("type")) in ("text", "dimension", "category", "string")
    assert hit.get("placeholder_count", 0) >= 6


def test_legacy_workspace_without_landing_keeps_none_null_text(ws_cleanup):
    """No landing.json: warehouse tokens stay as text; intake path unchanged."""
    tmp_path = ws_cleanup
    root = tmp_path / "data"
    root.mkdir()
    (root / "orders.csv").write_text(
        "book_date,channel,amount\n"
        "2026-05-01,None,10\n"
        "2026-05-02,NULL,20\n"
        "2026-05-03,web,30\n",
        encoding="utf-8",
    )
    specs = {"orders": {"type": "csv", "path": "orders.csv", "date_columns": ["book_date"]}}
    # deliberately no landing.json
    src = sources.Sources(specs, root)
    frame = src.frame("orders")
    assert set(frame["channel"].astype(str)) == {"None", "NULL", "web"}

    data = tmp_path / "sales.csv"
    lines = ["day,region,amount"]
    amounts = [10, 20, 15, 25]
    i = 0
    for month, days in (("2026-09", range(1, 15)), ("2026-10", range(1, 15))):
        for day in days:
            for region in ("east", "west"):
                lines.append(f"{month}-{day:02d},{region},{amounts[i % len(amounts)]}")
                i += 1
    data.write_text("\n".join(lines) + "\n", encoding="utf-8")
    ws = tmp_path / "ws"
    draft = intake.init([data], ws, lang="en")
    assert not (ws / "landing.json").exists()
    assert (ws / "draft.json").is_file()
    assert draft.get("kind") == "tables" or "questions" in draft
    intake.init([data], ws, lang="en")
    assert not (ws / "landing.json").exists()
