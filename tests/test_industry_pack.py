"""C2: the default family order still reads the generic pack file (route.py waits for card 2 to drop it)."""

from __future__ import annotations

from aib import explore


def test_default_probe_order_reads_generic_pack_file():
    assert explore.default_probe_order() == explore.load_industry_packs()["generic"]["family_order"]
