"""Blocked report write after non-finite scrub must not TypeError, and charts must not invent zeros.

Path this suite guards (honest):
  A plain `aib run` without `--base` on this fictional workspace defaults to yoy, finds an empty
  base, exits 0 with "Base period has no data" — it does **not** set blocked=True.
  The TypeError / misleading-chart path is: non-finite cut fields are scrubbed to None,
  sanitize_record_for_write sets blocked=True, then write_run_outputs renders the report.
  CLI coverage below monkeypatches write_run_outputs to plant that scrub shape on a
  without-`--base` run so exit status and report voice match the blocked contract.

Positive: blocked exit, interception wording, no normal conclusion, no abs(None),
          no chart that paints missing values as +0.00 or keeps forged group/waterfall amounts.
Negative: with --base, report and record stay usable.
Neutral: old workspace (no new_route.json) unchanged for a normal with-base run.

Fictional tables only.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest
import yaml

from aib import cli
from aib.defaults import rules as default_rules
from aib.run import run, write_run_outputs
from aib.workspace import Workspace

CUR = ["2026-10-01", "2026-10-07"]
BASE = ["2026-09-01", "2026-09-07"]


def _dump(path: Path, obj) -> None:
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _write_sales(path: Path) -> Path:
    rows = ["day,store,channel,amount"]
    for day in range(1, 8):
        for store, channel, amt in (
            ("east", "online", 20 + day),
            ("east", "store", 15 + day),
            ("west", "online", 12 + day),
            ("west", "store", 10 + day),
        ):
            rows.append(f"2026-09-{day:02d},{store},{channel},{amt}")
    for day in range(1, 8):
        for store, channel, amt in (
            ("east", "online", 40 + day * 2),
            ("east", "store", 16 + day),
            ("west", "online", 13 + day),
            ("west", "store", 11 + day),
        ):
            rows.append(f"2026-10-{day:02d},{store},{channel},{amt}")
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def _write_ws(root: Path, *, new_route: bool) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _write_sales(root / "sales.csv")
    _dump(root / "project.yaml", {
        "name": "integ-nobase",
        "language": "en",
        "sources": {"sales": {"type": "csv", "path": "sales.csv", "date_columns": ["day"]}},
    })
    _dump(root / "model.yaml", {
        "north_star": "amount",
        "measures": {
            "m_amount": {
                "source": "sales", "agg": "sum", "column": "amount", "date": "day",
                "dimensions": ["store", "channel"], "additivity": "additive",
            },
        },
        "metrics": {"amount": {"label": "Amount", "measure": "m_amount", "unit": "currency"}},
        "dimensions": {
            "store": {"label": "Store", "column": "store"},
            "channel": {"label": "Channel", "column": "channel"},
        },
        "priorities": {},
        "comparisons": [],
        "scopes": {},
    })
    _dump(root / "rules.yaml", default_rules())
    _dump(root / "world.yaml", {"entities": [], "relations": [], "mechanisms": [], "events": [], "actions": []})
    if new_route:
        (root / "new_route.json").write_text(
            json.dumps({"route": "new", "created": "2026-12-22"}), encoding="utf-8"
        )
    return root


def _invoke(capsys, *argv):
    try:
        rc = cli.main(list(argv))
    except SystemExit as exc:
        rc = exc.code if isinstance(exc.code, int) else 1
    cap = capsys.readouterr()
    payload = json.loads(cap.out) if cap.out.strip() else None
    return rc, payload, cap.err


def _plant_nonfinite_deltas(s: dict) -> dict:
    """Same shape sanitize sees when cut fields were non-finite before scrub."""
    s = copy.deepcopy(s)
    for cut in s.get("cuts") or []:
        for seg in (cut.get("result") or {}).get("segments") or []:
            if "delta" in seg:
                seg["delta"] = float("nan")
            if "base" in seg:
                seg["base"] = float("nan")
            if "cur" in seg:
                seg["cur"] = float("nan")
    return s


def _assert_blocked_exit_and_no_normal_conclusion(rc, payload, out: Path):
    assert rc == 1, (rc, payload)
    assert payload and payload.get("blocked") is True
    en = (out / "report.en.md").read_text(encoding="utf-8")
    zh = (out / "report.zh.md").read_text(encoding="utf-8")
    # Existing blocked voice: interception, not a delivered finding.
    assert "no number" in en.lower() and "finding" in en.lower()
    assert "没有一个数" in zh and "发现" in zh
    # No normal conclusion voice.
    for bad in ("was up", "was down", "主因", "main cause", "Of the net change"):
        assert bad not in en and bad not in zh, bad


def _assert_charts_do_not_forge_missing_values(out: Path):
    """When the cut table shows —, charts must not paint +0.00 or keep forged group/waterfall amounts."""
    en = (out / "report.en.md").read_text(encoding="utf-8")
    # Table side already uses em dash for scrubbed cells.
    assert re.search(r"\|\s*—\s*\|\s*—\s*\|\s*—\s*\|", en), en
    charts_dir = out / "charts"
    if not charts_dir.is_dir():
        return
    # Either no cut/waterfall/daily SVGs, or none of them show the misleading labels.
    forbid = ("+0.00", "+455", "+245", "+65%", "+35%")
    for path in charts_dir.glob("*.svg"):
        if not any(path.name.startswith(p) for p in ("cut", "waterfall", "daily")):
            continue
        text = path.read_text(encoding="utf-8")
        for bad in forbid:
            assert bad not in text, (path.name, bad)


def test_new_route_blocked_after_scrub_report_no_typeerror(tmp_path):
    """Positive write path: scrub → blocked=True → write_run_outputs must not TypeError."""
    root = _write_ws(tmp_path / "ws", new_route=True)
    # Omit base in config (same as CLI without --base → yoy). Blocking comes from scrub, not from omit alone.
    s = run(root, {"metric": "amount", "current": list(CUR)}, write=False)
    assert s.get("config", {}).get("base", "yoy") in (None, "yoy") or "base" not in (s.get("config") or {})
    s = _plant_nonfinite_deltas(s)
    out = tmp_path / "blocked-out"
    # Must not raise TypeError: bad operand type for abs(): 'NoneType'
    write_run_outputs(Workspace(root), s, out)
    assert s["blocked"] is True
    assert (out / "report.en.md").exists()
    assert (out / "report.en.html").exists()
    en = (out / "report.en.md").read_text(encoding="utf-8")
    zh = (out / "report.zh.md").read_text(encoding="utf-8")
    assert "no number" in en.lower() and "finding" in en.lower()
    assert "没有一个数" in zh and "发现" in zh
    for bad in ("was up", "was down", "Of the net change", "主因"):
        assert bad not in en and bad not in zh, bad
    rec = json.loads((out / "record.json").read_text(encoding="utf-8"))
    assert rec["blocked"] is True


def test_new_route_blocked_after_scrub_charts_match_missing_table(tmp_path):
    """Positive charts: blocked + scrubbed None must not draw +0.00 bars or forged waterfall amounts."""
    root = _write_ws(tmp_path / "ws", new_route=True)
    s = run(root, {"metric": "amount", "current": list(CUR)}, write=False)
    s = _plant_nonfinite_deltas(s)
    out = tmp_path / "blocked-charts"
    write_run_outputs(Workspace(root), s, out)
    assert s["blocked"] is True
    _assert_charts_do_not_forge_missing_values(out)


def test_new_route_without_base_blocked_cli_exit(tmp_path, capsys, monkeypatch):
    """Positive CLI: without --base, when write plants scrub→blocked, exit is blocked not success."""
    root = _write_ws(tmp_path / "ws", new_route=True)
    import aib.run as runmod

    real_write = runmod.write_run_outputs

    def _write_blocking(ws, s, out_dir):
        planted = _plant_nonfinite_deltas(s)
        # Keep the same object identity the caller holds.
        s.clear()
        s.update(planted)
        return real_write(ws, s, out_dir)

    monkeypatch.setattr(runmod, "write_run_outputs", _write_blocking)
    out = tmp_path / "cli-nobase"
    rc, payload, err = _invoke(
        capsys, "run", "--workspace", str(root), "--metric", "amount",
        "--current", CUR[0], CUR[1], "--out", str(out),
    )
    assert "TypeError" not in (err or "")
    _assert_blocked_exit_and_no_normal_conclusion(rc, payload, out)
    _assert_charts_do_not_forge_missing_values(out)


def test_new_route_with_base_still_delivers(tmp_path, capsys):
    """Negative: with --base, normal delivery (not blocked) and a real conclusion line."""
    root = _write_ws(tmp_path / "ws", new_route=True)
    out = tmp_path / "ok"
    rc, payload, err = _invoke(
        capsys, "run", "--workspace", str(root), "--metric", "amount",
        "--current", CUR[0], CUR[1], "--base", BASE[0], BASE[1], "--out", str(out),
    )
    assert rc == 0, err
    assert payload and payload.get("blocked") is False
    en = (out / "report.en.md").read_text(encoding="utf-8")
    assert "was up" in en or "was down" in en or "flat" in en.lower()
    rec = json.loads((out / "record.json").read_text(encoding="utf-8"))
    assert rec["qualify"]["total_base"] == 511.0
    assert rec["qualify"]["total_cur"] == 700.0
    # Charts for a healthy run still carry real movement labels.
    cut = (out / "charts" / "cut1.en.svg").read_text(encoding="utf-8")
    assert "+0.00" not in cut
    assert any(tok in cut for tok in ("+175", "+14", "+168", "+7", "%"))


def test_old_workspace_with_base_unchanged(tmp_path, capsys):
    """Neutral: old workspace (no new_route) with --base still exits 0 and writes a report."""
    root = _write_ws(tmp_path / "ws", new_route=False)
    assert not (root / "new_route.json").exists()
    out = tmp_path / "old"
    rc, payload, err = _invoke(
        capsys, "run", "--workspace", str(root), "--metric", "amount",
        "--current", CUR[0], CUR[1], "--base", BASE[0], BASE[1], "--out", str(out),
    )
    assert rc == 0, err
    assert payload and payload.get("blocked") is False
    assert (out / "report.en.md").exists()
    rec = json.loads((out / "record.json").read_text(encoding="utf-8"))
    # Old route does not attach new-route source labels.
    assert "sources_used" not in rec
