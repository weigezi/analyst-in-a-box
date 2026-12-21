"""After the main table is rebuilt, detail-based order-level derived dimensions must not disappear quietly.

1. Order table + detail table: product proposes order-level derived dimensions and says how they are computed.
2. Main table rebuilt as a join (lookup attributes attached) while the detail table is still in this run's inputs:
   the same derived dimensions must still be available on the rebuilt main, with from_detail naming the detail table.
3. When the detail table is not in this run's inputs / sources, the product must say the detail table is missing —
   not pretend the derived dimensions are already usable, and not return the rebuilt main with those columns gone
   and no explanation.
4. At least one shape differs from a lone orders+lines pair: one customer has many orders.

Every table is invented here (seeds 81–83); nothing is read from outside tmp_path. No exam table or column name
is hard-coded.
"""

import json
import re

import numpy as np
import pandas as pd
import pytest
import yaml

from aib import intake, sources
from aib.workspace import Workspace


def _bookings_customers_many_orders(seed=81, start="2025-03-01", end="2026-02-26", per_day=12):
    """Main: one row per order; a customer books 1–3 orders. Detail: people of each order. Lookup: group labels.

    One customer → many orders is deliberate (not the common 'one order, many line rows on the main table' shape).
    """
    rng = np.random.default_rng(seed)
    days = pd.date_range(start, end, freq="D")
    od = np.repeat(days, rng.poisson(per_day, len(days)))
    n = len(od)
    order_keys = np.array([f"o{i:05d}" for i in range(n)])
    sizes, i = [], 0
    while i < n:
        k = int(rng.choice([1, 2, 3], p=[0.45, 0.35, 0.2]))
        sizes.append(min(k, n - i))
        i += k
    cust = np.repeat(np.arange(len(sizes)), sizes)
    first = pd.Series(od).groupby(cust).transform("first").to_numpy()
    od = first + pd.to_timedelta(rng.integers(0, 3, n), unit="D").to_numpy()
    people = rng.choice([1, 2, 3, 4], n, p=[0.3, 0.3, 0.25, 0.15])
    grp = rng.choice(["u", "v", "w"], n, p=[0.5, 0.3, 0.2])
    orders = pd.DataFrame({
        "ord_k": order_keys,
        "dt": pd.to_datetime(od).strftime("%Y-%m-%d"),
        "cust_c": [f"c{c}" for c in cust],
        "grp_c": grp,
        "rev_a": (rng.lognormal(np.log(280.0), 0.55, n) + 9 * people).round(2),
    })
    assert orders.groupby("cust_c").size().max() >= 2
    rep = np.repeat(np.arange(n), people)
    lines = pd.DataFrame({
        "pax_k": [f"p{j}" for j in range(len(rep))],
        "ord_k": order_keys[rep],
        "dt": orders["dt"].to_numpy()[rep],
    })
    groups = pd.DataFrame({"grp_c": ["u", "v", "w"], "gname": ["U", "V", "W"]})
    return orders, lines, groups


def _init(tmp_path, frames: dict):
    folder = tmp_path / "tables"
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, f in frames.items():
        f.to_csv(folder / f"{name}.csv", index=False)
        paths.append(folder / f"{name}.csv")
    return intake.init(paths, tmp_path / "ws", lang="en")


def _dd(d):
    return next((q for q in d["questions"] if q["id"] == "derived_dimensions"), None)


def _answers(d, order_id="ord_k", skip=("derived_dimensions",), **extra):
    ans, via = {}, {}
    for q in d["questions"]:
        if q.get("suggested") is not None and q["id"] not in skip:
            ans[q["id"]] = q["suggested"]
            via[q["id"]] = "bulk_accept"
    ans.update(
        date_column="dt", order_id=order_id, template="orders",
        measure_columns=["rev_a"], measure_roles={"rev_a": "amount"},
        dimensions=["grp_c"], single_point_share=0.5, _via=via, **extra,
    )
    return ans


def _from_detail_on(src_spec):
    return [s for s in (src_spec or {}).get("derive_columns") or [] if s.get("op") == "from_detail"]


def _rebuilt_main_source(proj, main):
    """The source that is the rebuilt main table after confirm (join when lookups were attached)."""
    return proj["sources"][main]


def test_init_proposes_detail_derived_dimensions_and_says_how(tmp_path):
    orders, lines, groups = _bookings_customers_many_orders()
    d = _init(tmp_path, {"orders": orders, "lines": lines, "groups": groups})
    q = _dd(d)
    assert q is not None and q["suggested"] == "adopt"
    kinds = {p["kind"] for p in (q.get("proposals") or [])}
    assert "detail_rows" in kinds and "detail_ratio" in kinds, kinds
    for p in q["proposals"]:
        if p["kind"] in ("detail_rows", "detail_ratio"):
            assert p.get("detail_table") == "lines"
            assert (p.get("rebuild") or {}).get("detail_table") == "lines"
    # how to compute is in the question text (detail table named, not a silent bare label)
    ask = q["ask"]
    assert "lines" in ask and ("detail" in ask.lower() or "明细" in ask)


def test_after_main_rebuilt_as_join_detail_derived_dims_stay_on_main_with_how(tmp_path):
    """Lookup join rebuilds the main source; detail still in inputs → derived dims stay on that rebuilt main,
    and from_detail still names the detail table (how to compute)."""
    orders, lines, groups = _bookings_customers_many_orders()
    d = _init(tmp_path, {"orders": orders, "lines": lines, "groups": groups})
    q = _dd(d)
    assert q is not None
    props = {p["kind"]: p for p in q["proposals"]}
    assert "detail_rows" in props
    intake.confirm(tmp_path / "ws", _answers(d, order_id="ord_k"))
    proj = yaml.safe_load((tmp_path / "ws" / "project.yaml").read_text(encoding="utf-8"))
    main = d["main"]
    rebuilt = _rebuilt_main_source(proj, main)
    # Rebuild as join when a lookup was confirmed
    assert rebuilt.get("type") == "join", rebuilt
    # Derived dims must live on the rebuilt main, not be quietly left only on a side base with the join empty
    detail_specs = _from_detail_on(rebuilt)
    assert detail_specs, (
        f"from_detail missing on rebuilt main {main!r}; sources="
        f"{ {n: [s.get('op') for s in (sp.get('derive_columns') or [])] for n, sp in proj['sources'].items()} }"
    )
    assert {s.get("source") for s in detail_specs} == {"lines"}
    # Loaded rebuilt main still has the band / count columns
    W = Workspace(tmp_path / "ws")
    frame = W.sources.frame(main)
    rows_col = props["detail_rows"]["ratio_column"]
    dim = props["detail_rows"]["dimension"]
    assert rows_col in frame.columns and dim in frame.columns
    assert dim in W.dimensions
    rec = json.loads((tmp_path / "ws" / "intake.json").read_text(encoding="utf-8"))["confirmed"]["derived_dimensions"]
    assert any(x.get("kind") == "detail_rows" and x.get("adopted") and x.get("detail_table") == "lines" for x in rec)


def test_join_main_with_from_detail_keeps_columns_when_detail_source_present(tmp_path):
    """Unit shape of rebuild: derive_columns (from_detail) on a join-typed main must not be dropped when loading."""
    root = tmp_path / "ws"
    root.mkdir()
    main = pd.DataFrame({"k": ["a", "b", "c"], "g": ["u", "v", "u"], "amt": [10.0, 20.0, 30.0]})
    detail = pd.DataFrame({"k": ["a", "a", "b", "z"], "x": [1, 1, 1, 1]})
    lookup = pd.DataFrame({"g": ["u", "v"], "gname": ["U", "V"]})
    main.to_csv(root / "main.csv", index=False)
    detail.to_csv(root / "detail.csv", index=False)
    lookup.to_csv(root / "lookup.csv", index=False)
    specs = {
        "main_rows": {"type": "csv", "path": "main.csv"},
        "lookup": {"type": "csv", "path": "lookup.csv", "key": "g"},
        "detail": {"type": "csv", "path": "detail.csv"},
        "main": {
            "type": "join",
            "base": "main_rows",
            "joins": [{"source": "lookup", "on": {"g": "g"}, "columns": ["gname"]}],
            "derive_columns": [
                {"name": "n_from_detail", "op": "from_detail", "agg": "count",
                 "columns": ["k"], "source": "detail", "detail_key": "k"},
                {"name": "n_band", "op": "bands", "columns": ["n_from_detail"],
                 "edges": [1.5], "labels": ["one", "many"]},
            ],
        },
    }
    S = sources.Sources(specs, root)
    out = S.frame("main")
    assert list(out["n_from_detail"]) == [2.0, 1.0, 0.0]
    assert "n_band" in out.columns and "gname" in out.columns
    assert len(out) == 3


def test_join_main_from_detail_without_detail_source_names_the_missing_detail_table(tmp_path):
    """Detail not in this run's sources: must say the detail table is missing, not silently omit the columns."""
    root = tmp_path / "ws"
    root.mkdir()
    main = pd.DataFrame({"k": ["a", "b"], "g": ["u", "v"], "amt": [10.0, 20.0]})
    lookup = pd.DataFrame({"g": ["u", "v"], "gname": ["U", "V"]})
    main.to_csv(root / "main.csv", index=False)
    lookup.to_csv(root / "lookup.csv", index=False)
    specs = {
        "main_rows": {"type": "csv", "path": "main.csv"},
        "lookup": {"type": "csv", "path": "lookup.csv", "key": "g"},
        # "detail" deliberately absent from sources
        "main": {
            "type": "join",
            "base": "main_rows",
            "joins": [{"source": "lookup", "on": {"g": "g"}, "columns": ["gname"]}],
            "derive_columns": [
                {"name": "n_from_detail", "op": "from_detail", "agg": "count",
                 "columns": ["k"], "source": "detail", "detail_key": "k"},
            ],
        },
    }
    S = sources.Sources(specs, root)
    with pytest.raises(Exception) as e:
        S.frame("main")
    msg = str(e.value)
    assert re.search(r"detail", msg, re.I), msg
    # Must not look like a silent success: no empty frame without the column
    assert "n_from_detail" not in msg or "missing" in msg.lower() or "unknown" in msg.lower() or "没有" in msg or "缺" in msg
    # Prefer an explicit missing-detail reading over a bare KeyError with no detail context
    assert ("missing" in msg.lower() or "unknown" in msg.lower() or "缺" in msg or "没有" in msg), msg


def test_rebuild_with_key_without_detail_says_detail_table_missing(tmp_path):
    """Confirm-time rebuild of a detail-shaped proposal without the detail frame must not pretend it can band."""
    orders, lines, _groups = _bookings_customers_many_orders(seed=82)
    d = _init(tmp_path, {"orders": orders, "lines": lines})
    q = _dd(d)
    p = next(x for x in q["proposals"] if x["kind"] == "detail_rows")
    # Confirmed order id differs so rebuild_with_key runs; detail frame omitted
    new_p = intake._rebuild_with_key(p, d["tables"]["orders"], orders, "ord_k", None)
    assert new_p is None
    # Specs path: empty detail map + key rebuild needed (use a second unique id)
    orders2 = orders.rename(columns={"ord_k": "ticket_a"}).assign(ticket_b=orders["ord_k"].to_numpy())
    lines2 = lines.rename(columns={"ord_k": "ticket_a"})
    d2 = _init(tmp_path / "b", {"orders": orders2, "lines": lines2})
    q2 = _dd(d2)
    assert q2 is not None
    ans = _answers(d2, order_id="ticket_b")  # differs from draft key ticket_a → rebuild
    specs, recs = intake._derived_dimension_specs(
        d2, ans, orders2, orders2.copy(), None, "rev_a", detail={},
    )
    assert specs == []
    assert recs and all(not r.get("adopted") for r in recs)
    whys = " ".join(str(r.get("why") or "") for r in recs)
    assert re.search(r"detail", whys, re.I) or "明细" in whys, whys
