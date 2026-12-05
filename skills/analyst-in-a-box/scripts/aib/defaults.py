"""The starting rules every new workspace gets: named params with their source, and the decision tables that read them.

Values marked "example default" are not business knowledge; they are a reasonable place to start and the user
is expected to confirm or change them (`correct` with `set_param`). Values with a document source come from
the literature named in the source.
"""

from __future__ import annotations

import copy

IH = "B. Iglewicz & D. Hoaglin (1993), How to Detect and Handle Outliers, ASQC"
EXAMPLE = "example default, waiting for the user to confirm"


def _p(value, ref=None, note=None):
    src = {"kind": "document", "ref": ref} if ref else {"kind": "demo_setting", "note": note or EXAMPLE}
    return {"value": value, "source": src, "status": "confirmed" if ref else "proposed"}


def _maint(value, note):
    """A default the project maintainer decided (docs/decisions, 2026-10-31). Still a default: a user may change it."""
    return {"value": value, "source": {"kind": "user", "date": "2026-10-31", "note": "project maintainer decided: " + note},
            "status": "confirmed"}


PARAMS = {
    "unusual_z": _p(3.5, IH + ": modified z-scores beyond 3.5 are labelled potential outliers"),
    "unusual_z_low": _p(-3.5, IH + ", applied to the low side"),
    "single_point_min_share": _p(0.5, note="Kept from 0.1 for reading old runs; the cut table now uses single_point_min_excess. " + EXAMPLE),
    "single_point_min_excess": _p(0.25, note="The top group must carry at least 25% more of the movement than an even split "
                                             "(0 = even, 1 = all of it). " + EXAMPLE),
    "single_point_min_excess_no_history": _p(0.6, note="Without a history to judge noise, demand a much clearer single point. " + EXAMPLE),
    "segment_z_min": _p(3.0, note="A group's own change must be this far from its own history (robust z, "
                                  "same method as unusual_z, one notch lower because it is a second test). " + EXAMPLE),
    "segment_z_min_when_unusual": _p(2.0, note="When the whole number is already unusual (or we are inside a group already "
                                               "drilled into), the question is where it came from; a group's own z only has "
                                               "to rule out ordinary noise. " + EXAMPLE),
    "segment_min_n": _p(30, note="Groups with fewer rows than this are not named as a single point. " + EXAMPLE),
    "drill_when_usual": _p(False, note="When the whole number is within its usual range, report and do not drill, unless one "
                                       "group stands out (drill_quiet_total_when_group_stands_out). True drills always. " + EXAMPLE),
    "search_max_depth": _p(3, note="At most three cuts deep. " + EXAMPLE),
    "search_top_k": _p(3, note="Candidates shown per layer. " + EXAMPLE),
    "same_cause_min_share": _p(0.6, note="Two slots are one cause when their shared cell carries at least 60% of each. " + EXAMPLE),
    "shrink_ratio_segments": _p(True, note="Rank ratio groups by empirically-Bayes-shrunk rates (James & Stein 1961; "
                                           "Efron & Morris 1975). " + EXAMPLE),
    "own_share_min": _p(0.5, note="If at least half of the change is our own, break it down internally. " + EXAMPLE),
    "external_slice_min_share": _p(0.5, note="An outside event must touch the slice that carries at least half of the change. " + EXAMPLE),
    "external_size_min_share": _p(0.6, note="At least 60% of that slice's change must fall on the event's days. " + EXAMPLE),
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
                                                "of the change, a data note says so (never a block). The share is "
                                                "sum(row amounts) / change, not each row's true contribution; when it "
                                                "exceeds 100% the note says the ratio is only a reference. " + EXAMPLE),
    "quality_extreme_row_times": _p(20, note="A row is extreme when its effect is at least 20x the median row's; "
                                             "ordinary rows never count, however small the change. " + EXAMPLE),
    "quality_check_levels": _maint(
        {"key_unique": "block", "calendar_complete": "block", "row_ratio": "block", "daily_value_steady": "block",
         "daily_volume_steady": "warn", "dimension_values_stable": "warn", "no_single_row_dominates": "warn"},
        "Checks that would make the numbers wrong stop the report (repeated order ids, whole days missing outside closing "
        "days, a period with no rows to compare); the others are named at the top of the report and the conclusions are "
        "given. daily_value_steady (a day's total several times the usual, as after a unit change) is placed with "
        "'block' by the skill, not by the maintainer's list: it changes every amount after it."),
    "group_stands_out_z": _maint(3.5, "When the whole number is within its usual range, drill only into a group whose own "
                                      "change is at least this far from its own history (robust z; same cut-off as unusual_z)."),
    "drill_quiet_total_when_group_stands_out": _maint(True, "Whole number within its usual range but one group stands far "
                                                            "out from its own past swings: drill into it."),
    "onset_lookback_weeks": _p(8, note="Weeks of daily data searched for the day the main group's gap shifted. " + EXAMPLE),
    "onset_min_shift_sd": _p(2.0, note="A start date is named only when the shift is at least 2 residual sd. " + EXAMPLE),
    "history_skip_misaligned_holidays": _p(True, note="A past period whose two windows hold different holidays is left out "
                                                      "of the history the z-score is judged against, and named. " + EXAMPLE),
    "quality_row_ratio_block": _p(20.0, note="One period with 20x the rows of the other (or none) cannot be compared. " + EXAMPLE),
    "quality_new_value_min_share": _p(0.1, note="A value that appears from nothing while another of similar size disappears, "
                                                "each at least 10% of the total, looks like a rename. " + EXAMPLE),
    # data notes (quality.data_notes): facts about summed columns, shown in the report, never a block
    "quality_blank_note_min_share": _p(0.0, note="Any blank cell in a summed amount is stated with its share; raise this to hide "
                                                 "a share you have accepted. " + EXAMPLE),
    "quality_zero_note_min_share": _p(0.005, note="Rows whose summed amount is exactly 0 (zero nights, a rate of 0) are named from "
                                                  "half a percent of the rows, because they still count as orders and pull "
                                                  "per-order figures down. " + EXAMPLE),
    "quality_stock_min_entities": _p(20, note="A column is called possibly a level (a balance) only if at least 20 customers or "
                                              "products appear on two or more dates. " + EXAMPLE),
    "quality_stock_min_share": _p(0.9, note="...and at least 90% of them carry the same value on every date. " + EXAMPLE),
    # intake: how sure the reader must be before it even asks, and what counts as a quote
    "intake_link_ask_min": _p(0.5, note="Two columns are offered as a link only when at least half the rows of one find a "
                                        "match in the other; below that it is a coincidence of codes, not a link. " + EXAMPLE),
    "intake_link_suggest_min": _p(0.95, note="At or above this share of matching rows the suggested answer is 'yes'; below "
                                             "it 'no'. Only the suggestion: the user answers every link. " + EXAMPLE),
    "intake_link_order_min": _p(0.95, note="A child row cannot happen before the row it points to (an order after its session, a "
                                           "refund after its order). When both tables have dates, a link whose child comes "
                                           "first on more than 5% of matched rows is suggested as 'no': two whole-number columns "
                                           "can overlap by chance, a real parent-child pair does not. " + EXAMPLE),
    "intake_link_range_min": _p(0.95, note="The ids a child table uses should spread over (nearly) the whole range of the parent's "
                                          "ids. Orders pointing at sessions use all of 1..N; orders pointing at the 1.2 million "
                                          "page views of the same shop would use a third of them, and are a coincidence of "
                                          "small whole numbers (measured 1.00 for every real link, and 0.03 to 0.83 for the false ones "
                                          "in the Fuzzy Factory shop: orders.user_id against the session ids reached 0.83). Only for whole-number keys. " + EXAMPLE),
    "intake_small_key_min_rows": _p(3, note="A dated table shorter than 30 rows (four products, each with a launch date) can still be "
                                            "the parent of a column, by a whole-number key. With fewer than 3 rows every column is unique "
                                            "by chance, so none is taken as a key. The id-range test (intake_link_range_min) and the "
                                            "child-not-before-parent test still decide whether the link is suggested; a table with a "
                                            "start and an end date on every row (a campaign) is never a parent. " + EXAMPLE),
    "intake_id_distinct_share": _p(0.3, note="A whole-number column whose distinct values are at least 30% of the rows reads as an "
                                             "identifier (an order, a session, a user), not as an amount: a measure repeats "
                                             "its values far more than that. A heuristic that only decides which tables may be "
                                             "offered as the main one; the user still answers every column. " + EXAMPLE),
    "measure_id_unique_share": _p(0.95, note="In an event table (one row per event), an integer column is treated as an identifier "
                                             "(for counting distinct values) when at least 95% of its values are distinct; below that "
                                             "it may be a quantity that happens to vary. " + EXAMPLE),
    "measure_id_range_ratio": _p(3.0, note="An identifier column's values should be dense in their range: (max - min + 1) / nunique "
                                           "at most this value. A sequence 1..N has ratio 1; scattered integers from a larger space "
                                           "have a higher ratio and are not identifiers. " + EXAMPLE),
    "ratio_proportion_max": _p(1.0, note="A 'part over whole' ratio (both sides are counts, like conversion rate) cannot exceed 1. "
                                         "A value above this in any period or segment fails the ratios_within_bounds check. " + EXAMPLE),
    "intake_measure_min_distinct": _p(3, note="A numeric column with fewer than 3 distinct values is a flag or a code (0/1), not an "
                                              "amount to add up. Same limit: it only steers the offered main table. " + EXAMPLE),
    "intake_event_table_max_rows": _p(200, note="Two dates in order on every row make a start and an end (a campaign, a holiday) "
                                                "only when the table is small or has no amounts; a large table with amounts is a "
                                                "fact table that carries two dates (ordered, shipped). " + EXAMPLE),
    "intake_quote_min_chars": _p(8, note="A quote shorter than this (spaces aside) proves nothing about where a claim came "
                                         "from, so a proposal citing it is refused. " + EXAMPLE),
    # intake: parent and child tables (an order and its items)
    "intake_grain_match_min": _p(0.99, note="A table with more rows than the table it points at is its detail when, for at least "
                                            "99% of the parent's rows, the child's numbers add up (per key) to the parent's "
                                            "number. Two unrelated amounts agree on a row only by construction, so the limit "
                                            "only has to leave room for a few late or corrected rows. The parent is then "
                                            "suggested as the main table; the user answers. " + EXAMPLE),
    "copies_second_number_min_diff": _p(0.05, note="For a metric that depends on whether an exact copy of a row is a second real "
                                                   "record (a count of rows, revenue per row, nights per row), both readings are "
                                                   "computed: copies each, copies once. A second number is shown when they differ "
                                                   "by more than 5%, so the reader sees how much the answer hangs on that "
                                                   "question. Chosen from the hotel revenue-management practice of reporting "
                                                   "bookings with and without duplicate records. " + EXAMPLE),
    "intake_grain_tolerance": _p(1e-6, note="Relative size of the difference below which two sums count as equal. Prices add up "
                                            "to the cent, so a difference above one millionth is a real difference and only "
                                            "float noise is forgiven. " + EXAMPLE),
    "ratio_shows_zero_below": _p(0.00005, note="A rate is printed as a percentage with two decimals, so a rate under 0.005% prints as "
                                               "0.00%. When both periods print that way although the top and the bottom of the "
                                               "ratio are above zero, the bottom is almost certainly a sum of identifiers "
                                               "(session numbers added up) and not a count, so the run stops instead of "
                                               "printing 'fell from 0.00% to 0.00%'. " + EXAMPLE),
    # Explanation-cell judgment (contribution, excess multiple, share change). Thresholds are example
    # defaults only — not calibrated in this change; the three gates stay separate, never one score.
    "finding_min_contribution": _p(0.35, note="Minimum absolute contribution share for an explanation cell to clear the "
                                               "contribution gate. Example default, not calibrated. " + EXAMPLE),
    "finding_min_excess_multiple": _p(1.5, note="Minimum contribution-share / base-period-share (excess multiple). Example "
                                                "default, not calibrated. " + EXAMPLE),
    "finding_min_share_change": _p(0.05, note="Minimum |current share − base share| for the share-change gate. Example "
                                              "default, not calibrated. " + EXAMPLE),
    "finding_excess_near_one_band": _p(0.25, note="Excess multiple within this band of 1.0 counts as 'near 1' (expected from "
                                                   "the base mix). Example default, not calibrated. " + EXAMPLE),
    "finding_large_base_share": _p(0.4, note="A base share at least this large, with excess multiple near 1, is expected and "
                                             "not a finding by itself. Example default, not calibrated. " + EXAMPLE),
    "waterfall_top_enums": _p(4, note="How many enum values a *detail* per-dimension waterfall lists before residual. "
                                       "The main cross-dimension chart uses three-gate key members, not this top-N. " + EXAMPLE),
    "waterfall_compare_dims": _p(3, note="How many dimensions to judge for key members and to keep as detail waterfalls. "
                                          "The main chart is one cross-dimension waterfall, not one per dimension. " + EXAMPLE),
}

TABLES = [
    {"id": "qualify.unusual", "question": {"en": "Is this period unusual against its own history?", "zh": "这一期和自己的历史比，算不算异常？"},
     "inputs": {"robust_z": "qualify.robust_z"}, "hit_policy": "FIRST", "rows": [
         {"when": {"robust_z": {"gte": "param:unusual_z"}}, "then": {"verdict": "unusual_high"}},
         {"when": {"robust_z": {"lte": "param:unusual_z_low"}}, "then": {"verdict": "unusual_low"}},
         {"when": {}, "then": {"verdict": "within_usual_range"}}]},
    {"id": "qualify.market", "question": {"en": "Did the market move us, or did we move ourselves?", "zh": "是大盘带着走，还是自己的问题？"},
     "inputs": {"own_share": "qualify.own_share"}, "hit_policy": "FIRST", "rows": [
         {"when": {"own_share": {"gte": "param:own_share_min"}}, "then": {"verdict": "own", "next": "break_down_internally"}},
         {"when": {"own_share": {"not_null": True}}, "then": {"verdict": "market", "next": "report_market_first"}},
         {"when": {}, "then": {"verdict": "no_market_data"}}]},
    {"id": "stop.cut", "question": {"en": "After a cut, drill into the top segment or stop here?", "zh": "切完这一刀，往第一名下钻，还是停在这一层？"},
     "inputs": {"overall_quiet": "cut.overall_quiet", "top1_beats_quiet": "cut.top1_beats_quiet",
                "context_unusual": "cut.context_unusual", "top1_abs_share": "cut.top1_abs_share",
                "top1_excess": "cut.top1_excess", "top1_abs_z": "cut.top1_abs_z",
                "top1_n": "cut.top1_n", "has_history": "cut.has_history", "order": "cut.order"},
     "hit_policy": "FIRST", "rows": [
         {"when": {"all": [{"overall_quiet": {"eq": True}}, {"top1_beats_quiet": {"eq": False}}]},
          "then": {"action": "stop", "reason": "whole_number_within_usual_range"}},
         {"when": {"top1_n": {"lt": "param:segment_min_n"}}, "then": {"action": "stop", "reason": "top_group_too_small"}},
         {"when": {"all": [{"order": {"eq": "second"}}, {"top1_abs_share": {"gte": "param:single_point_min_share"}},
                           {"top1_excess": {"gte": "param:single_point_min_excess"}}]},
          "then": {"action": "drill", "reason": "single_point"}},
         {"when": {"all": [{"overall_quiet": {"eq": True}}, {"top1_beats_quiet": {"eq": True}},
                           {"top1_excess": {"gte": "param:single_point_min_excess"}},
                           {"top1_abs_share": {"gte": "param:single_point_min_share"}}]},
          "then": {"action": "drill", "reason": "single_point_inside_a_quiet_total"}},
         {"when": {"all": [{"context_unusual": {"eq": True}}, {"top1_abs_share": {"gte": "param:single_point_min_share"}},
                           {"top1_excess": {"gte": "param:single_point_min_excess"}},
                           {"top1_abs_z": {"gte": "param:segment_z_min_when_unusual"}}]},
          "then": {"action": "drill", "reason": "single_point"}},
         {"when": {"all": [{"top1_abs_share": {"gte": "param:single_point_min_share"}},
                           {"top1_excess": {"gte": "param:single_point_min_excess"}},
                           {"top1_abs_z": {"gte": "param:segment_z_min"}}]},
          "then": {"action": "drill", "reason": "single_point"}},
         {"when": {"all": [{"has_history": {"eq": False}}, {"order": {"eq": "first"}},
                           {"top1_excess": {"gte": "param:single_point_min_excess_no_history"}}]},
          "then": {"action": "drill", "reason": "single_point_without_history"}},
         {"when": {}, "then": {"action": "stop", "reason": "spread_or_noise"}}]},
]


def rules() -> dict:
    return {"params": copy.deepcopy(PARAMS), "tables": copy.deepcopy(TABLES)}


def param(ws, name):
    """A param from the workspace, else the default. Missing ones are reported by run as 'defaults used'."""
    p = ws.params.get(name)
    return p["value"] if p is not None else PARAMS[name]["value"]
