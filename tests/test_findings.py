"""Knowledge panel smoke check kept after card 18 removed findings intercept tests."""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
import c4support as c4  # noqa: E402

from aib import netpage
from aib.workspace import Workspace


def _frame():
    return c4.pair([
        {"region": "north", "payment_method": "ZZPAY", "amount_base": 10, "amount_cur": 80},
        {"region": "south", "payment_method": "card", "amount_base": 10, "amount_cur": 10},
    ])


def _explored(tmp, **kw):
    return c4.write_ws(
        tmp / "ws",
        _frame(),
        families={
            "geography": {"columns": ["region"], "use": "drill"},
            "other": {"columns": ["payment_method"], "use": "filter_only"},
        },
        explored=True,
        **kw,
    )


def test_knowledge_panel_card_first_for_explored_workspace(tmp_path):
    root = _explored(tmp_path)
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model["process"] = {"key": ["order_id"]}
    model["must_answer"] = {"key": {"answer": "unique"}}
    model["profile"] = {"columns": 3}
    (root / "model.yaml").write_text(yaml.safe_dump(model), encoding="utf-8")
    html = netpage.render(Workspace(root), "en")
    assert 'id="knowledge"' in html
    assert "Hypothesis card" in html or "Must answer" in html
    assert "Shape appendix" in html
