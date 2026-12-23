"""The event-table branch of confirm reads each row's start and end date. A date that cannot be read is not a crash and
not a silent drop: the row is skipped and listed in events_skipped with the row number and the raw text.

The table is the public demo's campaign calendar, edited in a temp copy after init (the file changed between the read and
the answers). Nothing is read from outside tmp_path and the repository's demo folder.
"""

import sys
from pathlib import Path

import pandas as pd
import yaml

from aib import intake

INTAKE = Path(__file__).absolute().parent.parent / "demo" / "intake"
sys.path.insert(0, str(INTAKE))
import build_tables  # noqa: E402


def _formed(tmp_path, bad_end="null"):
    tables = tmp_path / "tables"
    build_tables.main(tables)
    ws = tmp_path / "ws"
    intake.init([tables], ws, lang="en")
    p = tables / "promotions.csv"
    df = pd.read_csv(p, dtype=str, keep_default_na=False)
    start_col, end_col = df.columns[0], df.columns[1]
    df.loc[0, end_col] = bad_end
    df.to_csv(p, index=False)
    answers = yaml.safe_load((INTAKE / "answers.yaml").read_text(encoding="utf-8"))
    return ws, answers, df, start_col, end_col


def test_an_unreadable_event_date_skips_the_row_and_says_so(tmp_path):
    ws, answers, df, a, b = _formed(tmp_path)
    out = intake.confirm(ws, answers)
    skipped = [s for s in out["intake"]["events_skipped"] if s.get("table") == "promotions"]
    assert len(skipped) == 1 and skipped[0]["row"] == 2
    assert skipped[0]["unreadable_dates"] == [{"column": b, "raw": "null"}]
    assert out["intake"]["events_imported"] >= 1


def test_readable_event_dates_import_as_before(tmp_path):
    ws, answers, df, a, b = _formed(tmp_path, bad_end="2026-02-14")
    out = intake.confirm(ws, answers)
    assert not [s for s in out["intake"]["events_skipped"] if s.get("table") == "promotions"]
