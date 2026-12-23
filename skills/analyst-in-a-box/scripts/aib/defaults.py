"""Named params every new workspace starts with.

Judging thresholds, decision tables, and quality_* thresholds were removed in card 2.
Intake params stay for the intake track.
"""

from __future__ import annotations

import copy

EXAMPLE = "example default, waiting for the user to confirm"


def _p(value, ref=None, note=None):
    src = {"kind": "document", "ref": ref} if ref else {"kind": "demo_setting", "note": note or EXAMPLE}
    return {"value": value, "source": src, "status": "confirmed" if ref else "proposed"}


PARAMS = {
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
