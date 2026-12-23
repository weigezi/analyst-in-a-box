"""Integration fix: aib note --from reads its own file and never depends on reportpage."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from aib import cli

CLI_PY = Path(__file__).resolve().parent.parent / "skills" / "analyst-in-a-box" / "scripts" / "aib" / "cli.py"


def test_cli_does_not_call_deleted_reportpage_resolve():
    src = CLI_PY.read_text(encoding="utf-8")
    assert "reportpage.resolve" not in src
    assert "reportpage._MISSING" not in src


def test_note_from_run_dir_resolves_paths_and_appends_verbatim(tmp_path, capsys):
    ws = tmp_path / "ws"
    ws.mkdir()
    run_dir = tmp_path / "run1"
    run_dir.mkdir()
    (run_dir / "record.json").write_text(
        json.dumps({"headline": {"delta": 120.5}, "rows": [{"key": "North", "val": 80.0}]}),
        encoding="utf-8",
    )
    note_f = tmp_path / "note.json"
    note_f.write_text(
        json.dumps({
            "findings": [
                {
                    "id": "f1",
                    "observation": "North up 80.0 out of 120.5",
                    "numbers": {"total": "headline.delta", "north": "rows.0.val", "absent": "headline.missing"},
                    "extra_keep": "verbatim",
                }
            ]
        }),
        encoding="utf-8",
    )

    rc = cli.main(["note", "--workspace", str(ws), "--from", str(run_dir), "--file", str(note_f)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert out["stored"] == 1
    assert out["missing_paths"] == [{"index": 0, "key": "absent", "path": "headline.missing"}]

    world = yaml.safe_load((ws / "world.yaml").read_text(encoding="utf-8"))
    assert len(world["findings"]) == 1
    assert world["findings"][0]["id"] == "f1"
    assert world["findings"][0]["extra_keep"] == "verbatim"


def test_note_from_direct_json_file_appends_verbatim(tmp_path, capsys):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "world.yaml").write_text(yaml.safe_dump({"findings": [{"id": "old"}]}), encoding="utf-8")
    calc_out = tmp_path / "calc_out.json"
    calc_out.write_text(json.dumps({"总变化量": 50.0, "closed": True}), encoding="utf-8")
    note_f = tmp_path / "note2.json"
    note_f.write_text(
        json.dumps({
            "findings": [
                {"id": "f2", "observation": "Total +50.0", "numbers": {"delta": "总变化量"}}
            ]
        }),
        encoding="utf-8",
    )

    rc = cli.main(["note", "--workspace", str(ws), "--from", str(calc_out), "--file", str(note_f)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert out["missing_paths"] == []

    world = yaml.safe_load((ws / "world.yaml").read_text(encoding="utf-8"))
    assert [x["id"] for x in world["findings"]] == ["old", "f2"]
