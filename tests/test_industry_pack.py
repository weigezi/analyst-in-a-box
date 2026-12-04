"""C2: industry packs — mid-probe card options; apply only after user select."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pandas as pd
import yaml

from aib import explore

ROOT = Path(__file__).resolve().parent.parent
UNDERSTANDING = ROOT / "tests" / "fixtures" / "understanding"


def _travel_df():
    return pd.read_csv(UNDERSTANDING / "03_travel_bookings" / "data.csv")


def _travel_exploration():
    return yaml.safe_load((UNDERSTANDING / "03_travel_bookings" / "exploration.yaml").read_text(encoding="utf-8"))


def test_travel_like_text_offers_travel_inferred():
    df = _travel_df()
    exp = _travel_exploration()
    ind = explore.infer_industry(df, exp)
    assert "travel" in ind["card_options"]
    assert ind["suggested"] == "travel"


def test_apply_travel_pack_promotes_slots_keeps_other_questions():
    df = _travel_df()
    exp = _travel_exploration()
    packs = explore.load_industry_packs()
    catalog = explore.load_families_catalog()
    before_cols = list(exp["families"]["geography"]["columns"])
    out = explore.apply_industry_pack("travel", exp, packs=packs, families_catalog=catalog)
    geo_cols = out["families"]["geography"]["columns"]
    assert geo_cols[0] == "route"
    assert set(geo_cols) == set(before_cols)
    assert set(out["family_catalog"]) == set(explore.FAMILY_IDS)
    assert out["probe_order"][0] == "time"


def test_no_usable_text_no_forced_industry_default_order():
    df = pd.read_csv(UNDERSTANDING / "10_energy_readings" / "data.csv")
    exp = yaml.safe_load((UNDERSTANDING / "10_energy_readings" / "exploration.yaml").read_text(encoding="utf-8"))
    ind = explore.infer_industry(df, exp)
    assert ind["suggested"] is None
    assert explore.default_probe_order() == explore.load_industry_packs()["generic"]["family_order"]


def test_unset_industry_does_not_apply_pack():
    exp = deepcopy(_travel_exploration())
    packs = explore.load_industry_packs()
    order_before = list(exp["families"]["geography"]["columns"])
    untouched = explore.apply_industry_pack(None, exp, packs=packs)
    assert untouched["families"]["geography"]["columns"] == order_before
    assert "pack_promoted" not in untouched["families"]["geography"]
    unset = explore.apply_industry_pack("none / not sure", exp, packs=packs)
    assert unset["families"]["geography"]["columns"] == order_before