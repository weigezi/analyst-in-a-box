"""Real data the project has never shaped: the getting-started flow must run end to end and pass its checks.
There is no answer key here, so this tests that it loads and runs, not that the answer is right."""

import shutil
from pathlib import Path

import yaml

from aib import draft
from aib.run import run
from aib.validate import all_problems
from aib.workspace import Workspace

PUBLIC = Path(__file__).resolve().parent.parent / "demo" / "public"


def test_public_data_runs_through_first_use(tmp_path):
    data = tmp_path / "invoices.csv.gz"
    shutil.copy(PUBLIC / "data" / "invoices.csv.gz", data)
    ws_dir = tmp_path / "ws"
    d = draft.init(data, ws_dir, lang="en")
    answers = yaml.safe_load((PUBLIC / "answers.yaml").read_text(encoding="utf-8"))
    asked = {q["id"] for q in d["questions"]}
    assert {"date_column", "order_id", "dimensions"} <= asked
    out = draft.confirm(ws_dir, answers)
    ws = Workspace(ws_dir)
    assert all_problems(ws) == []
    import datetime as dt
    from aib.ops import additive
    from aib.workspace import window
    cur = window("2011-11-28", "2011-12-04")
    base = (cur[0] - dt.timedelta(days=7), cur[0] - dt.timedelta(days=1))
    for dim in list(ws.dimensions)[:2]:
        res = additive.decompose(ws.segments(out["north_star"], dim, base, cur))
        assert res["closed"] is True and res["segments"]
