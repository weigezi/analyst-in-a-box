"""Parent and child tables: when the rows of one table add up to the totals of another that it points at, the
parent is the table to analyse, and the user sees both options with the evidence.

Every table is invented here (seed 11); nothing is read from outside tmp_path.
"""

import json

import numpy as np
import pandas as pd
import pytest

from aib import intake
from aib.workspace import Workspace


def _rng():
    return np.random.default_rng(11)


def _shop(honest=True, n_sessions=2000, n_orders=600, one_to_one=False):
    """sessions (channel) <- orders (one amount per order) <- items (one price per item).
    honest: the item prices of an order add up to the order's amount. Otherwise the two are unrelated."""
    rng = _rng()
    sid = np.arange(1, n_sessions + 1)
    started = pd.Timestamp("2025-01-01") + pd.to_timedelta(rng.integers(0, 90 * 24 * 60, n_sessions), unit="m")
    sessions = pd.DataFrame({"session_id": sid, "started_at": started,
                             "channel": rng.choice(["search", "social", "direct"], n_sessions)})
    pick = rng.choice(sid, n_orders, replace=False)
    placed = sessions.set_index("session_id").loc[pick, "started_at"].values + pd.to_timedelta(rng.integers(1, 30, n_orders), unit="m")
    oid = np.arange(1, n_orders + 1)
    per = np.ones(n_orders, dtype=int) if one_to_one else rng.choice([1, 2, 3], n_orders, p=[0.7, 0.25, 0.05])
    items = pd.DataFrame({"item_id": np.arange(1, per.sum() + 1), "order_id": np.repeat(oid, per),
                          "placed_at": np.repeat(placed, per), "price": rng.uniform(5, 90, per.sum()).round(2),
                          "sku": rng.choice(list("ABCD"), per.sum())})
    amount = items.groupby("order_id").price.sum().round(2).reindex(oid).values if honest else rng.uniform(5, 200, n_orders).round(2)
    orders = pd.DataFrame({"order_id": oid, "session_id": pick, "placed_at": placed, "amount": amount})
    return {"sessions": sessions, "orders": orders, "items": items}


def _init(tmp_path, frames, main=None):
    folder = tmp_path / "tables"
    folder.mkdir(exist_ok=True)
    for name, df in frames.items():
        df.to_csv(folder / f"{name}.csv", index=False)
    return intake.init([folder], tmp_path / "ws", lang="en", main=main)


def _q(d, qid):
    return next(q for q in d["questions"] if q["id"] == qid)


def _answer_all(d, amounts, dims, order_id, main="orders"):
    """Every answer written out: the other tables are lookups, every link is confirmed, the named numbers are amounts."""
    ans = {"main_table": main, "measure_columns": sorted(amounts), "measure_roles": {c: "amount" for c in amounts},
           "date_column": "placed_at", "dimensions": dims, "order_id": order_id}
    for n in d["tables"]:
        if n != main:
            ans[f"kind:{n}"] = "lookup"
    real = {("orders", "session_id", "sessions", "session_id"), ("items", "order_id", "orders", "order_id")}
    if main == "orders":
        real.discard(("items", "order_id", "orders", "order_id"))   # not needed to cut by channel: not confirmed
    for lk in d["links"]:
        key = (lk["left_table"], lk["left_column"], lk["right_table"], lk["right_column"])
        ans[intake._link_id(lk)] = "yes" if key in real else "no"
    return ans


def _draft(tmp_path):
    return json.loads((tmp_path / "ws" / "draft.json").read_text(encoding="utf-8"))


# ---------- one table goes through the same intake as many ----------

def _one_table():
    rng = _rng()
    n = 400
    return pd.DataFrame({"day": (pd.Timestamp("2025-01-01") + pd.to_timedelta(rng.integers(0, 120, n), unit="D")).strftime("%Y-%m-%d"),
                         "order_id": np.arange(n), "amount": rng.uniform(5, 90, n).round(2),
                         "state": rng.choice(["done", "void"], n, p=[0.8, 0.2])})


def test_a_single_file_gets_the_same_questions_as_a_folder(tmp_path, capsys):
    from aib import cli
    f = tmp_path / "sales.csv"
    _one_table().to_csv(f, index=False)
    assert cli.main(["init", str(f), "--workspace", str(tmp_path / "ws"), "--lang", "en"]) == 0
    capsys.readouterr()
    d = _draft(tmp_path)
    ids = [q["id"] for q in d["questions"]]
    assert d["kind"] == "tables" and d["main"] == "sales"
    assert "reversal_column" in ids and "main_table" in ids




# ---------- the suggestion ----------









# ---------- when the parent must not be preferred ----------





# ---------- an answer that differs from the suggestion ----------





def test_an_answer_for_a_table_that_does_not_exist_names_the_tables(tmp_path):
    d = _init(tmp_path, _shop())
    bad = _answer_all(d, {"amount"}, ["channel"], "order_id")
    bad["main_table"] = "nothing"
    with pytest.raises(ValueError, match="orders"):
        intake.confirm(tmp_path / "ws", bad)


# ---------- how many links the channel needs ----------

def _by_channel(frames, value, via_orders):
    m = frames["items"].merge(frames["orders"][["order_id", "session_id"]], on="order_id") if via_orders else frames["orders"]
    return m.merge(frames["sessions"][["session_id", "channel"]], on="session_id").groupby("channel")[value].sum()


def test_revenue_by_channel_from_the_parent_needs_one_link(tmp_path):
    frames = _shop()
    d = _init(tmp_path, frames)
    ws = tmp_path / "ws"
    r = intake.confirm(ws, _answer_all(d, {"amount"}, ["channel"], "order_id"))
    assert [j["source"] for j in r["intake"]["joins"]] == ["sessions"]
    W = Workspace(ws)
    w = (frames["orders"].placed_at.min().date(), frames["orders"].placed_at.max().date())
    got = {c: W.total("amount", w, {"channel": c}) for c in ("search", "social", "direct")}
    assert got == pytest.approx(_by_channel(frames, "amount", False).to_dict())
    assert sum(got.values()) == pytest.approx(frames["orders"].amount.sum())


def test_revenue_by_channel_from_the_detail_table_needs_two_links_and_still_adds_up(tmp_path):
    frames = _shop()
    d = _init(tmp_path, frames)
    ws = tmp_path / "ws"
    r = intake.confirm(ws, _answer_all(d, {"price"}, ["channel"], "item_id", main="items"))
    assert [j["source"] for j in r["intake"]["joins"]] == ["orders", "sessions"]
    W = Workspace(ws)
    w = (frames["items"].placed_at.min().date(), frames["items"].placed_at.max().date())
    got = {c: W.total("price", w, {"channel": c}) for c in ("search", "social", "direct")}
    assert got == pytest.approx(_by_channel(frames, "price", True).to_dict())
    assert sum(got.values()) == pytest.approx(frames["items"].price.sum())


# ---------- a chosen dimension is never dropped without saying so ----------

def test_a_dimension_that_no_link_reaches_comes_back_as_a_problem_in_plain_words(tmp_path):
    frames = _shop()
    d = _init(tmp_path, frames)
    ans = _answer_all(d, {"amount"}, ["channel"], "order_id")
    ans["link:orders.session_id>sessions.session_id"] = "no"
    r = intake.confirm(tmp_path / "ws", ans)
    assert r["dimensions"] == []
    assert len(r["problems"]) == 1 and "channel" in r["problems"][0] and "orders" in r["problems"][0]




def test_a_reachable_dimension_is_not_reported(tmp_path):
    d = _init(tmp_path, _shop())
    r = intake.confirm(tmp_path / "ws", {**_answer_all(d, {"amount"}, ["channel"], "order_id")})
    assert r["problems"] == [] and r["dimensions"] == ["channel"]
