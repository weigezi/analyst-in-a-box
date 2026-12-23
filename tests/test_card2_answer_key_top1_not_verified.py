"""Card 2: demo/store/answer_key.py marks retired top1_key checks as not_verified without KeyError."""

from __future__ import annotations

import importlib.util
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_answer_key():
    spec = importlib.util.spec_from_file_location("demo_store_answer_key_top1", REPO_ROOT / "demo" / "store" / "answer_key.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_answer_key_top_level_top1_is_not_verified_never_passed():
    ak = _load_answer_key()
    exp = {"top1": "north"}
    # Even if a fake state carried top1_key, script-side top1 check is retired -> not_verified (False).
    state = {"blocked": False, "cuts": [{"dimension": "region", "result": {"top1_key": "north"}}], "slots": []}
    rows = ak.check(exp, state)
    t1_rows = [(desc, ok) for desc, ok in rows if "top segment is" in desc]
    assert len(t1_rows) == 1
    desc, ok = t1_rows[0]
    assert ok is False
    assert "not_verified" in desc


def test_answer_key_per_cut_top1_no_keyerror_and_not_verified():
    ak = _load_answer_key()
    exp = {"cuts": {"region": {"top1": "north"}}}
    # Real post-card2 result dict has no top1_key -> must not raise KeyError, must be not_verified (False).
    state = {
        "blocked": False,
        "cuts": [{"dimension": "region", "result": {"segments": [{"key": "north", "delta": 50.0}]}}],
        "slots": [],
    }
    rows = ak.check(exp, state)
    t1_rows = [(desc, ok) for desc, ok in rows if "top segment is" in desc]
    assert len(t1_rows) == 1
    desc, ok = t1_rows[0]
    assert ok is False
    assert "not_verified" in desc
    assert sum(1 for _, ok in rows if ok) == len(rows) - 1
