"""Understanding-record entry: materials list, quote, basis, and checked vs not checked.

Neutral tables only: orders with day, region, amount.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aib import cli

QUOTE = "the west rows are the slice we mean"


def _invoke(capsys, *argv):
    try:
        rc = cli.main(list(argv))
    except SystemExit as exc:
        rc = exc.code if isinstance(exc.code, int) else 1
    cap = capsys.readouterr()
    payload = None
    if cap.out.strip():
        try:
            payload = json.loads(cap.out)
        except json.JSONDecodeError:
            payload = cap.out
    return rc, payload, cap.err


def _write_orders(path: Path) -> Path:
    # Repeating amounts and enough rows so existing intake treats amount as a measure, not an identifier.
    amounts = [10, 20, 10, 20, 15, 25, 15, 25]
    lines = ["day,region,amount"]
    i = 0
    for month, days in (("2026-09", range(1, 15)), ("2026-10", range(1, 15))):
        for day in days:
            for region in ("east", "west"):
                lines.append(f"{month}-{day:02d},{region},{amounts[i % len(amounts)]}")
                i += 1
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _new_route_ws(tmp_path: Path, *, materials=None) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    orders = _write_orders(ws / "orders.csv")
    (ws / "new_route.json").write_text(json.dumps({"route": "new", "created": "2026-12-22"}), encoding="utf-8")
    if materials is None:
        materials = [{"id": "m1", "path": "orders.csv", "received": "2026-12-22"}]
    (ws / "materials.json").write_text(json.dumps(materials), encoding="utf-8")
    (ws / "notes.txt").write_text("west region is the slice\n", encoding="utf-8")
    return ws


def _record(capsys, ws: Path, payload: dict):
    return _invoke(capsys, "record-understanding", "--workspace", str(ws), "--json", json.dumps(payload))


def _lines(ws: Path) -> list[dict]:
    path = ws / "understanding.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


def _list(capsys, ws: Path):
    return _invoke(capsys, "record-understanding", "--workspace", str(ws), "--list")


def test_init_new_route_registers_received_materials(tmp_path, capsys):
    data = _write_orders(tmp_path / "orders.csv")
    ws = tmp_path / "ws"
    rc, payload, err = _invoke(capsys, "init", str(data), "--workspace", str(ws), "--lang", "en", "--new-route")
    assert rc == 0, err
    marker = json.loads((ws / "new_route.json").read_text(encoding="utf-8"))
    assert marker["route"] == "new"
    assert marker.get("created")
    materials = json.loads((ws / "materials.json").read_text(encoding="utf-8"))
    assert materials, "received tables must be registered"
    row = materials[0]
    assert set(row) >= {"id", "path", "received"}
    stored = (ws / row["path"]).resolve()
    assert stored.exists()


def test_user_confirmed_with_quote_is_stored_with_quote(tmp_path, capsys):
    ws = _new_route_ws(tmp_path)
    rc, payload, err = _record(capsys, ws, {
        "id": "u1",
        "content": "west is the slice",
        "status": "user_confirmed",
        "basis": {"type": "material", "material": "m1"},
        "quote": QUOTE,
        "applies_to": "orders.region",
    })
    assert rc == 0, err
    rows = _lines(ws)
    assert len(rows) == 1
    row = rows[0]
    assert row["id"] == "u1"
    assert row["content"] == "west is the slice"
    assert row["status"] == "user_confirmed"
    assert row["quote"] == QUOTE
    assert row["applies_to"] == "orders.region"
    assert row["basis"]["type"] == "material"
    assert row.get("recorded")


def test_user_confirmed_without_quote_is_stored_as_inferred(tmp_path, capsys):
    ws = _new_route_ws(tmp_path)
    rc, payload, err = _record(capsys, ws, {
        "id": "u2",
        "content": "west is the slice",
        "status": "user_confirmed",
        "basis": {"type": "material", "material": "m1"},
        "quote": "   ",
        "applies_to": "orders.region",
    })
    assert rc == 0, err
    row = _lines(ws)[0]
    assert row["status"] == "inferred"
    assert not str(row.get("quote") or "").strip()


def _reject_text(payload, err) -> str:
    blob = err or ""
    if isinstance(payload, dict):
        blob += json.dumps(payload, ensure_ascii=False)
    elif payload:
        blob += str(payload)
    return blob.lower()


def test_missing_basis_is_rejected_and_does_not_write(tmp_path, capsys):
    ws = _new_route_ws(tmp_path)
    rc, payload, err = _record(capsys, ws, {
        "id": "u3",
        "content": "west is the slice",
        "status": "inferred",
        "applies_to": "orders.region",
    })
    assert rc != 0
    text = _reject_text(payload, err)
    assert "invalid choice" not in text
    assert "basis" in text
    assert _lines(ws) == []


def test_missing_basis_file_is_rejected_and_does_not_write(tmp_path, capsys):
    ws = _new_route_ws(tmp_path)
    rc, payload, err = _record(capsys, ws, {
        "id": "u4",
        "content": "west is the slice",
        "status": "inferred",
        "basis": {"type": "material", "material": "no-such-material"},
        "applies_to": "orders.region",
    })
    assert rc != 0
    text = _reject_text(payload, err)
    assert "invalid choice" not in text
    assert "basis" in text or "material" in text or "not found" in text or "missing" in text
    assert _lines(ws) == []


def test_passed_data_checked_without_entry_output_is_stored_inferred(tmp_path, capsys):
    ws = _new_route_ws(tmp_path)
    rc, payload, err = _record(capsys, ws, {
        "id": "u5",
        "content": "amount adds up",
        "status": "data_checked",
        "basis": {"type": "data", "recalc": ""},
        "applies_to": "orders.amount",
    })
    assert rc == 0, err
    assert _lines(ws)[0]["status"] == "inferred"

    rc, payload, err = _record(capsys, ws, {
        "id": "u5",
        "content": "amount adds up",
        "status": "data_checked",
        "basis": {"type": "data", "recalc": ""},
        "applies_to": "orders.amount",
    })
    assert rc == 0, err
    latest = [r for r in _lines(ws) if r["id"] == "u5"][-1]
    assert latest["status"] == "inferred"


def test_checked_when_material_in_list_and_recalc_file_exists(tmp_path, capsys):
    ws = _new_route_ws(tmp_path)
    recalc = ws / "recalc.json"
    recalc.write_text("{}", encoding="utf-8")
    rc, payload, err = _record(capsys, ws, {
        "id": "u6",
        "content": "west matches the note",
        "status": "inferred",
        "basis": {"type": "material", "material": "m1", "recalc": "recalc.json"},
        "applies_to": "orders.region",
    })
    assert rc == 0, err
    rc, listed, err = _list(capsys, ws)
    assert rc == 0, err
    rec = next(r for r in listed["records"] if r["id"] == "u6")
    assert rec["checked"] is True


def test_not_checked_when_materials_list_is_empty(tmp_path, capsys):
    ws = _new_route_ws(tmp_path, materials=[])
    recalc = ws / "recalc.json"
    recalc.write_text("{}", encoding="utf-8")
    rc, payload, err = _record(capsys, ws, {
        "id": "u7",
        "content": "west matches the note",
        "status": "inferred",
        "basis": {"type": "none"},
        "applies_to": "orders.region",
    })
    assert rc == 0, err
    rc, listed, err = _list(capsys, ws)
    assert rc == 0, err
    rec = next(r for r in listed["records"] if r["id"] == "u7")
    assert rec["checked"] is False


def test_not_checked_when_recalc_file_is_missing(tmp_path, capsys):
    ws = _new_route_ws(tmp_path)
    rc, payload, err = _record(capsys, ws, {
        "id": "u8",
        "content": "west matches the note",
        "status": "inferred",
        "basis": {"type": "material", "material": "m1", "recalc": "missing-recalc.json"},
        "applies_to": "orders.region",
    })
    assert rc == 0, err
    rc, listed, err = _list(capsys, ws)
    assert rc == 0, err
    rec = next(r for r in listed["records"] if r["id"] == "u8")
    assert rec["checked"] is False


def test_hand_edited_data_checked_does_not_count(tmp_path, capsys):
    ws = _new_route_ws(tmp_path)
    rc, payload, err = _record(capsys, ws, {
        "id": "u9",
        "content": "amount adds up",
        "status": "inferred",
        "basis": {"type": "none"},
        "applies_to": "orders.amount",
    })
    assert rc == 0, err
    path = ws / "understanding.jsonl"
    row = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    row["status"] = "data_checked"
    path.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    rc, listed, err = _list(capsys, ws)
    assert rc == 0, err
    rec = next(r for r in listed["records"] if r["id"] == "u9")
    assert rec["status"] == "inferred"
    assert rec["checked"] is False


def test_understanding_row_has_content_status_basis_applies_to(tmp_path, capsys):
    ws = _new_route_ws(tmp_path)
    rc, payload, err = _record(capsys, ws, {
        "id": "u10",
        "content": "region is a cut",
        "status": "inferred",
        "basis": {"type": "none"},
        "applies_to": "orders",
    })
    assert rc == 0, err
    row = _lines(ws)[0]
    for key in ("content", "status", "basis", "applies_to"):
        assert key in row
