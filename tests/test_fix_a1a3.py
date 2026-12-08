"""A1 scalar exclude + A3 offset direction (task card A1/A3).

Maven Analytics "Fuzzy Factory" column names only. Numbers are invented for this
file. No real data files are copied into the repository. Optional real-folder
checks read MAVEN_FUZZY_DIR and skip when it is unset.
"""

from __future__ import annotations

import datetime as dt
import os
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parent))

import c4support as c4  # noqa: E402
from aib import waterfall
from aib.workspace import Workspace

BASE = tuple(dt.date.fromisoformat(x) for x in c4.BASE)
CUR = tuple(dt.date.fromisoformat(x) for x in c4.CUR)
PKG = Path(__file__).resolve().parent.parent / "skills" / "analyst-in-a-box" / "scripts" / "aib"


# ---------- Maven-shaped synthetic tables (invented numbers) ----------

def _maven_joined_rows() -> list[dict]:
    """One flat table: orders joined to sessions (Maven column names).

    Cells cover device_type desktop/mobile and utm_source gsearch/bsearch/socialbook.
    Mobile rows move a lot so a broken exclude changes exclusive contributions.
    """
    cells = [
        # utm_source, device_type, base price_usd, cur price_usd, items_purchased
        ("gsearch", "desktop", 100.0, 400.0, 2),
        ("gsearch", "mobile", 80.0, 500.0, 1),
        ("bsearch", "desktop", 60.0, 60.0, 2),
        ("bsearch", "mobile", 40.0, 40.0, 1),
        ("socialbook", "desktop", 30.0, 35.0, 1),
        ("socialbook", "mobile", 20.0, 25.0, 1),
    ]
    rows = []
    oid = 0
    for utm, device, base_p, cur_p, items in cells:
        for day, price in (("2026-09-03", base_p), ("2026-10-03", cur_p)):
            oid += 1
            rows.append({
                "order_id": oid,
                "created_at": day,
                "items_purchased": items,
                "price_usd": price,
                "device_type": device,
                "utm_source": utm,
            })
    return rows


def _maven_ws(root: Path, *, explored: bool = True) -> Path:
    df = pd.DataFrame(_maven_joined_rows())
    dims = ["device_type", "utm_source"]
    measures = {
        "rev_m": {
            "source": "data", "agg": "sum", "column": "price_usd",
            "date": "created_at", "dimensions": dims,
        },
        "items_m": {
            "source": "data", "agg": "sum", "column": "items_purchased",
            "date": "created_at", "dimensions": dims,
        },
    }
    metrics = {
        "price_usd": {"label": "Revenue", "measure": "rev_m", "unit": "currency"},
        "items_purchased": {"label": "Items", "measure": "items_m", "unit": "count"},
        "aov": {
            "label": "AOV", "kind": "ratio",
            "numerator": "price_usd", "denominator": "items_purchased",
            "unit": "currency",
        },
    }
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    df.to_csv(root / "data.csv", index=False)
    from aib.defaults import rules as default_rules
    model = {
        "north_star": "price_usd",
        "measures": measures,
        "metrics": metrics,
        "dimensions": {d: {"label": d, "column": d} for d in dims},
        "priorities": {},
        "comparisons": [],
        "exploration": {"stage": "E1"} if explored else {},
    }
    c4.dump(root / "project.yaml", {
        "name": "maven_a1a3",
        "language": "en",
        "sources": {"data": {"type": "csv", "path": "data.csv",
                             "date_columns": ["created_at"]}},
    })
    c4.dump(root / "model.yaml", model)
    c4.dump(root / "rules.yaml", default_rules())
    c4.dump(root / "world.yaml", {
        "entities": [], "relations": [], "mechanisms": [], "events": [], "actions": [],
    })
    if explored:
        from aib import confirm_card
        confirm_card.confirm_card(root, {"card": "approve_direction", "quote": "direction ok"})
    return root


def _pandas_standalone_non_mobile(metric_col: str, utm: str) -> float:
    """Independent pandas total change for utm on non-mobile rows only."""
    df = pd.DataFrame(_maven_joined_rows())
    df["created_at"] = pd.to_datetime(df["created_at"])
    non_mobile = df[df["device_type"] != "mobile"]
    base_lo, base_hi = pd.Timestamp(BASE[0]), pd.Timestamp(BASE[1])
    cur_lo, cur_hi = pd.Timestamp(CUR[0]), pd.Timestamp(CUR[1])
    sub = non_mobile[non_mobile["utm_source"] == utm]
    base_sum = float(sub[(sub["created_at"] >= base_lo) & (sub["created_at"] <= base_hi)][metric_col].sum())
    cur_sum = float(sub[(sub["created_at"] >= cur_lo) & (sub["created_at"] <= cur_hi)][metric_col].sum())
    return cur_sum - base_sum


# ---------- A1 ----------

def test_with_run_exclude_scalar_list_tuple_set_int():
    """Scalar / sequence / int exclude forms normalise inside the callback and restore exactly."""
    forms = [
        ("mobile", ["mobile"]),
        (["mobile"], ["mobile"]),
        (("mobile",), ["mobile"]),
        ({"mobile"}, ["mobile"]),
        (1, [1]),
    ]
    for original_val, expected_list in forms:
        class _Ws:
            def __init__(self):
                self.run_exclude = {"device_type": original_val}
                self._daily = {"keep": 1}
                self._unique = {"keep": 2}

        ws = _Ws()
        before = ws.run_exclude
        before_type = type(before["device_type"])
        before_val = before["device_type"]
        seen = {}

        def _cb(seen=seen, ws=ws):
            seen["run_exclude"] = dict(ws.run_exclude)
            for v in ws.run_exclude.values():
                assert isinstance(v, list)
            return 42

        out = waterfall._with_run_exclude(ws, [], _cb)
        assert out == 42
        assert seen["run_exclude"] == {"device_type": expected_list}
        assert ws.run_exclude is before
        assert ws.run_exclude["device_type"] is before_val or ws.run_exclude["device_type"] == before_val
        assert type(ws.run_exclude["device_type"]) is before_type
        assert ws.run_exclude["device_type"] == original_val

    # Prior member equal to an already-excluded value is not added twice.
    class _Ws2:
        def __init__(self):
            self.run_exclude = {"device_type": "mobile"}

    ws2 = _Ws2()
    seen2 = {}

    def _cb2():
        seen2["vals"] = list(ws2.run_exclude["device_type"])
        return None

    waterfall._with_run_exclude(ws2, [("device_type", "mobile")], _cb2)
    assert seen2["vals"] == ["mobile"]
    assert ws2.run_exclude == {"device_type": "mobile"}


def test_first_member_exclusive_equals_standalone_under_scalar_exclude(tmp_path):
    root = _maven_ws(tmp_path / "a1_excl")
    ws = Workspace(root)
    ws.run_exclude = {"device_type": "mobile"}  # scalar string, not a list
    expected = _pandas_standalone_non_mobile("price_usd", "gsearch")
    assert expected == pytest.approx(300.0)  # desktop gsearch only: 400 - 100

    exclusive = waterfall._exclusive_contribution(
        ws, "price_usd", BASE, CUR, {}, "utm_source", "gsearch", prior=[])
    assert exclusive == pytest.approx(expected, abs=1e-9)
    assert ws.run_exclude == {"device_type": "mobile"}
    assert isinstance(ws.run_exclude["device_type"], str)


def test_scalar_and_list_exclude_give_identical_waterfall(tmp_path):
    root = _maven_ws(tmp_path / "a1_wf")
    members = [
        {"dimension": "utm_source", "key": "gsearch", "standalone": 300.0},
        {"dimension": "utm_source", "key": "socialbook", "standalone": 5.0},
    ]

    def _run(metric: str, excl):
        ws = Workspace(root)
        ws.run_exclude = {"device_type": excl}
        net = float(ws.total(metric, CUR) - ws.total(metric, BASE))
        keyed = []
        for m in members:
            stand = float(
                ws.total(metric, CUR, {m["dimension"]: m["key"]})
                - ws.total(metric, BASE, {m["dimension"]: m["key"]})
            )
            keyed.append({**m, "standalone": stand})
        wf = waterfall.cross_dimension_waterfall(
            ws, metric, BASE, CUR, {}, keyed, net_change=net)
        assert ws.run_exclude == {"device_type": excl}
        return wf

    for metric in ("price_usd", "aov"):
        wf_scalar = _run(metric, "mobile")
        wf_list = _run(metric, ["mobile"])
        assert [st["value"] for st in wf_scalar["steps"]] == pytest.approx(
            [st["value"] for st in wf_list["steps"]], abs=1e-9)
        assert [st["share_of_net"] for st in wf_scalar["steps"]] == pytest.approx(
            [st["share_of_net"] for st in wf_list["steps"]], abs=1e-9)
        assert wf_scalar["key_members"] == wf_list["key_members"]


# ---------- A3 ----------

def test_offsets_when_total_falls():
    """Offset = share_of_net < 0; same-direction groups are never labelled offsets."""
    # Net falls (−100). Same-direction groups have positive share; the against group has negative share.
    steps_down = [
        {"label_key": "gsearch", "dimension": "utm_source", "value": -80.0,
         "share_of_net": 0.8, "residual": False},
        {"label_key": "bsearch", "dimension": "utm_source", "value": -40.0,
         "share_of_net": 0.4, "residual": False},
        {"label_key": "socialbook", "dimension": "utm_source", "value": 20.0,
         "share_of_net": -0.2, "residual": False},
        {"label_key": None, "dimension": None, "value": 0.0, "share_of_net": 0.0, "residual": True},
    ]
    wf_down = {"net_change": -100.0, "steps": steps_down, "key_members": [
        {"dimension": "utm_source", "key": "gsearch"},
        {"dimension": "utm_source", "key": "bsearch"},
        {"dimension": "utm_source", "key": "socialbook"},
    ]}
    labels = {
        "utm_source:gsearch": "gsearch",
        "utm_source:bsearch": "bsearch",
        "utm_source:socialbook": "socialbook",
    }
    sent = waterfall.decomposition_sentence_payload(wf_down, labels=labels)
    assert "offsets" in sent["en"]
    assert "对冲" in sent["zh"]
    assert "socialbook" in sent["en"]
    assert "\u2212" in sent["en"]
    en_off = sent["en"].split("offsets ", 1)[1]
    zh_off = sent["zh"].split("对冲 ", 1)[1]
    assert "socialbook" in en_off
    assert "gsearch" not in en_off and "bsearch" not in en_off
    assert "socialbook" in zh_off
    assert "gsearch" not in zh_off and "bsearch" not in zh_off
    assert "gsearch" in sent["en"].split("offsets", 1)[0]
    assert "bsearch" in sent["en"].split("offsets", 1)[0]

    assert waterfall.moves_against_total(steps_down[0]) is False
    assert waterfall.moves_against_total(steps_down[1]) is False
    assert waterfall.moves_against_total(steps_down[2]) is True

    # Symmetry when net rises.
    steps_up = [
        {"label_key": "gsearch", "dimension": "utm_source", "value": 80.0,
         "share_of_net": 0.8, "residual": False},
        {"label_key": "bsearch", "dimension": "utm_source", "value": 40.0,
         "share_of_net": 0.4, "residual": False},
        {"label_key": "socialbook", "dimension": "utm_source", "value": -20.0,
         "share_of_net": -0.2, "residual": False},
        {"label_key": None, "dimension": None, "value": 0.0, "share_of_net": 0.0, "residual": True},
    ]
    wf_up = {"net_change": 100.0, "steps": steps_up, "key_members": [
        {"dimension": "utm_source", "key": "gsearch"},
        {"dimension": "utm_source", "key": "bsearch"},
        {"dimension": "utm_source", "key": "socialbook"},
    ]}
    sent_up = waterfall.decomposition_sentence_payload(wf_up, labels=labels)
    en_off_up = sent_up["en"].split("offsets ", 1)[1]
    zh_off_up = sent_up["zh"].split("对冲 ", 1)[1]
    assert "socialbook" in en_off_up and "gsearch" not in en_off_up
    assert "socialbook" in zh_off_up and "gsearch" not in zh_off_up
    assert "\u2212" in sent_up["en"]
    assert waterfall.moves_against_total(steps_up[2]) is True
    assert waterfall.moves_against_total(steps_up[0]) is False


def test_helper_is_the_only_sign_rule():
    """Fail if the old share * net < pattern reappears in the package."""
    bad = []
    for path in sorted(PKG.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if "share * net <" in text or "share*net <" in text:
            bad.append(str(path.relative_to(PKG.parent.parent.parent)))
    assert not bad, f"forbidden share*net sign rule in: {bad}"
    assert callable(waterfall.moves_against_total)
    src = (PKG / "waterfall.py").read_text(encoding="utf-8")
    assert "def moves_against_total(" in src
    assert "def _attach_share_of_net(" in src


@pytest.mark.skipif(not os.environ.get("MAVEN_FUZZY_DIR"),
                    reason="MAVEN_FUZZY_DIR not set; synthetic Maven-shaped tests cover A1/A3")
def test_optional_real_maven_folder_readable():
    """When the public Fuzzy Factory folder is available, it is readable (no assertions on private numbers)."""
    folder = Path(os.environ["MAVEN_FUZZY_DIR"])
    assert folder.is_dir()
    expected = {
        "orders.csv", "order_items.csv", "order_item_refunds.csv",
        "website_sessions.csv", "products.csv",
    }
    names = {p.name for p in folder.iterdir() if p.is_file()}
    assert expected <= names or expected <= {n.lower() for n in names}
