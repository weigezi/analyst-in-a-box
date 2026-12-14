"""Test: ratio decomposition must handle segments with numerator but zero denominator.

Bug F2: When a segment has a numerator in one period but zero denominator (e.g., refunds
attributed to orders from an earlier period), its contribution was computed as 0 because
weight = denominator / total_denominator = 0. But the total ratio still includes this
numerator, causing the parts to not sum to the total change.

This test uses fabricated data to verify the fix.
"""

import math

import pytest

from aib.ops import divisive


def approx(x, y, rel_tol=1e-9):
    return math.isclose(x, y, rel_tol=rel_tol, abs_tol=1e-12)


class TestDivisiveMissingDenominator:
    """Segments with numerator but zero denominator must be handled correctly."""

    def test_numerator_without_denominator_in_current_period(self):
        """A segment has num_cur > 0 but den_cur = 0.

        Fabricated scenario: "refunds" segment has numerator in current period (refund
        amount) but 0 denominator (no new orders in current period to attribute to).

        Base period: total N=100, D=1000, R=0.10
        Current period: total N=115, D=1000, R=0.115

        Segment breakdown (num_base, den_base, num_cur, den_cur):
        - normal: (90, 900, 100, 1000) - has both num and den in both periods
        - refunds: (10, 100, 15, 0) - has num_cur=15 but den_cur=0

        Hand calculation:
        - D0 = 900 + 100 = 1000
        - D1 = 1000 + 0 = 1000
        - N0 = 90 + 10 = 100
        - N1 = 100 + 15 = 115
        - R0 = 100/1000 = 0.10
        - R1 = 115/1000 = 0.115
        - dR = R1 - R0 = 0.015

        The refunds segment contributes to the numerator (15) but has no denominator.
        Its contribution to the total rate change must be accounted for, not set to 0.
        The contribution is num_cur / D1 = 15 / 1000 = 0.015 (minus its base contribution).
        """
        segments = {
            "normal": (90, 900, 100, 1000),
            "refunds": (10, 100, 15, 0),
        }

        result = divisive.decompose(segments, mode="three_term")

        D0 = 900 + 100
        D1 = 1000 + 0
        N0 = 90 + 10
        N1 = 100 + 15
        R0 = N0 / D0
        R1 = N1 / D1
        dR = R1 - R0

        assert approx(result["rate_base"], R0), f"rate_base should be {R0}"
        assert approx(result["rate_cur"], R1), f"rate_cur should be {R1}"
        assert approx(result["rate_delta"], dR), f"rate_delta should be {dR}"

        assert result["closed"], (
            f"Decomposition must close: closure_gap={result['closure_gap']}, "
            f"structure={result['structure_total']}, rate={result['rate_total']}, "
            f"interaction={result['interaction_total']}"
        )

        seg_totals = {s["key"]: s["total"] for s in result["segments"]}
        sum_of_parts = sum(seg_totals.values())
        assert approx(sum_of_parts, dR), (
            f"Sum of segment totals ({sum_of_parts}) must equal rate_delta ({dR})"
        )

        assert "refunds" in seg_totals, "refunds segment must appear in results"
        assert seg_totals["refunds"] != 0, (
            "refunds segment contribution must not be zero when it has numerator"
        )

    def test_numerator_without_denominator_in_base_period(self):
        """A segment has num_base > 0 but den_base = 0.

        Fabricated scenario: "legacy" segment had 8 units of numerator in base period
        but 0 denominator (orders from even earlier period).

        Segment breakdown (num_base, den_base, num_cur, den_cur):
        - normal: (100, 1000, 100, 1100)
        - legacy: (8, 0, 0, 0) - has num_base=8 but den_base=0, nothing in current

        Hand calculation:
        - D0 = 1000 + 0 = 1000
        - D1 = 1100 + 0 = 1100
        - N0 = 100 + 8 = 108
        - N1 = 100 + 0 = 100
        - R0 = 108 / 1000 = 0.108
        - R1 = 100 / 1100 = 0.0909...
        - dR = R1 - R0 = -0.0171...

        The legacy segment's base numerator contribution is 8/1000 = 0.008.
        """
        segments = {
            "normal": (100, 1000, 100, 1100),
            "legacy": (8, 0, 0, 0),
        }

        result = divisive.decompose(segments, mode="three_term")

        D0 = 1000 + 0
        D1 = 1100 + 0
        N0 = 100 + 8
        N1 = 100 + 0
        R0 = N0 / D0
        R1 = N1 / D1
        dR = R1 - R0

        assert approx(result["rate_base"], R0)
        assert approx(result["rate_cur"], R1)
        assert approx(result["rate_delta"], dR)

        assert result["closed"], (
            f"Decomposition must close: closure_gap={result['closure_gap']}"
        )

        seg_totals = {s["key"]: s["total"] for s in result["segments"]}
        sum_of_parts = sum(seg_totals.values())
        assert approx(sum_of_parts, dR), (
            f"Sum of segment totals ({sum_of_parts}) must equal rate_delta ({dR})"
        )

        assert "legacy" in seg_totals
        assert seg_totals["legacy"] != 0, (
            "legacy segment contribution must not be zero when it has numerator"
        )

    def test_both_periods_have_numerator_without_denominator(self):
        """A segment has numerator in both periods but denominator is 0 in one.

        Fabricated scenario (num_base, den_base, num_cur, den_cur):
        - main: (100, 1000, 100, 1000)
        - adjustments: (5, 50, 10, 0) - had den_base=50, now den_cur=0 but still has num

        Hand calculation:
        - D0 = 1000 + 50 = 1050
        - D1 = 1000 + 0 = 1000
        - N0 = 100 + 5 = 105
        - N1 = 100 + 10 = 110
        - R0 = 105 / 1050 = 0.10
        - R1 = 110 / 1000 = 0.11
        - dR = 0.01
        """
        segments = {
            "main": (100, 1000, 100, 1000),
            "adjustments": (5, 50, 10, 0),
        }

        result = divisive.decompose(segments, mode="three_term")

        D0 = 1000 + 50
        D1 = 1000 + 0
        N0 = 100 + 5
        N1 = 100 + 10
        R0 = N0 / D0
        R1 = N1 / D1
        dR = R1 - R0

        assert approx(result["rate_base"], R0)
        assert approx(result["rate_cur"], R1)
        assert approx(result["rate_delta"], dR)

        assert result["closed"], (
            f"Decomposition must close: closure_gap={result['closure_gap']}"
        )

        seg_totals = {s["key"]: s["total"] for s in result["segments"]}
        sum_of_parts = sum(seg_totals.values())
        assert approx(sum_of_parts, dR)

    def test_two_term_mode_also_closes(self):
        """Two-term mode must also handle missing denominator correctly."""
        segments = {
            "normal": (90, 900, 100, 1000),
            "refunds": (10, 100, 15, 0),
        }

        result = divisive.decompose(segments, mode="two_term")

        D0 = 900 + 100
        D1 = 1000 + 0
        N0 = 90 + 10
        N1 = 100 + 15
        R0 = N0 / D0
        R1 = N1 / D1
        dR = R1 - R0

        assert result["closed"], (
            f"Two-term decomposition must close: closure_gap={result['closure_gap']}"
        )

        seg_totals = {s["key"]: s["total"] for s in result["segments"]}
        sum_of_parts = sum(seg_totals.values())
        assert approx(sum_of_parts, dR)

    def test_relative_mode_also_closes(self):
        """Relative=True and relative=False must both close."""
        segments = {
            "normal": (90, 900, 100, 1000),
            "refunds": (10, 100, 15, 0),
        }

        for rel in (True, False):
            for mode in ("three_term", "two_term"):
                result = divisive.decompose(segments, mode=mode, relative=rel)
                assert result["closed"], (
                    f"mode={mode}, relative={rel} must close: "
                    f"closure_gap={result['closure_gap']}"
                )
