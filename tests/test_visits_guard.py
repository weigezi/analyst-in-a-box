"""A ratio built on the visits table is computed from real counts."""

import pytest

from aib.workspace import Workspace
from test_visits import BASE, CUR, _w, answers, conversion_calc, formed, shop  # noqa: F401  (shop is a fixture)

# Removed with its behaviour: test_a_denominator_that_sums_ids_stops_with_a_sentence. It asserted that the retired
# aib.run.run (and `aib run`) stopped with "sum of ids" when a denominator summed identifiers. Stopping a run is gate
# logic the pivot removed, and no script reports it as evidence now (aib check workspace lists no problem for it; the
# ratio comes back as a tiny number). Coverage gap, no replacement.


def test_a_real_ratio_is_calculated(shop):
    """Replaces test_a_real_ratio_is_not_stopped: nothing stops a real ratio, and the calculator closes on it."""
    ws_dir, _ = formed(shop, "ok_guard", answers())
    ws = Workspace(ws_dir)
    rate = ws.total("conversion", _w(CUR))
    assert 0.03 < rate < 0.09
    assert conversion_calc(ws)["closed"] is True
