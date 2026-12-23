"""Knowledge page: a record whose source is empty is shown empty, as stored. The page invents no kind, no name, no quote, and does not fail."""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from aib import netpage
from aib.workspace import Workspace

INVENTED = ["inferred", "team_log", "unknown", "n/a", "ai ", "guess", "default", "未知", "推断"]


def _dump(path: Path, obj) -> None:
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _workspace(tmp_path: Path, world: dict, *, lang: str = "en", metric_extra: dict | None = None) -> Workspace:
    root = tmp_path / "ws"
    root.mkdir()
    _dump(root / "project.yaml", {"name": "alpha", "language": lang, "sources": {}})
    metric = {"label": "N1", "measure": "m1", "unit": "count"}
    metric.update(metric_extra or {})
    _dump(root / "model.yaml", {
        "north_star": "n1",
        "measures": {"m1": {"source": "t1", "agg": "count", "date": "d1", "dimensions": []}},
        "metrics": {"n1": metric},
        "dimensions": {},
        "identities": [],
        "priorities": {},
        "exploration": {"stage": "E1"},
    })
    _dump(root / "rules.yaml", {"params": {}, "tables": []})
    _dump(root / "world.yaml", world)
    return Workspace(root)


def _embedded(html: str) -> dict:
    m = re.search(r'<script type="application/json" id="aib-data">(.*?)</script>', html, re.S)
    assert m, "embedded graph data missing"
    return json.loads(m.group(1))


def _node(data: dict, node_id: str, view: str = "world") -> dict:
    nodes = {n["id"]: n for n in data["views"][view]["nodes"]}
    assert node_id in nodes, sorted(nodes)
    return nodes[node_id]


EMPTY_SOURCES = {
    "source_missing": None,
    "source_empty_dict": {},
    "source_empty_strings": {"kind": "", "ref": "", "quote": ""},
    "source_nulls": {"kind": None, "ref": None, "quote": None},
}


def _entity(source_key: str) -> dict:
    rec = {"id": "e_a", "label": "Alpha", "status": "held"}
    src = EMPTY_SOURCES[source_key]
    if source_key != "source_missing":
        rec["source"] = src
    return rec


# ----- should trigger -----

def test_empty_source_renders_without_error_and_shows_nothing_invented(tmp_path):
    for key in EMPTY_SOURCES:
        sub = tmp_path / key
        sub.mkdir()
        ws = _workspace(sub, {"entities": [_entity(key)]})
        page = netpage.render(ws, "en")
        node = _node(_embedded(page), "entity:e_a")
        assert node["source_raw"] == "", key
        assert node["quote"] == "", key
        assert node["status_raw"] == "held", key
        for s in node["sources"]:
            assert s["kind"] == "" and s["kind_text"] == "" and s["name"] == "" and s["quote"] == "", (key, s)
        dumped = json.dumps(node, ensure_ascii=False).lower()
        for word in INVENTED:
            assert word not in dumped, (key, word)


def test_empty_source_zh_page_renders_without_error(tmp_path):
    for key in EMPTY_SOURCES:
        sub = tmp_path / key
        sub.mkdir()
        ws = _workspace(sub, {"entities": [_entity(key)]}, lang="zh")
        node = _node(_embedded(netpage.render(ws, "zh")), "entity:e_a")
        assert node["source_raw"] == "" and node["quote"] == "", key


def test_empty_source_knowledge_panel_and_structure_layer_do_not_fail(tmp_path):
    for key in EMPTY_SOURCES:
        sub = tmp_path / key
        sub.mkdir()
        ws = _workspace(sub, {"entities": [_entity(key)], "findings": [{"id": "f1", "claim": "c", "source": EMPTY_SOURCES[key], "status": "held"}]})
        assert netpage.knowledge_panel_html(ws, "en")
        assert netpage.structure_html(ws, "en")


def test_metric_with_empty_source_shows_dash_and_no_kind_in_structure_table(tmp_path):
    ws = _workspace(tmp_path, {}, metric_extra={"source": {"kind": "", "quote": ""}, "status": "held"})
    node = _node(_embedded(netpage.render(ws, "en")), "metric:n1", "tree")
    assert node["source_raw"] == "" and node["quote"] == ""
    html = netpage.structure_html(ws, "en")
    row = re.search(r"<code>n1</code>.*?</tr>", html, re.S)
    assert row, "metric row missing in structure layer"
    cells = re.findall(r"<td[^>]*>(.*?)</td>", row.group(0), re.S)
    assert cells[-2].strip() == "—"
    assert cells[-1].strip() == "held"


# ----- should not trigger -----

def test_filled_source_is_still_shown_as_stored(tmp_path):
    ws = _workspace(tmp_path, {"entities": [{"id": "e_a", "label": "Alpha", "source": {"kind": "team_log", "ref": "log-1", "quote": "q"}, "status": "held"}]})
    node = _node(_embedded(netpage.render(ws, "en")), "entity:e_a")
    assert node["source_raw"] == "team_log" and node["quote"] == "q"
    assert node["sources"][0]["name"] == "log-1"
