"""When every row of an event table is skipped, confirm also says so in `problems` (evidence, one line per language; nothing
is blocked). events_skipped keeps the per-row detail.

The table is the public demo's campaign calendar, edited in a temp copy after init.
"""

import sys
from pathlib import Path

import pandas as pd
import yaml

from aib import intake

INTAKE = Path(__file__).absolute().parent.parent / "demo" / "intake"
sys.path.insert(0, str(INTAKE))
import build_tables  # noqa: E402


def _formed(tmp_path, bad_rows):
    tables = tmp_path / "tables"
    build_tables.main(tables)
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en")
    p = tables / "promotions.csv"
    df = pd.read_csv(p, dtype=str, keep_default_na=False)
    for i in bad_rows:
        df.loc[i, df.columns[1]] = "null"
    df.to_csv(p, index=False)
    return ws, yaml.safe_load((INTAKE / "answers.yaml").read_text(encoding="utf-8")), len(df)


def test_a_whole_event_table_skipped_is_said_in_problems(tmp_path):
    ws, answers, n = _formed(tmp_path, range(2))
    out = intake.confirm(ws, answers)
    assert len([s for s in out["intake"]["events_skipped"] if s.get("table") == "promotions"]) == n
    said = [p for p in out["problems"] if "promotions" in p]
    assert len(said) == 2 and any(str(n) in p for p in said)


def test_one_skipped_row_of_several_adds_no_problem_line(tmp_path):
    ws, answers, n = _formed(tmp_path, [0])
    out = intake.confirm(ws, answers)
    assert n >= 2
    assert not [p for p in out["problems"] if "promotions" in p]
