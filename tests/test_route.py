"""C4 route: user order, then families, then pure score. Legacy cuts stay unstamped."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import c4support as c4  # noqa: E402

from aib import search
from aib.route import based_on_inferred, reach_of, route_preference
from aib.workspace import Workspace, window


def _scores(root, metric="amount"):
    ws = Workspace(root)
    base, cur = window(*c4.BASE), window(*c4.CUR)
    out = {}
    for dim in sorted(ws.metric_dimensions(metric)):
        cand = search.candidate(ws, metric, dim, base, cur, {})
        out[dim] = cand.get("score")
    return out


def _geo_chan():
    return {
        "geography": {"columns": ["region"], "use": "drill"},
        "channel": {"columns": ["channel"], "use": "drill"},
    }


def _force_scores(monkeypatch, scores):
    """Keep the real decomposition and overwrite only the route's score."""
    real = search.candidate

    def fake(ws, metric, dim, base, cur, filters):
        cand = real(ws, metric, dim, base, cur, filters)
        if "error" not in cand and dim in scores:
            cand["score"] = scores[dim]
        return cand

    monkeypatch.setattr(search, "candidate", fake)


def test_no_families_keeps_pure_score_and_no_reach(tmp_path):
    # Region's two values move together, so its score is 0. Channel does not.
    df = c4.pair([
        {"region": "north", "channel": "web", "amount_base": 10, "amount_cur": 80},
        {"region": "north", "channel": "app", "amount_base": 10, "amount_cur": 10},
        {"region": "south", "channel": "web", "amount_base": 10, "amount_cur": 80},
        {"region": "south", "channel": "app", "amount_base": 10, "amount_cur": 10},
    ])
    root = c4.write_ws(tmp_path / "ws", df)
    scores = _scores(root)
    assert scores["region"] == 0
    assert scores["channel"] > 0
    rec = c4.run_at(root)
    assert c4.first_cut(rec) == {"dimension": "channel", "rule": "highest_score"}
    assert "reach" not in rec["cuts"][0]
    assert "based_on_inferred" not in rec["cuts"][0]
    assert "outside_network" not in rec
    assert "residual" not in rec
    assert "network_coverage" not in rec


def test_stated_order_wins_and_is_stamped(tmp_path):
    df = c4.pair([
        {"region": "north", "payment_method": "card", "amount_base": 10, "amount_cur": 10},
        {"region": "south", "payment_method": "cash", "amount_base": 10, "amount_cur": 40},
    ])
    families = {
        "geography": {"columns": ["region"], "use": "drill"},
        "other": {"columns": ["payment_method"], "use": "filter_only"},
    }
    root = c4.write_ws(tmp_path / "ws", df, families=families)
    rec = c4.run_at(root, dimensions=["payment_method", "region"])
    cut = rec["cuts"][0]
    assert cut["dimension"] == "payment_method"
    assert cut["rule"] == "stated_order"
    assert cut["reach"] == "outside_network"
    assert "based_on_inferred" in cut
    assert c4.first_cut(rec)["rule"] == "stated_order"


def test_confirmed_priority_order_wins(tmp_path):
    df = c4.pair([
        {"region": "north", "channel": "web", "amount_base": 10, "amount_cur": 30},
        {"region": "south", "channel": "app", "amount_base": 10, "amount_cur": 12},
    ])
    root = c4.write_ws(tmp_path / "ws", df, families=_geo_chan())
    model_path = root / "model.yaml"
    import yaml
    model = yaml.safe_load(model_path.read_text(encoding="utf-8"))
    model["priorities"] = {"amount": {
        "order": ["channel", "region"],
        "mode": "drill",
        "status": "confirmed",
        "source": {"kind": "user", "date": "2026-12-04"},
    }}
    c4.dump(model_path, model)
    rec = c4.run_at(root)
    assert rec["cuts"][0]["dimension"] == "channel"
    assert rec["cuts"][0]["rule"] == "stated_order"
    assert rec["cuts"][0]["reach"] == "in_network"


def test_data_quality_is_cut_before_a_higher_score(tmp_path):
    df = c4.pair([
        {"status": "ok", "region": "north", "amount_base": 10, "amount_cur": 50},
        {"status": "ok", "region": "south", "amount_base": 10, "amount_cur": 10},
        {"status": "bad", "region": "north", "amount_base": 10, "amount_cur": 50},
        {"status": "bad", "region": "south", "amount_base": 10, "amount_cur": 10},
    ])
    families = {
        "data_quality": {"columns": ["status"], "use": "first_cut"},
        "geography": {"columns": ["region"], "use": "drill"},
    }
    root = c4.write_ws(tmp_path / "ws", df, families=families)
    scores = _scores(root)
    assert scores["region"] > scores["status"]
    rec = c4.run_at(root)
    assert c4.first_cut(rec) == {"dimension": "status", "rule": "data_quality"}
    assert rec["cuts"][0]["reach"] == "in_network"


def test_filter_only_and_other_are_not_drilled(tmp_path):
    df = c4.pair([
        {"region": "north", "payment_method": "card", "amount_base": 10, "amount_cur": 40},
        {"region": "south", "payment_method": "cash", "amount_base": 10, "amount_cur": 10},
    ])
    families = {
        "geography": {"columns": ["region"], "use": "drill"},
        "other": {"columns": ["payment_method"], "use": "filter_only"},
    }
    root = c4.write_ws(tmp_path / "ws", df, families=families)
    rec = c4.run_at(root)
    dims = [c["dimension"] for c in rec["cuts"]]
    assert dims[0] == "region"
    assert "payment_method" not in dims
    assert reach_of(Workspace(root), "payment_method") == "outside_network"
    assert "payment_method" not in route_preference(Workspace(root), "amount")


def test_default_order_beats_a_higher_score_under_the_skip_bar(tmp_path, monkeypatch):
    # Channel scores higher, but not twice region, so the default order (geography first) holds.
    df = c4.pair([
        {"region": "north", "channel": "web", "amount_base": 10, "amount_cur": 30},
        {"region": "south", "channel": "app", "amount_base": 10, "amount_cur": 12},
    ])
    root = c4.write_ws(tmp_path / "ws", df, families=_geo_chan())
    _force_scores(monkeypatch, {"region": 0.40, "channel": 0.50})
    rec = c4.run_at(root)
    assert c4.first_cut(rec)["dimension"] == "region"
    assert c4.first_cut(rec)["rule"] == "family_route"
    assert rec["cuts"][0]["reach"] == "in_network"


def test_industry_pack_order_beats_the_default(tmp_path, monkeypatch):
    df = c4.pair([
        {"region": "north", "channel": "web", "amount_base": 10, "amount_cur": 30},
        {"region": "south", "channel": "app", "amount_base": 10, "amount_cur": 12},
    ])
    root = c4.write_ws(tmp_path / "ws", df, families=_geo_chan(), industry={
        "selected": "retail e-commerce",
        "status": "confirmed",
        "source": {"kind": "user", "date": "2026-12-04"},
    })
    _force_scores(monkeypatch, {"region": 0.40, "channel": 0.50})
    rec = c4.run_at(root)
    assert c4.first_cut(rec) == {"dimension": "channel", "rule": "family_route"}


def test_confirmed_family_order_beats_the_pack(tmp_path, monkeypatch):
    df = c4.pair([
        {"region": "north", "channel": "web", "amount_base": 10, "amount_cur": 30},
        {"region": "south", "channel": "app", "amount_base": 10, "amount_cur": 12},
    ])
    root = c4.write_ws(
        tmp_path / "ws", df, families=_geo_chan(),
        industry={
            "selected": "retail e-commerce",
            "status": "confirmed",
            "source": {"kind": "user", "date": "2026-12-04"},
        },
        family_order={"status": "confirmed", "order": ["geography", "channel", "product", "other", "data_quality"]},
    )
    _force_scores(monkeypatch, {"region": 0.40, "channel": 0.50})
    rec = c4.run_at(root)
    assert c4.first_cut(rec)["dimension"] == "region"
    assert c4.first_cut(rec)["rule"] == "family_route"


def test_family_skip_when_the_outside_score_is_at_least_twice(tmp_path):
    # Region's mix does not move (score 0). Product's does.
    df = c4.pair([
        {"region": "north", "product": "a", "amount_base": 10, "amount_cur": 50},
        {"region": "north", "product": "b", "amount_base": 10, "amount_cur": 10},
        {"region": "south", "product": "a", "amount_base": 10, "amount_cur": 50},
        {"region": "south", "product": "b", "amount_base": 10, "amount_cur": 10},
    ])
    families = {
        "geography": {"columns": ["region"], "use": "drill"},
        "product": {"columns": ["product"], "use": "drill"},
    }
    root = c4.write_ws(
        tmp_path / "ws", df, families=families,
        family_order={"status": "confirmed", "order": ["geography", "product", "channel", "other", "data_quality"]},
    )
    scores = _scores(root)
    assert scores["region"] == 0
    assert scores["product"] > 0
    rec = c4.run_at(root)
    assert c4.first_cut(rec)["dimension"] == "product"
    skip = next(n["family_skip"] for n in rec["notes"] if "family_skip" in n)
    assert skip["family"] == "geography"
    assert skip["rule"] == "family_skip"
    assert skip["ratio"] == 2.0
    assert skip["best_out"] == "product"


def test_formula_factor_is_cut_before_a_higher_scoring_family(tmp_path):
    df = c4.pair([
        {"region": "north", "channel": "web", "amount_base": 10, "amount_cur": 50},
        {"region": "north", "channel": "app", "amount_base": 10, "amount_cur": 50},
        {"region": "south", "channel": "web", "amount_base": 10, "amount_cur": 10},
        {"region": "south", "channel": "app", "amount_base": 10, "amount_cur": 10},
    ])
    root = c4.write_ws(
        tmp_path / "ws", df, families=_geo_chan(),
        dimension_fields={"channel": {"formula_factor": True, "family": "channel",
                                      "status": "confirmed", "source": {"kind": "formula"}}},
    )
    scores = _scores(root)
    assert scores["region"] > scores["channel"]
    rec = c4.run_at(root)
    assert c4.first_cut(rec) == {"dimension": "channel", "rule": "formula_factor"}
    assert rec["cuts"][0]["based_on_inferred"] is False


def test_ratio_metric_uses_the_ratio_rule(tmp_path):
    df = c4.pair([
        {"region": "north", "amount_base": 10, "amount_cur": 40},
        {"region": "south", "amount_base": 10, "amount_cur": 10},
    ])
    dims = ["region"]
    measures = {
        "rev": {"source": "data", "agg": "sum", "column": "amount", "date": "order_date", "dimensions": dims},
        "cnt": {"source": "data", "agg": "count", "date": "order_date", "dimensions": dims},
    }
    metrics = {
        "revenue": {"label": "Revenue", "measure": "rev", "unit": "currency"},
        "orders": {"label": "Orders", "measure": "cnt", "unit": "count"},
        "rate": {"label": "Rate", "kind": "ratio", "numerator": "revenue", "denominator": "orders", "unit": "currency"},
    }
    families = {"geography": {"columns": ["region"], "use": "drill"}}
    root = c4.write_ws(tmp_path / "ws", df, families=families, measures=measures, metrics=metrics,
                       dims=dims, north_star="rate")
    rec = c4.run_at(root, metric="rate")
    assert c4.first_cut(rec) == {"dimension": "region", "rule": "ratio"}
    assert rec["cuts"][0]["reach"] == "in_network"


def test_every_family_cut_records_rule_reach_and_inferred(tmp_path):
    df = c4.pair([
        {"region": "north", "amount_base": 10, "amount_cur": 30},
        {"region": "south", "amount_base": 10, "amount_cur": 10},
    ])
    fields = {"region": {"family": "geography", "status": "proposed", "source": {"kind": "inferred"}}}
    root = c4.write_ws(tmp_path / "ws", df, families={"geography": {"columns": ["region"], "use": "drill"}},
                       dimension_fields=fields)
    ws = Workspace(root)
    assert based_on_inferred(ws, "region") is True
    rec = c4.run_at(root)
    for cut in rec["cuts"]:
        assert cut["rule"]
        assert cut["reach"] in ("in_network", "outside_network", "unsupported")
        assert cut["based_on_inferred"] is True


def test_first_cut_use_is_only_drillable_at_layer_zero(tmp_path):
    rows = []
    for day, cohort, region, amount in (
        ("2026-09-02", "early", "north", 10),
        ("2026-09-05", "late", "south", 10),
        ("2026-10-02", "early", "north", 40),
        ("2026-10-05", "late", "south", 10),
    ):
        rows.append({"order_date": day, "cohort": cohort, "region": region, "amount": amount})
    import pandas as pd
    families = {
        "time": {"columns": ["cohort"], "use": "first_cut"},
        "geography": {"columns": ["region"], "use": "drill"},
    }
    root = c4.write_ws(tmp_path / "ws", pd.DataFrame(rows), families=families, tables=c4.DRILL)
    rec = c4.run_at(root, max_depth=2)
    assert [c["dimension"] for c in rec["cuts"] if c["role"] == "layer"] == ["cohort", "region"]
    assert rec["cuts"][0]["rule"] == "family_route"
    assert rec["cuts"][1]["rule"] == "family_route"


def test_quiet_tie_does_not_skip_the_family(tmp_path):
    df = c4.pair([
        {"region": "north", "channel": "web", "amount_base": 10, "amount_cur": 20},
        {"region": "north", "channel": "app", "amount_base": 10, "amount_cur": 20},
        {"region": "south", "channel": "web", "amount_base": 10, "amount_cur": 20},
        {"region": "south", "channel": "app", "amount_base": 10, "amount_cur": 20},
    ])
    root = c4.write_ws(tmp_path / "ws", df, families=_geo_chan())
    scores = _scores(root)
    assert scores["region"] == 0 and scores["channel"] == 0
    rec = c4.run_at(root)
    assert c4.first_cut(rec)["dimension"] == "region"
    assert not any("family_skip" in n for n in rec["notes"])
