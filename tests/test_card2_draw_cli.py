"""Card 2: aib draw CLI wiring to aib.reportpage.draw (lazy import, verbatim JSON, exit 0/2)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from aib import cli, reportpage


def test_draw_passes_arguments_verbatim_and_exits_0_when_no_problems(tmp_path, capsys, monkeypatch):
    calls = []
    out_dir = tmp_path / "out_reports"

    def fake_draw(workspace: Path, lang: str = "both", out: Path | None = None) -> dict:
        calls.append({"workspace": workspace, "lang": lang, "out": out})
        return {
            "files": [str(out_dir / "report.zh.html"), str(out_dir / "report.en.html")],
            "problems": [],
            "meta": {"source": "fake"},
        }

    monkeypatch.setattr(reportpage, "draw", fake_draw, raising=False)
    rc = cli.main(["draw", "--workspace", str(tmp_path), "--lang", "both", "--out", str(out_dir)])
    cap = capsys.readouterr()
    assert rc == 0
    assert cap.err == ""
    assert calls == [{"workspace": tmp_path, "lang": "both", "out": out_dir}]
    payload = json.loads(cap.out)
    assert payload == {
        "files": [str(out_dir / "report.zh.html"), str(out_dir / "report.en.html")],
        "problems": [],
        "meta": {"source": "fake"},
    }


def test_draw_default_lang_and_none_out(tmp_path, capsys, monkeypatch):
    calls = []

    def fake_draw(workspace: Path, lang: str = "both", out: Path | None = None) -> dict:
        calls.append((workspace, lang, out))
        return {"files": [str(tmp_path / "report.zh.html")], "problems": []}

    monkeypatch.setattr(reportpage, "draw", fake_draw, raising=False)
    rc = cli.main(["draw", "--workspace", str(tmp_path)])
    cap = capsys.readouterr()
    assert rc == 0
    assert calls == [(tmp_path, "both", None)]
    assert json.loads(cap.out)["problems"] == []


def test_draw_exits_2_when_problems_non_empty(tmp_path, capsys, monkeypatch):
    expected = {
        "files": [],
        "problems": [{"field": "report_blocks.zh.json", "message": "missing file"}],
    }

    def fake_draw(workspace: Path, lang: str = "both", out: Path | None = None) -> dict:
        assert lang == "zh"
        return expected

    monkeypatch.setattr(reportpage, "draw", fake_draw, raising=False)
    rc = cli.main(["draw", "--workspace", str(tmp_path), "--lang", "zh"])
    cap = capsys.readouterr()
    assert rc == 2
    assert cap.err == ""
    assert json.loads(cap.out) == expected


def test_draw_missing_function_exits_2_without_traceback(tmp_path, capsys, monkeypatch):
    monkeypatch.delattr(reportpage, "draw", raising=False)
    rc = cli.main(["draw", "--workspace", str(tmp_path), "--lang", "en"])
    cap = capsys.readouterr()
    assert rc == 2
    assert "Traceback" not in cap.err
    payload = json.loads(cap.out)
    assert payload["files"] == []
    assert isinstance(payload["problems"], list) and len(payload["problems"]) == 1
    assert payload["problems"][0]["field"] == "reportpage.draw"


def test_draw_import_error_exits_2_without_traceback(tmp_path, capsys, monkeypatch):
    monkeypatch.setitem(sys.modules, "aib.reportpage", None)
    rc = cli.main(["draw", "--workspace", str(tmp_path), "--lang", "both"])
    cap = capsys.readouterr()
    assert rc == 2
    assert "Traceback" not in cap.err
    payload = json.loads(cap.out)
    assert payload["files"] == []
    assert payload["problems"][0]["field"] == "reportpage.draw"
