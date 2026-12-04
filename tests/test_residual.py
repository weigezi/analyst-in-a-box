"""C4.3 residual sets, and the cache the label column must not leak (C4.6)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent))
import c4support as c4  # noqa: E402

from aib.ops.common import REL_TOL
from aib.residual import RESIDUAL_LABEL, RESIDUAL_UNSTABLE_REL, closure_flags, compute
from aib.workspace import Workspace


def _fixtures():
    path = Path(__file__).resolve().parent / "fixtures" / "understanding" / "make_fixtures.py"
    spec = importlib.util.spec_from_file_location("understanding_make_fixtures", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _parity_frame():
    rows = [
        # A: east. east/card is also an outside cell, so it sits in A and in d_standalone.
        ("2026-09-03", "east", "cash", 10),
        ("2026-10-03", "east", "cash", 20),
        ("2026-09-03", "east", "card", 10),
        ("2026-10-03", "east", "card", 10),
        # D: west/card, both periods, so it is not a one-period value.
        ("2026-09-03", "west", "card", 10),
        ("2026-10-03", "west", "card", 60),
        # E
        ("2026-09-03", "west", "cash", 10),
        ("2026-10-03", "west", "cash", 12),
        # B: blank region
        ("2026-09-03", None, "cash", 5),
        ("2026-10-03", None, "cash", 8),
        ("2026-09-04", "", "cash", 1),
        ("2026-10-04", "", "cash", 4),
        # C: pop only in the current window
        ("2026-10-05", "pop", "cash", 7),
        # Outside both windows. Must not enter any set.
        ("2026-08-01", "east", "card", 10000),
    ]
    return pd.DataFrame(rows, columns=["order_date", "region", "pay", "amount"])


def _ws(tmp, df, **kw):
    families = kw.pop("families", {
        "geography": {"columns": ["region"], "use": "drill"},
        "other": {"columns": ["pay"], "use": "filter_only"},
    })
    return c4.write_ws(tmp, df, families=families, **kw)


def test_additive_sets_match_the_claim_order(tmp_path):
    root = _ws(tmp_path / "ws", _parity_frame())
    ws = Workspace(root)
    fx = _fixtures()
    frame = ws.sources.frame("data")
    cells = [{"region": "east"}]
    outside = [{"pay": "card"}]
    dims = ["region"]
    expected = fx.residual_sets(
        frame, amount="amount", date_col="order_date",
        in_network_cells=cells, outside_cells=outside,
        in_network_dims=dims, layer0_dimension="region",
    )
    got = compute(
        ws, "amount", c4.BASE, c4.CUR, {},
        in_network_cells=cells, outside_cells=outside,
        in_network_dims=dims, layer0_dimension="region",
    )
    assert got["kind"] == "additive"
    assert got["closure_ok"] is True
    assert got["status"] == "ok"
    assert abs(got["delta_t"] - expected["delta_t"]) <= 1e-9
    for name in "ABCDE":
        assert got["sets"][name]["value"] == pytest.approx(expected["sets"][name]["value"], abs=1e-9)
    assert got["d_standalone"] == pytest.approx(expected["d_standalone"], abs=1e-9)
    assert abs(got["d_standalone"]) > abs(got["sets"]["A"]["value"])
    assert got["revise_card_suggested"] is True
    # The planted August row is east/card. If it leaked, A and d_standalone would jump by 10000.
    assert got["sets"]["A"]["value"] < 100
    assert got["d_standalone"] < 100
    assert RESIDUAL_LABEL not in ws.sources.frame("data").columns
    assert RESIDUAL_LABEL not in ws.dimensions


def test_nullish_labels():
    from aib.residual import _nullish
    flagged = _nullish(pd.Series([None, "", "  ", "nan", "None", "<NA>", "east"]))
    assert list(flagged) == [True, True, True, True, True, True, False]


def test_not_additive_is_unsupported(tmp_path):
    df = c4.pair([
        {"region": "north", "amount_base": 10, "amount_cur": 20},
        {"region": "south", "amount_base": 10, "amount_cur": 12},
    ])
    measures = {"amount_m": {
        "source": "data", "agg": "mean", "column": "amount", "date": "order_date",
        "dimensions": ["region"], "additive_over": ["region"], "additivity": "non_additive",
    }}
    metrics = {"amount": {"label": "Amount", "measure": "amount_m", "unit": "currency"}}
    root = c4.write_ws(tmp_path / "ws", df, measures=measures, metrics=metrics, dims=["region"])
    got = compute(Workspace(root), "amount", c4.BASE, c4.CUR, {})
    assert got["status"] == "unsupported"
    assert got["kind"] == "not_additive"
    assert all(got["sets"][n]["value"] is None for n in "ABCDE")
    assert got["d_standalone"] is None
    assert got["revise_card_suggested"] is False
    assert got["closure_ok"] is False
    assert got["unstable"] is False


def test_ratio_on_one_source_closes(tmp_path):
    df = _parity_frame()
    dims = ["region", "pay"]
    measures = {
        "rev": {"source": "data", "agg": "sum", "column": "amount", "date": "order_date", "dimensions": dims},
        "cnt": {"source": "data", "agg": "count", "date": "order_date", "dimensions": dims},
    }
    metrics = {
        "revenue": {"label": "Revenue", "measure": "rev", "unit": "currency"},
        "orders": {"label": "Orders", "measure": "cnt", "unit": "count"},
        "rate": {"label": "Rate", "kind": "ratio", "numerator": "revenue", "denominator": "orders", "unit": "currency"},
    }
    root = _ws(tmp_path / "ws", df, measures=measures, metrics=metrics, dims=dims, north_star="rate")
    got = compute(
        Workspace(root), "rate", c4.BASE, c4.CUR, {},
        in_network_cells=[{"region": "east"}], outside_cells=[{"pay": "card"}],
        in_network_dims=["region"], layer0_dimension="region",
    )
    assert got["kind"] == "ratio"
    assert got["closure_ok"] is True
    parts = [got["sets"][n]["value"] for n in "ABCDE"]
    assert abs(got["delta_t"] - sum(parts)) <= REL_TOL * max(1.0, abs(got["delta_t"]))


def test_ratio_across_two_sources_is_unsupported(tmp_path):
    df = c4.pair([
        {"region": "north", "amount_base": 10, "amount_cur": 20},
        {"region": "south", "amount_base": 10, "amount_cur": 12},
    ])
    other = tmp_path / "ws"
    root = c4.write_ws(other, df, dims=["region"])
    pd.DataFrame({
        "order_date": ["2026-09-03", "2026-10-03"],
        "region": ["north", "north"],
        "heads": [2, 4],
    }).to_csv(root / "other.csv", index=False)
    import yaml
    project = yaml.safe_load((root / "project.yaml").read_text(encoding="utf-8"))
    project["sources"]["other"] = {"type": "csv", "path": "other.csv", "date_columns": ["order_date"]}
    c4.dump(root / "project.yaml", project)
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model["measures"]["heads"] = {
        "source": "other", "agg": "sum", "column": "heads", "date": "order_date", "dimensions": ["region"],
    }
    model["metrics"]["heads"] = {"label": "Heads", "measure": "heads", "unit": "count"}
    model["metrics"]["rate"] = {
        "label": "Rate", "kind": "ratio", "numerator": "amount", "denominator": "heads", "unit": "currency",
    }
    c4.dump(root / "model.yaml", model)
    got = compute(Workspace(root), "rate", c4.BASE, c4.CUR, {})
    assert got["status"] == "unsupported"
    assert got["kind"] == "ratio"
    assert got["sets"]["A"]["value"] is None
    assert got["revise_card_suggested"] is False


def test_closure_flags_use_the_residual_band():
    exact = closure_flags(1.0, [1.0], 1.0, 1.0)
    assert exact["closure_ok"] is True and exact["unstable"] is False
    tiny = closure_flags(1.0, [1.0 - 1e-6], 1.0, 1.0)
    assert tiny["closure_ok"] is False and tiny["unstable"] is False
    loose = closure_flags(1.0, [1.0 - 1e-3], 1.0, 1.0)
    assert loose["closure_ok"] is False and loose["unstable"] is True
    assert RESIDUAL_UNSTABLE_REL == 1e-4
    assert REL_TOL == 1e-9


def test_labeled_column_clears_caches_when_the_block_raises(tmp_path):
    root = _ws(tmp_path / "ws", _parity_frame())
    ws = Workspace(root)
    frame = ws.sources.frame("data")
    fid = id(frame)
    ws._daily["stale"] = 1
    ws._unique["stale"] = True
    labels = pd.Series(["A"] * len(frame), index=frame.index)
    with pytest.raises(RuntimeError, match="boom"):
        with ws.labeled_column("data", RESIDUAL_LABEL, labels):
            over = ws.sources.frame("data")
            assert RESIDUAL_LABEL in over.columns
            assert id(over) != fid
            assert RESIDUAL_LABEL in ws.dimensions
            raise RuntimeError("boom")
    restored = ws.sources.frame("data")
    assert id(restored) == fid
    assert RESIDUAL_LABEL not in restored.columns
    assert RESIDUAL_LABEL not in ws.dimensions
    assert ws._daily == {}
    assert ws._unique == {}


def test_explored_run_records_a_closed_residual(tmp_path):
    df = c4.pair([
        {"region": "north", "pay": "card", "amount_base": 10, "amount_cur": 40},
        {"region": "south", "pay": "cash", "amount_base": 10, "amount_cur": 12},
    ])
    root = _ws(tmp_path / "ws", df, explored=True)
    rec = c4.run_at(root)
    res = rec["residual"]
    assert res["kind"] == "additive"
    assert res["closure_ok"] is True
    assert abs(res["delta_t"] - sum(res["sets"][n]["value"] for n in "ABCDE")) <= 1e-6
    assert "revise_card_suggested" in res
    ws = Workspace(root)
    assert RESIDUAL_LABEL not in ws.sources.frame("data").columns
    assert RESIDUAL_LABEL not in ws.dimensions
