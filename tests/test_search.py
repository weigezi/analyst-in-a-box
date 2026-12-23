"""v0.2 items 2 and 3: tell noise from a cause, and choose which dimension to cut instead of a fixed order."""

import datetime as dt
import sys
from pathlib import Path

import pytest

from aib import search
from aib.run import run
from aib.workspace import Workspace

sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402


@pytest.fixture(scope="module")
def noise_ws(tmp_path_factory):
    root = tmp_path_factory.mktemp("noise")
    return Workspace(synth.workspace(root, synth.orders(seed=7)))


def weeks(n, end=dt.date(2026, 10, 25)):
    for i in range(n):
        e = end - dt.timedelta(days=7 * i)
        yield [(e - dt.timedelta(days=6)).isoformat(), e.isoformat()]






def test_run_of_days_is_held_to_a_two_test_bar():
    one = search.p_for_z(3.0)
    assert abs(search.p_for_z(search.z_for_p(2 * one, -3.0)) - 2 * one) < 1e-9
    assert -3.0 < search.z_for_p(2 * one, -3.0) < -2.7




def test_every_segment_reports_its_own_z_and_size(noise_ws):
    s = run(noise_ws, {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": "yoy", "mode": "fixed",
                       "dimensions": ["channel"]}, write=False)
    seg = s["cuts"][0]["result"]["segments"]
    assert all("z" in x and "n" in x for x in seg)
    assert all(x["n"] > 0 for x in seg)


def test_excess_over_an_even_split():
    assert search.excess(0.5, 2) == 0.0
    assert search.excess(1.0, 2) == 1.0
    assert search.excess(0.55, 3) == pytest.approx((0.55 - 1 / 3) / (1 - 1 / 3))


def test_js_divergence_is_zero_for_identical_and_symmetric():
    assert search.js([0.5, 0.5], [0.5, 0.5]) == 0
    assert search.js([0.9, 0.1], [0.1, 0.9]) == pytest.approx(search.js([0.1, 0.9], [0.9, 0.1]))
    assert search.js([1, 0], [0, 1]) == pytest.approx(1.0)


@pytest.fixture(scope="module")
def cross_ws(tmp_path_factory):
    """One cause, visible on two dimensions: channel b in region y loses 80% of orders from 2026-10-12."""
    root = tmp_path_factory.mktemp("cross")
    df = synth.orders(seed=3, effects=[{"where": {"channel": "b", "region": "y"}, "start": "2026-10-12", "orders": 0.2}])
    return Workspace(synth.workspace(root, df))


def test_one_cause_on_two_dimensions_is_reported_once(cross_ws):
    s = run(cross_ws, {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": "yoy"}, write=False)
    leaves = [x for x in s["slots"] if x.get("leaf", True)]
    assert len(leaves) == 1, [x["id"] for x in s["slots"]]
    ids = leaves[0]["id"]
    assert "channel=b" in ids and "region=y" in ids
    assert any(c.get("role") == "cross_check" for c in s["cuts"])




def test_depth_is_bounded(cross_ws):
    s = run(cross_ws, {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": "yoy"}, write=False)
    assert max(len(c["path"]) for c in s["cuts"]) < 3


