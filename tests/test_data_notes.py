"""Audit items 2 to 5 and the stranger test: what the data looks like is said in the report, never guessed away.

Synthetic data only. Each test plants one defect and checks that it is named with its count or share.
"""

import numpy as np
import pandas as pd
import yaml

from aib.run import run
from aib.workspace import Workspace

import synth

WEEK = {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": "yoy"}


def make(tmp_path, df, **kw):
    return Workspace(synth.workspace(tmp_path, df, **kw))


def base_orders(seed=7, per_day=40, **kw):
    return synth.orders(seed=seed, per_day=per_day, start="2025-06-01", end="2026-10-25", **kw)


def check(s, name):
    return next(c for c in s["quality"]["checks"] if c["check"] == name)


def note(s, kind):
    return next((n for n in s["quality"].get("notes", []) if n["note"] == kind), None)


# ---------- item 2: monthly data, weekly window ----------

def monthly_workspace(tmp_path, identity=True):
    df = base_orders(per_day=3)
    df["order_date"] = pd.to_datetime(df["order_date"]).dt.strftime("%Y-%m-01")
    root = synth.workspace(tmp_path, df)
    if not identity:
        m = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
        m["identities"] = []
        (root / "model.yaml").write_text(yaml.safe_dump(m), encoding="utf-8")
    return Workspace(root)


def test_monthly_source_with_a_weekly_window_and_an_identity_says_so_instead_of_nan(tmp_path):
    from aib import quality
    from aib.workspace import window
    ws = monthly_workspace(tmp_path)
    cur = window("2026-10-19", "2026-10-25")
    base = window("2025-10-20", "2025-10-26")
    msg = quality.monthly_mismatch(ws, "revenue", cur, base)
    assert msg is not None and "monthly" in msg and "whole months" in msg




def test_monthly_source_with_whole_months_is_not_flagged_as_monthly_mismatch(tmp_path):
    from aib import quality
    from aib.workspace import window
    ws = monthly_workspace(tmp_path, identity=False)
    cur = window("2026-09-01", "2026-09-30")
    base = window("2025-09-01", "2025-09-30")
    assert quality.monthly_mismatch(ws, "revenue", cur, base) is None
    q = quality.assess(ws, "revenue", base, cur, {}, jump_lookback_weeks=4, top_rows=3)
    src = next(x for x in q["checks"] if x["check"] == "row_ratio")["sources"][0]
    assert src["monthly"] is True and src["whole_months"] is True


# ---------- item 3: a blank dimension value ----------



# ---------- item 4: blank cells in a summed amount ----------



def test_no_blank_amounts_means_no_note(tmp_path):
    from aib import quality
    from aib.workspace import window
    ws = make(tmp_path, base_orders())
    cur = window("2026-10-19", "2026-10-25")
    base = window("2025-10-20", "2025-10-26")
    notes = quality.data_notes(ws, ["revenue"], base, cur, {})
    assert not any(n.get("blank_current", 0) > 0 or n.get("blank_base", 0) > 0 for n in notes)


# ---------- item 5: a summed column that looks like a rate or a stock ----------







# ---------- stranger test: zero-night and zero-rate rows ----------

