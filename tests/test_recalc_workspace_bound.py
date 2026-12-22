"""Recalc files outside the workspace must not count as checked.

Synthetic materials only: one listed material file and optional recalc paths.
"""

from __future__ import annotations

import json
from pathlib import Path

from aib.understanding import is_checked


def _ws(tmp_path: Path, name: str = "ws") -> Path:
    ws = tmp_path / name
    ws.mkdir()
    (ws / "orders.csv").write_text("day,region,amount\n2026-09-01,east,10\n", encoding="utf-8")
    (ws / "materials.json").write_text(
        json.dumps([{"id": "m1", "path": "orders.csv", "received": "2026-12-22"}]),
        encoding="utf-8",
    )
    return ws


def _record(*, recalc) -> dict:
    return {
        "id": "u",
        "content": "slice note",
        "status": "inferred",
        "basis": {"type": "material", "material": "m1", "recalc": recalc},
        "applies_to": "orders.region",
    }


# --- reverse: outside the workspace must stay unchecked ---


def test_absolute_path_outside_workspace_is_not_checked(tmp_path):
    ws = _ws(tmp_path)
    outside = tmp_path / "outside-recalc.json"
    outside.write_text("{}", encoding="utf-8")
    assert is_checked(ws, _record(recalc=str(outside))) is False


def test_parent_escape_path_is_not_checked(tmp_path):
    ws = _ws(tmp_path)
    outside = tmp_path / "escaped.json"
    outside.write_text("{}", encoding="utf-8")
    assert is_checked(ws, _record(recalc="../escaped.json")) is False


def test_symlink_inside_workspace_pointing_outside_is_not_checked(tmp_path):
    ws = _ws(tmp_path)
    outside = tmp_path / "ext-recalc.json"
    outside.write_text("{}", encoding="utf-8")
    link = ws / "link-recalc.json"
    link.symlink_to(outside)
    assert is_checked(ws, _record(recalc="link-recalc.json")) is False


def test_adjacent_same_prefix_directory_is_not_checked(tmp_path):
    ws = _ws(tmp_path, "ws")
    other = tmp_path / "ws-other"
    other.mkdir()
    target = other / "recalc.json"
    target.write_text("{}", encoding="utf-8")
    assert is_checked(ws, _record(recalc=str(target))) is False
    assert is_checked(ws, _record(recalc="../ws-other/recalc.json")) is False


# --- forward: in-workspace recalc files count as checked ---


def test_relative_path_inside_workspace_is_checked(tmp_path):
    ws = _ws(tmp_path)
    (ws / "recalc.json").write_text("{}", encoding="utf-8")
    assert is_checked(ws, _record(recalc="recalc.json")) is True


def test_subdirectory_file_inside_workspace_is_checked(tmp_path):
    ws = _ws(tmp_path)
    sub = ws / "checks"
    sub.mkdir()
    (sub / "recalc.json").write_text("{}", encoding="utf-8")
    assert is_checked(ws, _record(recalc="checks/recalc.json")) is True


def test_absolute_path_inside_workspace_is_checked(tmp_path):
    ws = _ws(tmp_path)
    recalc = ws / "recalc.json"
    recalc.write_text("{}", encoding="utf-8")
    assert is_checked(ws, _record(recalc=str(recalc.resolve()))) is True


def test_workspace_opened_via_symlink_is_checked(tmp_path):
    real = _ws(tmp_path, "real-ws")
    (real / "recalc.json").write_text("{}", encoding="utf-8")
    link_ws = tmp_path / "link-ws"
    link_ws.symlink_to(real)
    assert is_checked(link_ws, _record(recalc="recalc.json")) is True


# --- neutral: stay unchecked ---


def test_empty_recalc_is_not_checked(tmp_path):
    ws = _ws(tmp_path)
    assert is_checked(ws, _record(recalc="")) is False


def test_missing_recalc_file_is_not_checked(tmp_path):
    ws = _ws(tmp_path)
    assert is_checked(ws, _record(recalc="missing-recalc.json")) is False


def test_recalc_directory_is_not_checked(tmp_path):
    ws = _ws(tmp_path)
    (ws / "recalc-dir").mkdir()
    assert is_checked(ws, _record(recalc="recalc-dir")) is False


def test_non_material_basis_is_not_checked(tmp_path):
    ws = _ws(tmp_path)
    (ws / "recalc.json").write_text("{}", encoding="utf-8")
    record = {
        "id": "u",
        "content": "slice note",
        "status": "inferred",
        "basis": {"type": "data", "recalc": "recalc.json"},
        "applies_to": "orders.region",
    }
    assert is_checked(ws, record) is False
