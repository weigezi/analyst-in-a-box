"""A stock main with a combination landing must not keep the spread stop sentence.

The stored cut can still say spread_or_noise. The three-line summary and the
breakdown body are what a reader sees, and those must not tell them the
analysis stopped for lack of a single point once a main combination is named.
A cut that really is only spread still says so.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import c4support as c4  # noqa: E402

from aib import report
from aib.reportpage import Nums, _three_lines, render as render_page
from aib.workspace import Workspace

SPREAD_ZH = "这一刀切下去变化分散在各组，没有单点，停在这一层。"
SPREAD_EN = "This cut spreads the change across groups; no single point, so the analysis stops here."


def _rows(cells: list[dict], copies: int = 20) -> pd.DataFrame:
    """Repeat each cell so the top group clears the minimum size, totals unchanged."""
    rows = []
    for cell in cells:
        dims = {k: v for k, v in cell.items() if k not in ("amount_base", "amount_cur")}
        for _ in range(copies):
            rows.append({**dims, "order_date": "2026-09-03", "amount": cell["amount_base"] / copies})
            rows.append({**dims, "order_date": "2026-10-03", "amount": cell["amount_cur"] / copies})
    return pd.DataFrame(rows)


def _exit_cells() -> list[dict]:
    return [
        {"region": "focus", "channel": "ca", "amount_base": 38, "amount_cur": 98},
        {"region": "focus", "channel": "cb", "amount_base": 32, "amount_cur": 52},
        {"region": "peer", "channel": "cb", "amount_base": 200, "amount_cur": 260},
        {"region": "peer2", "channel": "cb", "amount_base": 200, "amount_cur": 270},
        {"region": "gone1", "channel": "cb", "amount_base": 30, "amount_cur": 0},
        {"region": "gone2", "channel": "cb", "amount_base": 20, "amount_cur": 0},
    ]


def _surfaces(root, rec) -> dict:
    ws = Workspace(root)
    out = {}
    for lang, heading, sentence in (
        ("zh", "拆解", SPREAD_ZH),
        ("en", "Breakdown", SPREAD_EN),
    ):
        lines = _three_lines(ws, rec, lang, Nums(lang=lang, state=rec))
        three = "\n".join(lines["where"] + lines["clues"])
        body = c4.section(report.render(ws, rec, lang=lang), heading)
        page = render_page(ws, rec, lang)
        out[lang] = {"three": three, "body": body, "page": page, "sentence": sentence}
    return out


def test_named_stock_combination_omits_the_spread_stop_sentence(tmp_path):
    """Exit mass confirms a main and a combination; the spread stop sentence must go.

    The cut decision stays spread_or_noise. The HTML three-line summary and the
    breakdown body must not still say the analysis stopped because the change
    was spread.
    """
    root = c4.write_ws(tmp_path / "ws", _rows(_exit_cells()))
    rec = c4.run_at(root, max_depth=1, dimensions=["region", "channel"])
    cut = rec["cuts"][0]
    assert cut["decision"]["then"]["reason"] == "spread_or_noise"
    assert (rec.get("narrative") or {}).get("main")
    assert (rec.get("narrative") or {}).get("structural_groups")
    surfaces = _surfaces(root, rec)
    assert "来自主因" in surfaces["zh"]["three"]
    assert "From the main cause" in surfaces["en"]["three"]
    for lang in ("zh", "en"):
        sentence = surfaces[lang]["sentence"]
        assert sentence not in surfaces[lang]["three"]
        assert sentence not in surfaces[lang]["body"]
        assert sentence not in surfaces[lang]["page"]


def test_plain_spread_still_says_the_cut_stopped(tmp_path):
    """No exit mass and no named combination: the spread stop sentence stays."""
    cells = [
        {"region": "a", "channel": "ca", "amount_base": 100, "amount_cur": 110},
        {"region": "b", "channel": "cb", "amount_base": 100, "amount_cur": 112},
        {"region": "c", "channel": "ca", "amount_base": 100, "amount_cur": 108},
        {"region": "d", "channel": "cb", "amount_base": 100, "amount_cur": 111},
    ]
    root = c4.write_ws(tmp_path / "ws", _rows(cells, copies=40))
    rec = c4.run_at(root, max_depth=1, dimensions=["region", "channel"])
    assert rec["cuts"][0]["decision"]["then"]["reason"] == "spread_or_noise"
    assert not (rec.get("narrative") or {}).get("structural_groups")
    surfaces = _surfaces(root, rec)
    for lang in ("zh", "en"):
        sentence = surfaces[lang]["sentence"]
        assert sentence in surfaces[lang]["body"]
        assert sentence in surfaces[lang]["page"]
