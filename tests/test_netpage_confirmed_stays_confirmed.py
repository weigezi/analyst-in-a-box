"""With tier_of gone, an entry whose own status is confirmed shows as confirmed and is never listed as to-confirm."""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from aib import netpage
from aib.workspace import Workspace


def _dump(path: Path, obj) -> None:
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _workspace(tmp_path: Path, world: dict) -> Workspace:
    root = tmp_path / "ws"
    root.mkdir(parents=True)
    _dump(root / "project.yaml", {"name": "alpha", "language": "en", "sources": {}})
    _dump(root / "model.yaml", {
        "north_star": "n1",
        "measures": {"m1": {"source": "t1", "agg": "count", "date": "d1", "dimensions": []}},
        "metrics": {"n1": {"label": "N1", "measure": "m1", "unit": "count"}},
        "dimensions": {}, "identities": [], "priorities": {}, "exploration": {"stage": "E1"},
    })
    _dump(root / "rules.yaml", {"params": {}, "tables": []})
    _dump(root / "world.yaml", world)
    return Workspace(root)


def _world() -> dict:
    return {
        "findings": [
            {"id": "f1", "observation": "one", "source": {"kind": "inferred"}, "status": "confirmed"},
            {"id": "f2", "observation": "two", "source": {"kind": "document"}, "status": "confirmed"},
            {"id": "f3", "observation": "three", "source": {"kind": "user", "quote": "q"}, "status": "proposed"},
        ],
    }


def test_confirmed_entries_are_counted_as_confirmed_on_the_knowledge_panel(tmp_path):
    html = netpage.knowledge_panel_html(_workspace(tmp_path, _world()), "en")
    assert re.search(r'data-status="confirmed"[^>]*data-count="2"', html)
    assert re.search(r'data-status="proposed"[^>]*data-count="1"', html)


def test_knowledge_panel_has_no_to_confirm_list(tmp_path):
    for lang in ("en", "zh"):
        html = netpage.knowledge_panel_html(_workspace(tmp_path / lang, _world()), lang)
        assert "To confirm" not in html
        assert "待确认" not in html


def test_confirmed_node_shows_confirmed_not_a_to_confirm_label(tmp_path):
    ws = _workspace(tmp_path, _world())
    page = netpage.render(ws, "en")
    m = re.search(r'<script type="application/json" id="aib-data">(.*?)<\/script>', page, re.S)
    nodes = {n["id"]: n for n in json.loads(m.group(1))["views"]["world"]["nodes"]}
    for fid in ("finding:f1", "finding:f2"):
        assert nodes[fid]["status_raw"] == "confirmed", fid
        assert "to confirm" not in json.dumps(nodes[fid], ensure_ascii=False).lower()
