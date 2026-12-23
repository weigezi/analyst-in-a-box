"""Knowledge page shows record fields as stored; no kind lists, no outside-candidate nodes."""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

from aib import netpage
from aib.workspace import Workspace

ROOT = Path(__file__).resolve().parent.parent
NETPAGE = ROOT / "skills" / "analyst-in-a-box" / "scripts" / "aib" / "netpage.py"
DOCS_GEN = ROOT / "skills" / "analyst-in-a-box" / "scripts" / "aib" / "docs_gen.py"


def _dump(path: Path, obj) -> None:
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _workspace(tmp_path: Path, world: dict, *, lang: str = "en", explored: bool = True) -> Workspace:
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
    }
    if explored:
        model["exploration"] = {"stage": "E1"}
    _dump(root / "model.yaml", model)
    _dump(root / "rules.yaml", {"params": {}, "tables": []})
    _dump(root / "world.yaml", world)
    return Workspace(root)


def _embedded(html: str) -> dict:
    m = re.search(r'<script type="application/json" id="aib-data">(.*?)</script>', html, re.S)
    assert m, "embedded graph data missing"
    return json.loads(m.group(1))


def _node(data: dict, node_id: str) -> dict:
    nodes = {n["id"]: n for n in data["views"]["world"]["nodes"]}
    assert node_id in nodes, sorted(nodes)
    return nodes[node_id]


def _status_groups(html: str) -> dict[str, int]:
    """Read raw status groups from the knowledge panel. Keys are the status strings as stored."""
    block = re.search(r'<div class="kn-status-counts"[^>]*>(.*?)</div>', html, re.S)
    assert block, "knowledge panel has no raw status counts"
    groups: dict[str, int] = {}
    for raw, n in re.findall(r'data-status="([^"]*)"[^>]*data-count="(\d+)"', block.group(1)):
        groups[raw] = int(n)
    for n in re.findall(r'data-status-missing="1"[^>]*data-count="(\d+)"', block.group(1)):
        groups["__missing__"] = int(n)
    return groups


# ----- should trigger: raw fields, no list-based tier -----

def test_inferred_confirmed_shown_as_stored_kind_and_status(tmp_path):
    ws = _workspace(tmp_path, {
        "entities": [],
        "mechanisms": [{
            "id": "m_a",
            "claim": "held as written",
            "source": {"kind": "inferred", "ref": "log-1", "quote": "held as written"},
            "status": "confirmed",
        }],
    })
    page = netpage.render(ws, "en")
    node = _node(_embedded(page), "mechanism:m_a")
    assert node["source_raw"] == "inferred"
    assert node["status_raw"] == "confirmed"
    assert node["quote"] == "held as written"
    src = node["sources"][0]
    assert src["kind"] == "inferred"
    assert src["kind_text"] == "inferred"
    assert src["name"] == "log-1"
    assert src["quote"] == "held as written"
    dumped = json.dumps(node, ensure_ascii=False)
    assert "AI inference" not in dumped
    assert "AI 推断" not in dumped
    assert node.get("tier") != "inference"


def test_inferred_confirmed_zh_page_does_not_relabel_kind(tmp_path):
    ws = _workspace(tmp_path, {
        "mechanisms": [{
            "id": "m_a",
            "claim": {"en": "held as written", "zh": "按原文保留"},
            "source": {"kind": "inferred", "quote": "held as written"},
            "status": "confirmed",
        }],
    }, lang="zh")
    node = _node(_embedded(netpage.render(ws, "zh")), "mechanism:m_a")
    assert node["source_raw"] == "inferred"
    assert node["status_raw"] == "confirmed"
    assert node["sources"][0]["kind_text"] == "inferred"
    assert "AI 推断" not in json.dumps(node["sources"], ensure_ascii=False)


def test_custom_source_kind_team_log_shown_as_stored(tmp_path):
    ws = _workspace(tmp_path, {
        "entities": [{
            "id": "e_a",
            "label": "Alpha",
            "source": {"kind": "team_log", "label": "shift sheet", "quote": "noted on the sheet"},
            "status": "confirmed",
        }],
    })
    node = _node(_embedded(netpage.render(ws, "en")), "entity:e_a")
    assert node["source_raw"] == "team_log"
    assert node["status_raw"] == "confirmed"
    assert node["quote"] == "noted on the sheet"
    assert node["sources"][0]["kind"] == "team_log"
    assert node["sources"][0]["kind_text"] == "team_log"
    assert node["sources"][0]["name"] == "shift sheet"
    dumped = json.dumps(node, ensure_ascii=False)
    assert "to confirm" not in dumped.lower()
    assert "待确认" not in dumped
    assert node.get("tier") != "confirm"


def test_status_strings_stay_separate_groups_in_knowledge_panel(tmp_path):
    ws = _workspace(tmp_path, {
        "findings": [
            {"id": "f1", "observation": "one", "source": {"kind": "team_log"}, "status": "proposed"},
            {"id": "f2", "observation": "two", "source": {"kind": "team_log"}, "status": "Proposed"},
            {"id": "f3", "observation": "three", "source": {"kind": "team_log"}, "status": " proposed "},
        ],
    })
    html = netpage.knowledge_panel_html(ws, "en")
    groups = _status_groups(html)
    assert groups["proposed"] == 1
    assert groups["Proposed"] == 1
    assert groups[" proposed "] == 1
    assert "proposed" in html and "Proposed" in html and " proposed " in html


def test_missing_status_is_its_own_unfilled_group(tmp_path):
    ws = _workspace(tmp_path, {
        "findings": [
            {"id": "f1", "observation": "one", "source": {"kind": "team_log"}},
            {"id": "f2", "observation": "two", "source": {"kind": "team_log"}, "status": "proposed"},
        ],
    })
    groups = _status_groups(netpage.knowledge_panel_html(ws, "en"))
    assert groups["proposed"] == 1
    assert groups["__missing__"] == 1
    assert groups.get("") != 1 or "__missing__" in groups


def test_status_grouping_does_not_strip_or_lower(tmp_path):
    ws = _workspace(tmp_path, {
        "findings": [
            {"id": "f1", "observation": "one", "source": {"kind": "team_log"}, "status": "Held"},
            {"id": "f2", "observation": "two", "source": {"kind": "team_log"}, "status": "held"},
        ],
    })
    groups = _status_groups(netpage.knowledge_panel_html(ws, "en"))
    assert groups["Held"] == 1
    assert groups["held"] == 1


def test_candidates_in_world_yaml_do_not_become_nodes(tmp_path):
    ws = _workspace(tmp_path, {
        "entities": [{
            "id": "e_a", "label": "Alpha",
            "source": {"kind": "team_log"}, "status": "confirmed",
        }],
        "candidates": [{
            "id": "c_a", "dimension": "bucket",
            "source": {"kind": "inferred"}, "status": "proposed",
        }],
    })
    data = netpage.build_data(ws, "en")
    ids = [n["id"] for n in data["views"]["world"]["nodes"]]
    kinds = [n["kind"] for n in data["views"]["world"]["nodes"]]
    assert "entity:e_a" in ids
    assert "candidate:c_a" not in ids
    assert "candidate" not in kinds
    page = netpage.render(ws, "en")
    assert "candidate:c_a" not in page
    assert "Outside candidate" not in page
    assert "Outside candidates" not in page
    assert "网络外候选" not in page


def test_knowledge_panel_has_no_candidates_fold(tmp_path):
    ws = _workspace(tmp_path, {
        "candidates": [{
            "id": "c_a", "dimension": "bucket",
            "source": {"kind": "inferred"}, "status": "proposed",
        }],
        "findings": [{
            "id": "f1", "observation": "one",
            "source": {"kind": "team_log"}, "status": "held",
        }],
    })
    html = netpage.knowledge_panel_html(ws, "en")
    assert "Outside candidates" not in html
    assert "网络外候选" not in html
    assert "c_a" not in html
    zh = netpage.knowledge_panel_html(ws, "zh")
    assert "网络外候选" not in zh
    assert "Outside candidates" not in zh


def test_nodes_carry_raw_display_fields(tmp_path):
    ws = _workspace(tmp_path, {
        "entities": [{
            "id": "e_a", "label": "Alpha",
            "source": {"kind": "team_log", "ref": "sheet-9", "quote": "line 9"},
            "status": "Held",
        }],
    })
    node = _node(netpage.build_data(ws, "en"), "entity:e_a")
    assert node["id"] == "entity:e_a"
    assert node["kind"] == "entity"
    assert node["label"] == "Alpha"
    assert node["source_raw"] == "team_log"
    assert node["status_raw"] == "Held"
    assert node["quote"] == "line 9"


def test_edges_carry_from_to_and_relation(tmp_path):
    ws = _workspace(tmp_path, {
        "entities": [
            {"id": "e_a", "label": "Alpha", "source": {"kind": "team_log"}, "status": "confirmed"},
            {"id": "e_b", "label": "Beta", "source": {"kind": "team_log"}, "status": "confirmed"},
        ],
        "relations": [{
            "id": "r_ab", "subject": "e_a", "predicate": "points_to", "object": "e_b",
            "source": {"kind": "team_log"}, "status": "confirmed",
        }],
    })
    edges = netpage.build_data(ws, "en")["views"]["world"]["edges"]
    edge = next(e for e in edges if e["id"] == "relation:r_ab")
    assert edge["from_id"] == "entity:e_a"
    assert edge["to_id"] == "entity:e_b"
    assert edge["relation"] == "points_to"


def test_docs_gen_py_is_gone():
    assert not DOCS_GEN.exists()


def test_netpage_source_has_no_kind_lists_or_candidate_text():
    text = NETPAGE.read_text(encoding="utf-8")
    for needle in (
        "FACT_KINDS", "INFERENCE_KINDS", "def tier_of", "def weakest",
        "SOURCE_KINDS", "candidate",
    ):
        assert needle not in text, needle


# ----- should not trigger -----

def test_knowledge_html_renders_offline_without_error(tmp_path):
    ws = _workspace(tmp_path, {
        "entities": [{
            "id": "e_a", "label": "Alpha",
            "source": {"kind": "team_log"}, "status": "confirmed",
        }],
    })
    out = tmp_path / "knowledge.html"
    result = netpage.write(ws, out, "en")
    page = out.read_text(encoding="utf-8")
    assert result["page"] == str(out)
    assert page.startswith("<!doctype html>")
    assert 'id="aib-data"' in page
    assert 'id="canvas"' in page
    scripts = re.findall(r"<script[^>]*>", page)
    assert scripts and all("src=" not in s for s in scripts)
    assert not re.search(r"""(?:src|href)\s*=\s*["']?(?:https?:)?//""", page)
    data = _embedded(page)
    assert data["views"]["world"]["nodes"]
    assert data["views"]["tree"]["nodes"]


def test_world_without_candidates_still_draws_entities_and_relations(tmp_path):
    ws = _workspace(tmp_path, {
        "entities": [
            {"id": "e_a", "label": "Alpha", "source": {"kind": "team_log"}, "status": "confirmed"},
            {"id": "e_b", "label": "Beta", "source": {"kind": "team_log"}, "status": "held"},
        ],
        "relations": [{
            "id": "r_ab", "subject": "e_a", "predicate": "points_to", "object": "e_b",
            "source": {"kind": "team_log"}, "status": "confirmed",
        }],
    })
    data = netpage.build_data(ws, "en")
    ids = {n["id"] for n in data["views"]["world"]["nodes"]}
    assert ids == {"entity:e_a", "entity:e_b"}
    assert any(e["id"] == "relation:r_ab" for e in data["views"]["world"]["edges"])
    page = netpage.render(ws, "en")
    assert page.startswith("<!doctype html>")
