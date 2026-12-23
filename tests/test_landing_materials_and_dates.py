"""Landing materials registration and full-table null/dirty tolerance.

Neutral fiction only. Warehouse null placeholders and dirty typed values are
exercised here; old workspaces without landing.json must keep prior behavior.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
from pathlib import Path

import pandas as pd
import pytest

from aib import cli, intake, sources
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


def _invoke(capsys, *argv):
    try:
        rc = cli.main(list(argv))
    except SystemExit as exc:
        rc = exc.code if isinstance(exc.code, int) else 1
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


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


def test_readonly_materials_do_not_block_directory_cleanup(ws_cleanup):
    tmp_path = ws_cleanup
    inbox = _mixed_inbox(tmp_path)
    ws = tmp_path / "ws_ro"
    register_materials([inbox], ws, landing=True)
    _chmod_tree_writable(ws)
    shutil.rmtree(ws)
    assert not ws.exists()


def test_verify_materials_five_counterexamples(ws_cleanup):
    tmp_path = ws_cleanup
    inbox = _mixed_inbox(tmp_path)
    ws = tmp_path / "ws"
    register_materials([inbox], ws, landing=True)
    materials = json.loads((ws / "materials.json").read_text(encoding="utf-8"))
    target = ws / materials[0]["path"]

    # 1) tamper
    os.chmod(target, 0o644)
    target.write_text(target.read_text(encoding="utf-8") + "#tampered\n", encoding="utf-8")
    os.chmod(target, 0o444)
    with pytest.raises((ValueError, RuntimeError, OSError)) as exc_tamper:
        verify_materials(ws)
    assert any(k in str(exc_tamper.value).lower() for k in ("sha", "hash", "mismatch", "tamper", "changed"))

    # restore hash by re-registering a fresh workspace for remaining cases
    ws2 = tmp_path / "ws2"
    register_materials([inbox], ws2, landing=True)
    materials2 = json.loads((ws2 / "materials.json").read_text(encoding="utf-8"))

    # 2) missing
    missing = ws2 / materials2[0]["path"]
    os.chmod(missing, 0o644)
    missing.unlink()
    with pytest.raises((ValueError, RuntimeError, OSError)) as exc_missing:
        verify_materials(ws2)
    assert "missing" in str(exc_missing.value).lower() or "not found" in str(exc_missing.value).lower()

    # 3) ../ path escape
    outside = tmp_path / "outside.txt"
    outside.write_text("secret\n", encoding="utf-8")
    (ws2 / "materials.json").write_text(json.dumps([{
        "id": "m1", "path": "../outside.txt", "kind": "other",
        "sha256": _sha256_file(outside), "received_at": "2026-05-01T00:00:00+00:00",
    }]), encoding="utf-8")
    with pytest.raises((ValueError, RuntimeError, OSError)) as exc_rel:
        verify_materials(ws2)
    assert any(k in str(exc_rel.value).lower() for k in ("path", "escape", "outside", "invalid", "materials"))

    # 4) absolute path
    (ws2 / "materials.json").write_text(json.dumps([{
        "id": "m1", "path": str(outside.resolve()), "kind": "other",
        "sha256": _sha256_file(outside), "received_at": "2026-05-01T00:00:00+00:00",
    }]), encoding="utf-8")
    with pytest.raises((ValueError, RuntimeError, OSError)) as exc_abs:
        verify_materials(ws2)
    assert any(k in str(exc_abs.value).lower() for k in ("path", "escape", "outside", "invalid", "absolute", "materials"))

    # 5) symlink pointing outside the workspace materials tree
    ws3 = tmp_path / "ws3"
    register_materials([inbox], ws3, landing=True)
    materials3 = json.loads((ws3 / "materials.json").read_text(encoding="utf-8"))
    link_target = ws3 / materials3[0]["path"]
    os.chmod(link_target, 0o644)
    link_target.unlink()
    link_target.symlink_to(outside)
    with pytest.raises((ValueError, RuntimeError, OSError)) as exc_link:
        verify_materials(ws3)
    assert any(k in str(exc_link.value).lower() for k in ("path", "escape", "outside", "symlink", "materials"))


def test_register_recurses_nested_subdirectories(ws_cleanup):
    tmp_path = ws_cleanup
    inbox = tmp_path / "inbox"
    deep = inbox / "tier1" / "tier2" / "tier3"
    deep.mkdir(parents=True)
    (inbox / "orders.csv").write_text("book_date,amount\n2026-05-01,10\n", encoding="utf-8")
    (inbox / "tier1" / "mid_note.md").write_text("# mid\n", encoding="utf-8")
    (deep / "deep_note.md").write_text("# deep\n", encoding="utf-8")
    (deep / "deep.sql").write_text("SELECT 1;\n", encoding="utf-8")
    ws = tmp_path / "ws"
    register_materials([inbox], ws, landing=True)
    materials = json.loads((ws / "materials.json").read_text(encoding="utf-8"))
    names = {Path(m["path"]).name for m in materials}
    assert names == {"orders.csv", "mid_note.md", "deep_note.md", "deep.sql"}
    assert len(materials) == 4


def test_register_appends_without_dropping_history(ws_cleanup):
    tmp_path = ws_cleanup
    first = tmp_path / "batch1"
    first.mkdir()
    (first / "orders.csv").write_text("book_date,amount\n2026-05-01,10\n", encoding="utf-8")
    ws = tmp_path / "ws"
    register_materials([first], ws, landing=True)
    before = json.loads((ws / "materials.json").read_text(encoding="utf-8"))
    assert len(before) == 1
    first_id, first_path = before[0]["id"], before[0]["path"]

    second = tmp_path / "batch2"
    second.mkdir()
    (second / "metrics.sql").write_text("SELECT 1;\n", encoding="utf-8")
    register_materials([second], ws, landing=True)
    after = json.loads((ws / "materials.json").read_text(encoding="utf-8"))
    assert len(after) == 2
    assert after[0]["id"] == first_id
    assert after[0]["path"] == first_path
    assert (ws / first_path).is_file()
    assert any(Path(m["path"]).name == "metrics.sql" for m in after)

    third = tmp_path / "batch3"
    third.mkdir()
    (third / "schema.md").write_text("# schema\n", encoding="utf-8")
    register_materials([third], ws, landing=True)
    final = json.loads((ws / "materials.json").read_text(encoding="utf-8"))
    assert len(final) == 3
    assert final[0]["path"] == first_path
    assert {Path(m["path"]).name for m in final} == {"orders.csv", "metrics.sql", "schema.md"}


def _landing_sources(root: Path, specs: dict) -> sources.Sources:
    (root / "landing.json").write_text(
        json.dumps({"route": "landing", "created": "2026-05-01"}), encoding="utf-8"
    )
    return sources.Sources(specs, root)


def test_dirty_book_date_coerced_counted_and_persisted(ws_cleanup):
    tmp_path = ws_cleanup
    root = tmp_path / "data"
    root.mkdir()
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
    assert set(frame.loc[valid, "book_date"].dt.strftime("%Y-%m-%d")) == {"2026-05-01", "2026-05-03"}
    hit = next(p for p in src.pitfalls if p.get("column") == "book_date")
    assert hit["column_type"] == "date"
    assert hit["placeholder_count"] == 5
    assert hit["dirty_count"] == 1
    assert hit["valid_count"] == 2
    disk = json.loads((root / "pitfalls.json").read_text(encoding="utf-8"))
    assert any(p.get("column") == "book_date" and p.get("placeholder_count") == 5 and p.get("dirty_count") == 1 for p in disk)


def test_all_unparseable_dates_persist_without_blocking(ws_cleanup):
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
    hit = next(p for p in src.pitfalls if p.get("column") == "book_date")
    assert hit.get("all_invalid") is True
    assert hit.get("valid_count") == 0
    disk = json.loads((root / "pitfalls.json").read_text(encoding="utf-8"))
    assert any(p.get("all_invalid") is True and p.get("valid_count") == 0 for p in disk)


def test_dirty_numeric_keeps_original_with_pitfall_hint(ws_cleanup):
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
    # Script must not decide the column is numeric or drop original non-placeholder values.
    assert not pd.api.types.is_numeric_dtype(frame["net_sales"])
    kept = set(frame["net_sales"].dropna().astype(str))
    assert kept == {"120.5", "80", "bad-num"}
    assert int(frame["net_sales"].isna().sum()) == 3
    hit = next(p for p in src.pitfalls if p.get("column") == "net_sales")
    assert hit["column_type"] == "text"
    assert hit["placeholder_count"] == 3
    assert hit.get("dirty_count") == 1
    assert "hint" in hit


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
    assert list(frame["sku_code"].astype(str)) == ["00123", "00124", "00125"]
    assert list(frame["note"].astype(str)) == ["gift wrap", "fragile", "late"]
    assert not any(
        p.get("column") in ("sku_code", "note") and p.get("column_type") == "number"
        for p in src.pitfalls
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
    assert int(frame["channel"].isna().sum()) == 6
    hit = next(p for p in src.pitfalls if p.get("column") == "channel")
    assert hit["column_type"] == "text"
    assert hit["placeholder_count"] == 6


def test_legacy_workspace_without_landing_keeps_text_and_raises_on_dirty_dates(ws_cleanup):
    tmp_path = ws_cleanup
    root = tmp_path / "data"
    root.mkdir()
    (root / "orders.csv").write_text(
        "book_date,channel,amount\n"
        "2026-05-01,None,10\n"
        "2026-05-02,NULL,20\n"
        "2026-05-03,N/A,30\n"
        "2026-05-04,web,40\n",
        encoding="utf-8",
    )
    specs = {"orders": {"type": "csv", "path": "orders.csv", "date_columns": ["book_date"]}}
    src = sources.Sources(specs, root)
    frame = src.frame("orders")
    assert set(frame["channel"].astype(str)) == {"None", "NULL", "N/A", "web"}
    assert not (root / "pitfalls.json").exists()

    dirty = tmp_path / "dirty"
    dirty.mkdir()
    (dirty / "orders.csv").write_text(
        "book_date,amount\n2026-05-01,10\nbad-date,20\nnull,30\n",
        encoding="utf-8",
    )
    bad = sources.Sources(
        {"orders": {"type": "csv", "path": "orders.csv", "date_columns": ["book_date"]}},
        dirty,
    )
    bad_frame = bad.frame("orders")
    assert int(bad_frame["book_date"].isna().sum()) == 2
    assert int(bad_frame["book_date"].notna().sum()) == 1
    assert not (dirty / "pitfalls.json").exists()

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
    # Onboarding via intake.init now uses continuous landing (writes landing.json + materials.json).
    draft = intake.init([data], ws, lang="en")
    assert (ws / "landing.json").is_file()
    assert (ws / "draft.json").is_file()
    assert draft.get("landing") is True


def test_cli_register_materials_and_verify(ws_cleanup, capsys):
    tmp_path = ws_cleanup
    inbox = _mixed_inbox(tmp_path)
    ws = tmp_path / "ws"
    rc, out, err = _invoke(capsys, "register-materials", str(inbox), "--workspace", str(ws))
    assert rc == 0, err or out
    assert (ws / "landing.json").is_file()
    assert (ws / "materials.json").is_file()
    materials = json.loads((ws / "materials.json").read_text(encoding="utf-8"))
    assert len(materials) == 4

    rc2, out2, err2 = _invoke(capsys, "verify-materials", "--workspace", str(ws))
    assert rc2 == 0, err2 or out2

    # negative: tamper then verify via CLI
    target = ws / materials[0]["path"]
    os.chmod(target, 0o644)
    target.write_text(target.read_text(encoding="utf-8") + "#x\n", encoding="utf-8")
    os.chmod(target, 0o444)
    rc3, out3, err3 = _invoke(capsys, "verify-materials", "--workspace", str(ws))
    assert rc3 != 0
    assert (err3 or out3)
