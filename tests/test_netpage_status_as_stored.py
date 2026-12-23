"""Knowledge page and its structure layer: metric nodes, view counts and tables show status and source as stored."""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from aib import netpage
from aib.workspace import Workspace

TEMPLATES = Path(__file__).resolve().parent.parent / "skills" / "analyst-in-a-box" / "templates" / "network"


def _dump(path: Path, obj) -> None:
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _workspace(tmp_path: Path, *, metrics: dict | None = None, priorities: dict | None = None, world: dict | None = None) -> Workspace:
    root = tmp_path / "ws"
    root.mkdir()
    _dump(root / "project.yaml", {"name": "alpha", "language": "en", "sources": {}})
    _dump(root / "model.yaml", {
        "north_star": "n1",
        "measures": {"m1": {"source": "t1", "agg": "count", "date": "d1", "dimensions": []}},
        "metrics": metrics or {"n1": {"label": "N1", "measure": "m1", "unit": "count"}},
        "dimensions": {},
        "identities": [],
        "priorities": priorities or {},
        "exploration": {"stage": "E1"},
    })
    _dump(root / "rules.yaml", {"params": {}, "tables": []})
    _dump(root / "world.yaml", world or {})
    return Workspace(root)


def _embedded(html: str) -> dict:
    m = re.search(r'<script type="application/json" id="aib-data">(.*?)<\/script>', html, re.S)
    assert m, "embedded graph data missing"
    return json.loads(m.group(1))


# ----- should trigger -----

def test_metric_node_carries_source_and_status_as_stored(tmp_path):
    ws = _workspace(tmp_path, metrics={"n1": {
        "label": "N1", "measure": "m1", "unit": "count",
        "source": {"kind": "team_log", "quote": "line 3"}, "status": "Held",
    }})
    node = next(n for n in netpage.build_data(ws, "en")["views"]["tree"]["nodes"] if n["id"] == "metric:n1")
    assert node["source_raw"] == "team_log"
    assert node["status_raw"] == "Held"
    assert node["status_missing"] is False
    assert node["quote"] == "line 3"


def test_metric_without_status_is_flagged_missing_not_filled(tmp_path):
    ws = _workspace(tmp_path)
    node = next(n for n in netpage.build_data(ws, "en")["views"]["tree"]["nodes"] if n["id"] == "metric:n1")
    assert node["status_missing"] is True
    assert node["status_raw"] == ""
    assert node["source_raw"] == ""


def test_view_counts_group_by_stored_status_string(tmp_path):
    ws = _workspace(tmp_path, world={
        "entities": [
            {"id": "e1", "label": "A", "source": {"kind": "team_log"}, "status": "held"},
            {"id": "e2", "label": "B", "source": {"kind": "team_log"}, "status": "Held"},
            {"id": "e3", "label": "C", "source": {"kind": "team_log"}, "status": "Held"},
            {"id": "e4", "label": "D", "source": {"kind": "team_log"}},
        ],
    })
    view = netpage.build_data(ws, "en")["views"]["world"]
    assert view["counts"] == {"held": 1, "Held": 2}
    assert view["status_missing"] == 1


def test_structure_layer_lists_world_status_groups_as_stored(tmp_path):
    ws = _workspace(tmp_path, world={
        "entities": [
            {"id": "e1", "label": "A", "source": {"kind": "team_log"}, "status": "held"},
            {"id": "e2", "label": "B", "source": {"kind": "team_log"}, "status": "Held"},
        ],
    })
    html = netpage.structure_html(ws, "en")
    assert "held: 1" in html
    assert "Held: 1" in html
    assert 'class="tier' not in html
    assert "Outside candidates" not in html


def test_structure_layer_cut_order_tile_uses_stored_status(tmp_path):
    ws = _workspace(tmp_path, priorities={
        "n1": {"order": [], "status": "Settled"},
        "n2": {"order": [], "status": "settled"},
        "n3": {"order": []},
    })
    html = netpage.structure_html(ws, "en")
    assert "Settled: 1" in html
    assert "settled: 1" in html
    assert "not filled in: 1" in html


def test_page_has_no_trust_legend_or_inference_toggle(tmp_path):
    ws = _workspace(tmp_path)
    page = netpage.render(ws, "en")
    assert 'id="legend"' not in page
    assert 'id="hide-inference"' not in page
    assert 'id="p-banner"' not in page
    assert "AI inference" not in page


def test_page_script_does_not_read_a_tier_field():
    js = (TEMPLATES / "network.js").read_text(encoding="utf-8")
    assert "tier" not in js
    assert "badge_" not in js
    assert "banner_" not in js


# ----- should not trigger -----

def test_detail_panel_still_shows_status_section_and_counts_line(tmp_path):
    ws = _workspace(tmp_path, world={
        "entities": [{"id": "e1", "label": "A", "source": {"kind": "team_log"}, "status": "held"}],
    })
    page = netpage.render(ws, "en")
    js = (TEMPLATES / "network.js").read_text(encoding="utf-8")
    assert "d.status_raw" in js and "status_missing" in js
    assert 'id="counts"' in page and 'id="panel"' in page
    assert _embedded(page)["views"]["world"]["counts"] == {"held": 1}
