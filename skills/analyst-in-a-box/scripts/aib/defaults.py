"""Named params every new workspace starts with.

Judging thresholds and decision tables were removed in card 2. Intake params stay for
the intake track. Quality check params stay for the quality track (card 3).
"""

from __future__ import annotations

import copy

EXAMPLE = "example default, waiting for the user to confirm"


def _p(value, ref=None, note=None):
    src = {"kind": "document", "ref": ref} if ref else {"kind": "demo_setting", "note": note or EXAMPLE}
    return {"value": value, "source": src, "status": "confirmed" if ref else "proposed"}


def _maint(value, note):
    """A default the project maintainer decided (docs/decisions, 2026-10-31). Still a default: a user may change it."""
    return {"value": value, "source": {"kind": "user", "date": "2026-10-31", "note": "project maintainer decided: " + note},
            "status": "confirmed"}


PARAMS = {
    # quality checks (card 3 / quality.py) — kept so that track still has its params
    "quality_missing_days_max": _p(0, note="Any expected day with no rows makes the data suspect. " + EXAMPLE),
    "quality_duplicate_key_max_share": _p(0.0, note="A declared key is unique by definition."),
    "quality_jump_high": _p(1.8, note="A day with 1.8x the rows of the same weekday's recent median looks loaded twice. " + EXAMPLE),
    "quality_jump_low": _p(0.25, note="A day with a quarter of the usual rows looks partly loaded. " + EXAMPLE),
    "quality_value_jump": _p(5.0, note="A day whose total is 5x (or 1/5) the usual looks like a unit or definition change. " + EXAMPLE),
    "quality_jump_lookback_weeks": _p(8, note="Weeks of the same weekday used as the reference. " + EXAMPLE),
    "quality_row_ratio_max": _p(3.0, note="Rows in one period more than 3x the other is worth a warning. " + EXAMPLE),
    "quality_single_row_max_share": _p(0.2, note="One row carrying 20% of the change is named. " + EXAMPLE),
    "quality_single_row_fail_share": _p(0.5, note="One row carrying half of the change makes the data suspect. " + EXAMPLE),
    "quality_top_rows": _p(5, note="How many extreme rows to list. " + EXAMPLE),
    "quality_top_rows_note_share": _p(0.4, note="When the top quality_top_rows rows together carry at least this share "
                                                "of the change, a data note says so (never a block). " + EXAMPLE),
    "quality_extreme_row_times": _p(20, note="A row is extreme when its effect is at least 20x the median row's. " + EXAMPLE),
    "quality_check_levels": _maint(
        {"key_unique": "block", "calendar_complete": "block", "row_ratio": "block", "daily_value_steady": "block",
         "daily_volume_steady": "warn", "dimension_values_stable": "warn", "no_single_row_dominates": "warn"},
        "Checks that would make the numbers wrong stop the report; the others are named at the top."),
    "quality_blank_note_min_share": _p(0.0, note="Any blank cell in a summed amount is stated with its share. " + EXAMPLE),
    "quality_zero_note_min_share": _p(0.005, note="Rows whose summed amount is exactly 0 are named from half a percent. " + EXAMPLE),
    "quality_stock_min_entities": _p(20, note="A column is called possibly a level only if at least 20 entities appear on two or more dates. " + EXAMPLE),
    "quality_stock_min_share": _p(0.9, note="...and at least 90% of them carry the same value on every date. " + EXAMPLE),
    # intake: how sure the reader must be before it even asks, and what counts as a quote
    "intake_link_ask_min": _p(0.5, note="Two columns are offered as a link only when at least half the rows of one find a "
                                        "match in the other. " + EXAMPLE),
    "intake_link_suggest_min": _p(0.95, note="At or above this share of matching rows the suggested answer is 'yes'. " + EXAMPLE),
    "intake_link_order_min": _p(0.95, note="A child row cannot happen before the row it points to. " + EXAMPLE),
    "intake_link_range_min": _p(0.95, note="The ids a child table uses should spread over (nearly) the whole range of the parent's ids. " + EXAMPLE),
    "intake_small_key_min_rows": _p(3, note="With fewer than 3 rows every column is unique by chance. " + EXAMPLE),
    "intake_id_distinct_share": _p(0.3, note="A whole-number column whose distinct values are at least 30% of the rows reads as an identifier. " + EXAMPLE),
    "measure_id_unique_share": _p(0.95, note="In an event table an integer column is treated as an identifier when at least 95% of its values are distinct. " + EXAMPLE),
    "measure_id_range_ratio": _p(3.0, note="An identifier column's values should be dense in their range. " + EXAMPLE),
    "intake_measure_min_distinct": _p(3, note="A numeric column with fewer than 3 distinct values is a flag or a code. " + EXAMPLE),
    "intake_event_table_max_rows": _p(200, note="Two dates in order on every row make a start and an end only when the table is small. " + EXAMPLE),
    "intake_quote_min_chars": _p(8, note="A quote shorter than this proves nothing about where a claim came from. " + EXAMPLE),
    "intake_grain_match_min": _p(0.99, note="A table with more rows than the table it points at is its detail when sums match. " + EXAMPLE),
    "intake_grain_tolerance": _p(1e-6, note="Relative size of the difference below which two sums count as equal. " + EXAMPLE),
}

# Decision tables removed (card 2 / J02).
TABLES: list = []


def rules() -> dict:
    return {"params": copy.deepcopy(PARAMS), "tables": copy.deepcopy(TABLES)}


def param(ws, name):
    """A param from the workspace, else the default."""
    p = ws.params.get(name)
    return p["value"] if p is not None else PARAMS[name]["value"]
