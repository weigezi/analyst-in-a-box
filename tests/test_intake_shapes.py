"""Intake on tables of other shapes: which table is the main one, two dates in one table, dates spread over
sibling columns, data with no time axis, and files that need cleaning on the way in.

Every table is invented here (seed 7); nothing is read from outside tmp_path.
"""

import numpy as np
import pandas as pd
import pytest
import yaml

from aib import draft, intake
from aib.run import run
from aib.workspace import Workspace, window


def _confirm(ws, ans, **kw):
    """intake.confirm, with main_table named when the folder has only one table (the caller names it; nothing is picked)."""
    import json as _json
    from pathlib import Path as _Path
    ans = dict(ans)
    if "main_table" not in ans:
        tabs = _json.loads((_Path(ws) / "draft.json").read_text(encoding="utf-8"))["tables"]
        if len(tabs) == 1:
            ans["main_table"] = next(iter(tabs))
    return intake.confirm(ws, ans, **kw)


def _rng():
    return np.random.default_rng(7)


def _iso(ts):
    return list(pd.DatetimeIndex(ts).strftime("%Y-%m-%d"))


def _days(rng, n, start="2025-01-01", span=365):
    return _iso(pd.Timestamp(start) + pd.to_timedelta(rng.integers(0, span, n), unit="D"))


def _init(tmp_path, frames, main=None):
    folder = tmp_path / "tables"
    folder.mkdir(exist_ok=True)
    for name, df in frames.items():
        df.to_csv(folder / f"{name}.csv", index=False)
    return intake.init([folder], tmp_path / "ws", lang="en", main=main)


def _question(d, qid):
    return next(q for q in d["questions"] if q["id"] == qid)


def _values(q):
    return [o["value"] if isinstance(o, dict) else o for o in q["options"]]


def _answers(d, roles, **extra):
    """Answer every role question (skip, unless the column is named in roles) so confirm has what it needs."""
    asked = {q["id"]: roles.get(q["column"], "skip") for q in d["questions"] if q["id"].startswith("role:")}
    offered = [o["value"] for q in d["questions"] if q["id"] == "measure_columns" for o in q["options"]]
    picked = [c for c in offered if roles.get(c, "skip") != "skip"]
    return {**asked, "measure_columns": picked, "measure_roles": {c: roles[c] for c in picked}, **extra}


# ---------- 1. which table is the main one ----------

def _visits_orders_products():
    rng = _rng()
    visits = pd.DataFrame({"date": _days(rng, 2000), "visit_id": np.arange(2000),
                           "user_id": rng.integers(0, 1500, 2000)})
    orders = pd.DataFrame({"date": _days(rng, 300), "order_id": np.arange(300), "visit_id": rng.choice(2000, 300, replace=False),
                           "amount": rng.uniform(5, 500, 300).round(2), "units": rng.integers(1, 6, 300)})
    products = pd.DataFrame({"product_code": [f"P{i}" for i in range(12)], "label": [f"item {i}" for i in range(12)]})
    return {"visits": visits, "orders": orders, "products": products}


def _ints(rng, n, distinct):
    """n integers with exactly `distinct` different values."""
    vals = np.concatenate([np.arange(distinct), rng.integers(0, distinct, n - distinct)])
    return rng.permutation(vals)


# ---------- 2. two dates in one table ----------

def _two_dates(n, measure, first="opened_on", second="closed_on"):
    rng = _rng()
    start = pd.Timestamp("2025-01-01") + pd.to_timedelta(rng.integers(0, 300, n), unit="D")
    df = pd.DataFrame({first: _iso(start), second: _iso(start + pd.to_timedelta(rng.integers(0, 10, n), unit="D")),
                       "ref_no": np.arange(n), "team": rng.choice(["north", "south", "east"], n)})
    if measure:
        df["fee"] = rng.uniform(10, 400, n).round(2)
    return df


def _big_sales():
    rng = _rng()
    return pd.DataFrame({"day": _days(rng, 3000), "amount": rng.uniform(1, 90, 3000).round(2)})


# ---------- 3. dates spread over sibling columns ----------

def _monthly_activity():
    rng = _rng()
    months = pd.period_range("2022-01", "2025-12", freq="M")
    df = pd.DataFrame({"Year": months.year, "Month": months.month, "flights": rng.integers(80, 400, len(months)),
                       "points": rng.uniform(1e3, 9e3, len(months)).round(2)})
    comp = {"name": "year+month", "kind": "year_month", "columns": ["Year", "Month"]}
    return {"table": df, "composite": comp, "periods": months, "freq": "M", "roles": {"points": "amount", "flights": "quantity"},
            "metric": "points", "run": (("2025-03-01", "2025-03-31"), "2025-03")}


def _bookings():
    rng = _rng()
    # every day of the two years has bookings (3 a day, plus a few extra days of spread): a daily table with holes would
    # be stopped by the missing-days check, which is not what this fixture is for
    days = pd.date_range("2024-01-01", periods=731, freq="D")
    when = pd.DatetimeIndex(days.repeat(3))
    df = pd.DataFrame({"arrival_year": when.year, "arrival_month": list(when.month_name()), "arrival_day": when.day,
                       "price": rng.uniform(40, 900, len(when)).round(2)})
    comp = {"name": "arrival_year+arrival_month+arrival_day", "kind": "year_monthname_day",
            "columns": ["arrival_year", "arrival_month", "arrival_day"]}
    return {"table": df, "composite": comp, "periods": when.to_period("D"), "freq": "D", "roles": {"price": "amount"},
            "metric": "price", "run": (("2025-06-01", "2025-06-30"), "2025-06")}


COMPOSITES = {"monthly_activity": _monthly_activity, "bookings": _bookings}


def _confirmed(tmp_path, case):
    d = _init(tmp_path, {"t": case["table"]})
    answers = _answers(d, case["roles"], date_column=f"composite:{case['composite']['name']}")
    _confirm(tmp_path / "ws", answers)
    return d, Workspace(tmp_path / "ws")


NOT_COMPOSITE = {
    "year_without_month": lambda rng, n: {"Year": rng.integers(2023, 2026, n)},
    "month_without_year": lambda rng, n: {"Month": rng.integers(1, 13, n)},
    "year_before_1900": lambda rng, n: {"Year": rng.integers(1800, 1803, n), "Month": rng.integers(1, 13, n)},
    "month_up_to_13": lambda rng, n: {"Year": rng.integers(2023, 2026, n), "Month": rng.integers(1, 14, n)},
    "month_names_not_english": lambda rng, n: {"Year": rng.integers(2023, 2026, n),
                                               "Month": rng.choice(["janvier", "fevrier", "mars", "avril"], n)},
}


@pytest.mark.parametrize("case", NOT_COMPOSITE)
def test_columns_that_only_look_like_a_year_and_month_are_not_a_composite(tmp_path, case):
    rng = _rng()
    df = pd.DataFrame({"day": _days(rng, 300), **NOT_COMPOSITE[case](rng, 300), "amount": rng.uniform(1, 90, 300).round(2)})
    assert _init(tmp_path, {"t": df})["tables"]["t"].get("composite_dates", []) == []


# hour_offset (a single integer column counting up from 0) is not tested: the contract leaves open what the
# offset is relative to, so there is no date to compare the result against.


# ---------- 4. nothing usable ----------

def _snapshot():
    rng = _rng()
    return {"customers": pd.DataFrame({"customer": [f"c{i}" for i in range(500)],
                                       "contract": rng.choice(["monthly", "yearly", "two-year"], 500),
                                       "tenure": rng.integers(1, 72, 500), "charges": rng.uniform(20, 120, 500).round(2)})}


def _ids_only_log():
    rng = _rng()
    return {"page_views": pd.DataFrame({"date": _days(rng, 3000), "view_id": np.arange(3000), "session_id": _ints(rng, 3000, 1500)})}


def _dates_but_no_numbers():
    rng = _rng()
    return {"notes": pd.DataFrame({"date": _days(rng, 300), "author": rng.choice(["ann", "bo", "cy"], 300),
                                   "body": [f"remark {i}" for i in range(300)]})}


NO_AXIS = {"snapshot": _snapshot, "dates_but_no_numbers": _dates_but_no_numbers}


# ---------- 5. reading ----------

def _write_sales(tmp_path, **cols):
    rng = _rng()
    df = pd.DataFrame({"day": _days(rng, 200), "order_id": np.arange(200), **cols})
    df.to_csv(tmp_path / "sales.csv", index=False)
    return df


def test_the_words_none_and_null_stay_text(tmp_path):
    rng = _rng()
    note = rng.choice(["None", "NULL", "late", "gift wrap", "fragile"], 200)
    _write_sales(tmp_path, note=note, amount=rng.uniform(1, 90, 200).round(2))
    df, _ = draft.load_table(tmp_path / "sales.csv")
    assert df["note"].isna().sum() == 0
    assert set(df["note"]) == {"None", "NULL", "late", "gift wrap", "fragile"}


def _dollar_prices(n=200):
    rng = _rng()
    values = rng.uniform(1, 2500, n).round(2)
    text = [f"${v:,.2f}" + (" " if i % 3 == 0 else "") for i, v in enumerate(values)]
    return values, text


def test_header_cells_lose_their_leading_and_trailing_spaces(tmp_path):
    (tmp_path / "sales.csv").write_text(" day ,order_id , amount\n2025-03-01,1,9.5\n2025-03-02,2,7.25\n", encoding="utf-8")
    df, _ = draft.load_table(tmp_path / "sales.csv")
    assert list(df.columns) == ["day", "order_id", "amount"]


# ---------- 6. rows are counted through a key (decided with the owner, 2026-11-03) ----------
# A table with a date and an identifier column but no amount can still be analysed: the metric is the number of
# distinct keys (orders, subscriptions, sessions), never the number of rows, so duplicated rows are not counted twice.
# This replaces the earlier contract that an identifier-only log raises NoTimeAxis.


def test_headers_that_collide_once_trimmed_do_not_break_loading(tmp_path):
    (tmp_path / "t.csv").write_text(" a,a,b\n1,2,3\n4,5,6\n", encoding="utf-8")
    from aib.sources import LOADERS
    df = LOADERS["csv"]({"path": "t.csv"}, tmp_path)
    assert list(df.columns).count("a") == 1 and len(df.columns) == 3


# ---------- 7. blanks, reversals and duplicates (decided with the owner, 2026-11-03) ----------
# A blank amount means the order has no amount: it is left out of the order total used for the average per order,
# so the average is amount over the orders that HAVE an amount. A column that marks cancelled or refunded rows is
# asked about at intake; the rows the user names are left out when the table is loaded, so every number, every check
# and every group size sees the same table.

def _blank_amount_table(rng, n=400, share=0.3):
    amt = rng.normal(60, 9, n).round(2)
    amt[rng.random(n) < share] = np.nan
    return pd.DataFrame({"day": pd.date_range("2025-01-01", periods=n), "order_id": np.arange(n), "amount": amt})


def _status_table(rng, n=300):
    return pd.DataFrame({"day": pd.date_range("2025-01-01", periods=n), "order_id": np.arange(n),
                         "amount": rng.normal(60, 9, n).round(2),
                         "state": rng.choice(["paid", "cancelled", "refunded"], n, p=[0.8, 0.1, 0.1])})


def test_rows_the_user_marks_as_reversed_are_left_out_everywhere(tmp_path):
    rng = _rng()
    df = _status_table(rng)
    ws = tmp_path / "ws"
    df.to_csv(tmp_path / "s.csv", index=False)
    intake.init([tmp_path / "s.csv"], ws, lang="en")
    _confirm(ws, {"date_column": "day", "role:amount": "amount", "order_id": "order_id", "dimensions": ["state"],
                        "reversal_column": "state", "reversal_values:state": ["cancelled", "refunded"]})
    W = Workspace(ws)
    kept = df[df.state == "paid"]
    w = (df.day.min().date(), df.day.max().date())
    assert W.total("amount", w) == pytest.approx(kept.amount.sum())
    assert W.total("id_count", w) == len(kept)
    assert len(W.sources.frame("s")) == len(kept)           # the same table for the checks and the group sizes


def test_leaving_the_reversal_question_unanswered_changes_nothing(tmp_path):
    rng = _rng()
    df = _status_table(rng)
    ws = tmp_path / "ws"
    df.to_csv(tmp_path / "s.csv", index=False)
    intake.init([tmp_path / "s.csv"], ws, lang="en")
    _confirm(ws, {"date_column": "day", "role:amount": "amount", "order_id": "order_id", "dimensions": []})
    assert len(Workspace(ws).sources.frame("s")) == len(df)


def test_the_answer_about_exact_copies_decides_how_rows_are_counted_and_no_row_is_removed(tmp_path):
    rng = _rng()
    base = pd.DataFrame({"day": pd.date_range("2025-01-01", periods=100).repeat(2)[:150],
                         "amount": rng.normal(60, 9, 150).round(2)})
    dup = pd.concat([base, base.iloc[:20]], ignore_index=True)
    dup.to_csv(tmp_path / "l.csv", index=False)
    w = (pd.Timestamp("2025-01-01").date(), pd.Timestamp("2025-12-31").date())
    for choice, rows in (("once", 150), ("every_row", 170), ("unknown", 170)):
        ws = tmp_path / f"ws_{choice}"
        intake.init([tmp_path / "l.csv"], ws, lang="en")
        _confirm(ws, {"date_column": "day", "role:amount": "amount", "order_id": "none", "dimensions": [],
                            "exact_copies": choice})
        W = Workspace(ws)
        assert len(W.sources.frame("l")) == 170                    # nothing is removed at import
        assert W.total("id_count", w) == rows                      # the answer decides the count of rows
        assert W.total("amount", w) == pytest.approx(dup.amount.sum())   # a sum counts every row whatever the answer


# ---------- 8. one type per column, and exact copies counted the same way every time ----------

def test_a_column_that_turns_to_text_late_in_the_file_is_read_with_one_type(tmp_path):
    rows = ["a,b"] + [f"{i},{i % 3}" for i in range(300000)] + ["300000,NA"]     # pandas guesses types block by block, from about 250,000 rows
    (tmp_path / "t.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    from aib.sources import LOADERS
    df = LOADERS["csv"]({"path": "t.csv"}, tmp_path)
    kinds = {type(x).__name__ for x in df["b"].dropna()}
    assert len(kinds) == 1, kinds                                                   # was {'int', 'str'}


def test_the_number_of_exact_copies_does_not_depend_on_how_the_file_is_chunked(tmp_path):
    rng = _rng()
    n = 300000
    df = pd.DataFrame({"k": rng.integers(0, 40, n), "c": rng.integers(0, 3, n).astype(object)})
    df.loc[n - 5, "c"] = "NA"
    df = pd.concat([df, df.iloc[:100]], ignore_index=True)
    df.to_csv(tmp_path / "t.csv", index=False)
    from aib.sources import LOADERS
    whole = pd.read_csv(tmp_path / "t.csv", keep_default_na=False, na_values=[""], low_memory=False).duplicated().sum()
    assert LOADERS["csv"]({"path": "t.csv"}, tmp_path).duplicated().sum() == whole


# ---------- 9. links between tables: numeric keys and dated parents (architect's step 1, 2026-11-03) ----------
# A sessions table has dates and its own key; an orders table points at it with a whole-number session id. Both must be
# offered as a link. A second whole-number column (user_id) that only happens to fall inside the same range of numbers
# must not be suggested: a child cannot happen before its parent.

def _shop(rng, n_sessions=3000, n_orders=500):
    sid = np.arange(1, n_sessions + 1)
    started = pd.Timestamp("2025-01-01") + pd.to_timedelta(rng.integers(0, 90 * 24 * 60, n_sessions), unit="m")
    sessions = pd.DataFrame({"session_id": sid, "started_at": started, "channel": rng.choice(["search", "social", "direct"], n_sessions)})
    pick = rng.choice(sid, n_orders, replace=False)
    placed = sessions.set_index("session_id").loc[pick, "started_at"].values + pd.to_timedelta(rng.integers(1, 30, n_orders), unit="m")
    orders = pd.DataFrame({"order_id": np.arange(n_orders), "session_id": pick, "user_id": rng.integers(1, n_sessions, n_orders),
                           "placed_at": placed, "amount": rng.normal(60, 9, n_orders).round(2)})
    return orders, sessions


def _links_of(d):
    return {(l["left_table"], l["left_column"], l["right_table"], l["right_column"]): l for l in d["links"]}


def test_revenue_can_be_cut_by_a_channel_that_lives_in_the_sessions_table(tmp_path):
    orders, sessions = _shop(_rng())
    d = _init(tmp_path, {"orders": orders, "sessions": sessions})
    ans = {"main_table": "orders", "kind:sessions": "lookup", "link:orders.session_id>sessions.session_id": "yes", "date_column": "placed_at",
           "order_id": "order_id", "dimensions": ["channel"]}
    ans.update({"measure_columns": ["amount"], "measure_roles": {"amount": "amount"}})
    ws = tmp_path / "ws"
    _confirm(ws, ans)
    W = Workspace(ws)
    m = orders.merge(sessions, on="session_id")
    w = (orders.placed_at.min().date(), orders.placed_at.max().date())
    got = {c: W.total("amount", w, {"channel": c}) for c in ("search", "social", "direct")}
    want = m.groupby("channel").amount.sum().to_dict()
    assert got == pytest.approx(want)
    assert sum(got.values()) == pytest.approx(orders.amount.sum())


