"""First use with nothing but a table: profile, ask, confirm, and get a first attribution."""

from pathlib import Path

import pandas as pd

from aib import draft
from aib.run import run
from aib.validate import all_problems
from aib.workspace import Workspace

ORDERS = Path(__file__).resolve().parents[1] / "demo" / "store" / "workspace" / "data" / "orders.csv.gz"


def small_table(tmp_path) -> Path:
    df = pd.read_csv(ORDERS)
    df = df[df["order_date"] >= "2025-09-01"].drop(columns=["cost", "commission"])
    p = tmp_path / "my_shop.csv"
    df.to_csv(p, index=False)
    return p


def test_belongs_to_is_found_from_data():
    df = pd.DataFrame({"city": ["s", "h", "b", "s"], "region": ["e", "e", "n", "e"]})
    assert draft.belongs_to_candidates(df, ["city", "region"]) == [{"child": "city", "parent": "region", "pairs": 3}]


