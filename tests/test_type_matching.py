"""Type-safe filter matching and typed cache keys (S-19 / ported from #15 scope).

Fictional data only. Assert matching behaviour, not any business story.
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent))

import c4support as c4  # noqa: E402
from aib import waterfall
from aib.ops.common import key_str
from aib.sources import aggregate
from aib.workspace import Workspace

BASE = tuple(dt.date.fromisoformat(x) for x in c4.BASE)
CUR = tuple(dt.date.fromisoformat(x) for x in c4.CUR)


def _flag_amount_ws(tmp_path: Path) -> Path:
    """flag∈{0,1} × 2 regions; base 100 each cell; cur flag=1 → 400, flag=0 → 110."""
    rows = []
    for flag in (0, 1):
        for region in ("east", "west"):
            rows.append({"flag": flag, "region": region, "order_date": "2026-09-03", "amount": 100})
            rows.append({
                "flag": flag, "region": region, "order_date": "2026-10-03",
                "amount": 400 if flag == 1 else 110,
            })
    return c4.write_ws(tmp_path, pd.DataFrame(rows), dims=["flag", "region"], explored=True)


def test_string_key_hits_int_column_for_standalone_and_waterfall(tmp_path):
    root = _flag_amount_ws(tmp_path / "flag_ws")
    ws = Workspace(root)
    # Member key arrives as text "1" (as after key_str / judgment).
    standalone = float(ws.total("amount", CUR, {"flag": "1"}) - ws.total("amount", BASE, {"flag": "1"}))
    assert standalone == pytest.approx(600.0)

    members = [{"dimension": "flag", "key": "1", "standalone": standalone}]
    net = float(ws.total("amount", CUR) - ws.total("amount", BASE))
    assert net == pytest.approx(620.0)
    wf = waterfall.cross_dimension_waterfall(
        ws, "amount", BASE, CUR, {}, members, net_change=net)
    non_res = [st for st in wf["steps"] if not st.get("residual")]
    residual = next(st for st in wf["steps"] if st.get("residual"))
    assert non_res[0]["value"] == pytest.approx(600.0)
    assert residual["value"] == pytest.approx(20.0)


def test_cache_order_int_vs_str_same_total(tmp_path):
    df_rows = []
    for flag in (0, 1):
        for region in ("east", "west"):
            df_rows.append({"flag": flag, "region": region, "order_date": "2026-09-03", "amount": 100})
            df_rows.append({
                "flag": flag, "region": region, "order_date": "2026-10-03",
                "amount": 400 if flag == 1 else 110,
            })
    df = pd.DataFrame(df_rows)

    root_a = c4.write_ws(tmp_path / "cache_a", df.copy(), dims=["flag", "region"], explored=True)
    root_b = c4.write_ws(tmp_path / "cache_b", df.copy(), dims=["flag", "region"], explored=True)
    ws_a, ws_b = Workspace(root_a), Workspace(root_b)

    a1 = ws_a.total("amount", CUR, {"flag": "1"})
    a2 = ws_a.total("amount", CUR, {"flag": 1})
    b1 = ws_b.total("amount", CUR, {"flag": 1})
    b2 = ws_b.total("amount", CUR, {"flag": "1"})
    assert [a1, a2, b1, b2] == pytest.approx([800.0, 800.0, 800.0, 800.0])


def test_aggregate_coerces_string_key_on_int_flag(tmp_path):
    """Non-additive path: count_distinct on non-unique cust + int flag column."""
    rows = []
    for i in range(40):
        day = "2026-09-03" if i < 20 else "2026-10-03"
        rows.append({"order_date": day, "cust": f"c{i % 8}", "flag": i % 2, "amount": 1.0})
    df = pd.DataFrame(rows)
    df["order_date"] = pd.to_datetime(df["order_date"])
    # Direct aggregate call (same path Workspace._measure uses for non-additive).
    v_int = aggregate(df, "count_distinct", "cust", "order_date", CUR, filters={"flag": [1]})
    v_str = aggregate(df, "count_distinct", "cust", "order_date", CUR, filters={"flag": ["1"]})
    assert float(v_int) == pytest.approx(4.0)
    assert float(v_str) == pytest.approx(4.0)


def test_key_str_unchanged_for_common_types():
    assert key_str(1) == "1"
    assert key_str("1") == "1"
    assert key_str(1.0) == "1.0"
    assert key_str(True) == "True"
    assert key_str((1, "a")) == "1 / a"
