"""Knowledge panel: card_approval is shown as stored when it has a value, and nothing is written when it has none.
The page never words an approval verdict of its own."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from aib import netpage
from aib.workspace import Workspace

NETPAGE = Path(__file__).resolve().parent.parent / "skills" / "analyst-in-a-box" / "scripts" / "aib" / "netpage.py"

VERDICT_PHRASES = {
    "en": ["direction approved", "not approved", "approved yet"],
    "zh": ["已确认方向", "尚未确认方向", "未确认"],
}


def _dump(path: Path, obj) -> None:
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _workspace(tmp_path: Path, lang: str, approval=None, *, with_approval: bool = True) -> Workspace:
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
    if with_approval:
        model["card_approval"] = approval
    _dump(root / "model.yaml", model)
    _dump(root / "rules.yaml", {"params": {}, "tables": []})
    _dump(root / "world.yaml", {"findings": [{"id": "f1", "claim": "c", "status": "held"}]})
    return Workspace(root)


def _visible(html: str) -> str:
    """The page's own words: the stored text (the <pre> blocks) is left out, because a stored value may contain any words."""
    html = re.sub(r'<pre class="kn-pre">.*?</pre>', " ", html, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


def _assert_no_verdict(html: str, lang: str) -> None:
    text = _visible(html).lower()
    for phrase in VERDICT_PHRASES[lang]:
        assert phrase.lower() not in text, phrase


# ----- should trigger -----

def test_no_card_approval_page_writes_no_verdict_en(tmp_path):
    ws = _workspace(tmp_path, "en", with_approval=False)
    html = netpage.knowledge_panel_html(ws, "en")
    assert html
    _assert_no_verdict(html, "en")


def test_no_card_approval_page_writes_no_verdict_zh(tmp_path):
    ws = _workspace(tmp_path, "zh", with_approval=False)
    html = netpage.knowledge_panel_html(ws, "zh")
    assert html
    _assert_no_verdict(html, "zh")


def test_empty_card_approval_values_write_no_verdict(tmp_path):
    for empty in (None, {}, ""):
        sub = tmp_path / f"v{abs(hash(repr(empty)))}"
        sub.mkdir()
        ws = _workspace(sub, "en", empty)
        html = netpage.knowledge_panel_html(ws, "en")
        _assert_no_verdict(html, "en")
        assert "Direction approval" not in html


def test_no_card_approval_writes_no_approval_heading(tmp_path):
    for lang, heading in (("en", "Direction approval"), ("zh", "方向确认")):
        sub = tmp_path / lang
        sub.mkdir()
        ws = _workspace(sub, lang, with_approval=False)
        assert heading not in netpage.knowledge_panel_html(ws, lang)


def test_approval_with_value_is_shown_as_stored(tmp_path):
    stored = {"card": "approve_direction", "approved_at": "2026-12-01T10:00:00", "card_hash": "h-0a1b2c", "by": "jerry"}
    ws = _workspace(tmp_path, "en", stored)
    html = netpage.knowledge_panel_html(ws, "en")
    for value in ("approve_direction", "2026-12-01T10:00:00", "h-0a1b2c", "jerry"):
        assert value in html, value
    _assert_no_verdict(html, "en")


def test_approval_without_approved_at_is_not_called_unapproved(tmp_path):
    ws = _workspace(tmp_path, "en", {"card": "approve_direction", "note": "kept as written"})
    html = netpage.knowledge_panel_html(ws, "en")
    assert "kept as written" in html
    _assert_no_verdict(html, "en")


def test_approval_zh_page_shows_stored_value_without_own_wording(tmp_path):
    ws = _workspace(tmp_path, "zh", {"card": "approve_direction", "approved_at": "2026-12-01T10:00:00", "card_hash": "h-9z"})
    html = netpage.knowledge_panel_html(ws, "zh")
    assert "h-9z" in html and "2026-12-01T10:00:00" in html
    _assert_no_verdict(html, "zh")


def test_netpage_source_does_not_hold_approval_verdict_wording():
    src = NETPAGE.read_text(encoding="utf-8")
    assert "not_approved" not in src
    assert "approved_at" not in src
    for phrase in ("尚未确认方向", "已确认方向", "direction approved", "direction not approved"):
        assert phrase not in src, phrase


# ----- should not trigger -----

def test_status_counts_still_shown_with_and_without_approval(tmp_path):
    for i, with_approval in enumerate((True, False)):
        sub = tmp_path / str(i)
        sub.mkdir()
        ws = _workspace(sub, "en", {"card": "approve_direction"}, with_approval=with_approval)
        html = netpage.knowledge_panel_html(ws, "en")
        assert 'data-status="held"' in html and 'data-count="1"' in html


def test_unexplored_workspace_still_has_no_panel(tmp_path):
    ws = _workspace(tmp_path, "en", {"card": "approve_direction"})
    m = yaml.safe_load((ws.root / "model.yaml").read_text(encoding="utf-8"))
    m.pop("exploration")
    _dump(ws.root / "model.yaml", m)
    assert netpage.knowledge_panel_html(Workspace(ws.root), "en") == ""
