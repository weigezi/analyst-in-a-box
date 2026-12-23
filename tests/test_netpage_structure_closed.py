"""The structure layer on the knowledge page starts closed, so the graph is on screen when the page opens.

The graph is what the page is for. With the structure layer open it filled the first screen and pushed
the canvas below the fold, so a card could not be dragged without scrolling first.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from aib import netpage
from aib.workspace import Workspace


def _dump(path: Path, obj) -> None:
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _workspace(tmp_path: Path, lang: str) -> Workspace:
    root = tmp_path / "ws"
    root.mkdir()
    _dump(root / "project.yaml", {"name": "alpha", "language": lang, "sources": {}})
    model = {
        "north_star": "n1",
        "measures": {"m1": {"source": "t1", "agg": "count", "date": "d1", "dimensions": []}},
        "metrics": {"n1": {"label": "N1", "measure": "m1", "unit": "count"}},
        "dimensions": {},
        "identities": [],
        "priorities": {},
        "exploration": {"stage": "E1"},
    }
    _dump(root / "model.yaml", model)
    _dump(root / "rules.yaml", {"params": {}, "tables": []})
    _dump(root / "world.yaml", {})
    return Workspace(root)


def _opening_tag(html: str) -> str:
    m = re.search(r"<details\b[^>]*\bid=\"structure\"[^>]*>", html)
    assert m, "the structure layer is a collapsible <details id=structure>"
    return m.group(0)


def test_structure_layer_starts_closed_in_english(tmp_path):
    html = netpage.structure_html(_workspace(tmp_path, "en"), "en")
    assert not re.search(r"\bopen\b", _opening_tag(html))


def test_structure_layer_starts_closed_in_chinese(tmp_path):
    html = netpage.structure_html(_workspace(tmp_path, "zh"), "zh")
    assert not re.search(r"\bopen\b", _opening_tag(html))


def test_structure_layer_is_still_in_the_page_and_can_be_opened(tmp_path):
    ws = _workspace(tmp_path, "en")
    html = netpage.structure_html(ws, "en")
    assert "<summary>" in html and "st-body" in html
