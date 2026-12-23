"""Card 2: demo/store/answer_key.py marks retired larger_effect expectations as not_verified (never passed)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_answer_key():
    spec = importlib.util.spec_from_file_location("demo_store_answer_key", REPO_ROOT / "demo" / "store" / "answer_key.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_answer_key_top_level_larger_effect_is_not_verified_never_passed():
    ak = _load_answer_key()
    # Even if a fake state carried larger_effect, script-side larger_effect check is retired -> not_verified (False).
    exp = {"larger_effect": "rate"}
    state = {"blocked": False, "cuts": [{"dimension": "region", "result": {"larger_effect": "rate"}}], "slots": []}
    rows = ak.check(exp, state)
    le_rows = [(desc, ok) for desc, ok in rows if "effect is larger" in desc]
    assert len(le_rows) == 1
    desc, ok = le_rows[0]
    assert ok is False
    assert "not_verified" in desc


def test_answer_key_per_cut_larger_effect_is_not_verified_never_passed():
    ak = _load_answer_key()
    exp = {"cuts": {"region": {"top1": "north", "larger_effect": "structure"}}}
    state = {
        "blocked": False,
        "cuts": [{"dimension": "region", "result": {"top1_key": "north", "larger_effect": "structure"}}],
        "slots": [],
    }
    rows = ak.check(exp, state)
    le_rows = [(desc, ok) for desc, ok in rows if "effect is larger" in desc]
    assert len(le_rows) == 1
    desc, ok = le_rows[0]
    assert ok is False
    assert "not_verified" in desc
    # Not counted in passed total
    nv_rows = [(d, ok) for d, ok in rows if d.startswith("[not_verified]")]
    assert len(nv_rows) == 2 and all(ok is False for _, ok in nv_rows)
    assert sum(1 for _, ok in rows if ok) == len(rows) - 2
