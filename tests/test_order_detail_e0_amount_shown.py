"""Order-level derived dimensions, round 3: what E0 shows before the main measure is chosen. With two amount columns
that both rise with an order's rows, the per-unit proposal shown at E0 divides the one with the larger total (what the
order brings in), not the one that rises most with the rows (a cost per person). confirm then bands the main measure's
column (see test_order_key_and_detail_table.py).

The tables are the invented ones of test_order_key_and_detail_table.py; nothing is read from outside tmp_path.
"""

from test_order_key_and_detail_table import _bookings, _init, _kind, _lines_two_amounts


def test_e0_shows_the_order_amount_not_the_cost_per_person_from_the_detail_table(tmp_path):
    orders, lines, _ = _bookings()
    d = _init(tmp_path, {"orders": orders, "lines": lines})
    r = _kind(d, "detail_ratio")
    assert r["amount_column"] == "rev_a", r["amount_column"]


def test_e0_shows_the_larger_amount_on_a_table_with_many_rows_per_order(tmp_path):
    d = _init(tmp_path, {"lines": _lines_two_amounts()})
    r = _kind(d, "per_key_ratio")
    assert r["amount_column"] == "amt_b", r["amount_column"]
