"""Knowledge panel lists every column on offer as stored; it does not pick one for the reader."""

from __future__ import annotations

from pathlib import Path

import yaml

from aib import netpage
from aib.workspace import Workspace


def _dump(path: Path, obj) -> None:
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _workspace(tmp_path: Path, fields) -> Workspace:
    root = tmp_path / "ws"
    root.mkdir()
    _dump(root / "project.yaml", {"name": "alpha", "language": "en", "sources": {}})
    model = {
        "north_star": "n1",
        "measures": {"m1": {"source": "t1", "agg": "count", "date": "d1", "dimensions": []}},
        "metrics": {"n1": {"label": "N1", "measure": "m1", "unit": "count"}},
        "dimensions": {},
        "identities": [],
        "priorities": {},
        "exploration": {"stage": "E1"},
    }
    if fields is not None:
        model["dimension_fields"] = fields
    _dump(root / "model.yaml", model)
    _dump(root / "rules.yaml", {"params": {}, "tables": []})
    _dump(root / "world.yaml", {})
    return Workspace(root)


def _panel(tmp_path: Path, fields) -> str:
    return netpage.knowledge_panel_html(_workspace(tmp_path, fields), "en")


# ----- should trigger -----

def test_every_column_on_offer_is_listed(tmp_path):
    html = _panel(tmp_path, {"col_a": {"note": "first"}, "col_b": {"note": "second"}, "col_c": {"note": "third"}})
    assert "Columns on offer" in html
    section = html.split("Columns on offer", 1)[1].split("</details>", 1)[0]
    for name in ("col_a", "col_b", "col_c"):
        assert name in section, name


def test_a_column_named_route_is_not_picked_ahead_of_the_others(tmp_path):
    html = _panel(tmp_path, {"col_a": {"note": "first"}, "route": {"note": "second"}, "col_c": {"note": "third"}})
    for name in ("col_a", "route", "col_c"):
        assert name in html, name
    assert "column: route" not in html
    assert "column: col_a" not in html


def test_a_route_hint_flag_does_not_pick_a_column(tmp_path):
    html = _panel(tmp_path, {"col_a": {"route_hint": True}, "col_b": {"note": "plain"}})
    assert "col_a" in html and "col_b" in html
    assert "column: col_a" not in html
    assert "column: col_b" not in html


def test_no_fields_recorded_picks_nothing(tmp_path):
    html = _panel(tmp_path, None)
    assert "column: null" not in html
    assert "column: None" not in html


def test_netpage_source_has_no_route_picking_loop():
    text = (Path(netpage.__file__)).read_text(encoding="utf-8")
    assert "route_col" not in text
    assert "route_hint" not in text


# ----- should not trigger -----

def test_panel_still_renders_other_sections_with_columns_listed(tmp_path):
    html = _panel(tmp_path, {"col_a": {"note": "first"}})
    assert 'id="knowledge"' in html
    assert "kn-status-counts" in html
