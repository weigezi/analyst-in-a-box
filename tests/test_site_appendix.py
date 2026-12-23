"""Site appendix HTML must render under StrictUndefined when gate checks omit status."""

import shutil
import sys
from pathlib import Path

import pytest

import datetime as dt

from aib import calc, checks as aib_checks
from aib.workspace import Workspace

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "demo" / "store"
SITE = ROOT / "site"


@pytest.fixture
def demo(tmp_path):
    dst = tmp_path / "workspace"
    shutil.copytree(
        DEMO / "workspace",
        dst,
        ignore=shutil.ignore_patterns("runs", "regressions", "corrections.jsonl", "docs"),
    )
    return Workspace(dst)


def _make_env():
    sys.path.insert(0, str(SITE / "vendor"))
    sys.path.insert(0, str(SITE))
    import build  # noqa: E402

    return build.make_env()


def _check_rows(ws):
    """The self-check rows the appendix lists, from the new closure tools (calc output -> check tool): numbers only.

    The old run state (aib.run.run, now retired) built these with a gate status; the closure tools give got / want /
    gap / closed, so a row is just its name, whether it closed, and no `status` key at all."""
    cur = (dt.date(2026, 10, 19), dt.date(2026, 10, 25))
    base = (dt.date(2025, 10, 20), dt.date(2025, 10, 26))
    seg = ws.segments("revenue", "channel", base, cur)
    out = calc.run_kind("add", [{"维度": "channel", "维度值": k, "基期": b, "当期": c} for k, (b, c) in seg.items()])
    closes = aib_checks.every_decomposition_closes(
        [{"label": "add:channel", "closed": out["closed"], "closure_gap": out["closure_gap"]}])
    shares = aib_checks.contribution_shares_sum_to_100pct(shares=[r["贡献度"] for r in out["rows"]])
    chart = aib_checks.main_chart_adds_up(
        net_change=out["总变化量"], steps=[{"value": r["变化量"]} for r in out["rows"]])
    return [
        {"check": "every_decomposition_closes", "pass": closes["closed"], "tier": "wrong"},
        {"check": "contribution_shares_sum_to_100pct", "pass": shares["closed"], "tier": "wrong"},
        {"check": "main_chart_adds_up", "pass": chart["closed"], "tier": "wrong"},
    ]


def test_appendix_renders_when_demo_checks_omit_status(demo):
    """The demo's closure checks carry no `status` key; the appendix must still build under StrictUndefined."""
    rows = _check_rows(demo)
    assert rows and all(r["pass"] for r in rows), "the demo's breakdown must close"
    assert all("status" not in c for c in rows), "the closure tools give no gate status"

    env = _make_env()
    v = {
        "q": {"robust_z": 0.0},
        "z_line": 2.0,
        "formula": None,
        "onset": {},
        # The retired run's data-quality gate (status / level per check) is not produced any more; the list the
        # appendix loops over is empty here. Coverage gap: the template's data-check rows are not rendered by this test.
        "quality": {"checks": []},
        "checks": rows,
    }
    html = env.get_template("_appendix.html.j2").render(
        v=v, zh=False, data={"meta": {"git_head": "test"}}
    )
    assert "r-appendix" in html
    assert "Self-checks before the report goes out" in html
    assert "3 of 3 pass" in html
    assert "class=\"skip\"" not in html


def _undefined_error():
    sys.path.insert(0, str(SITE / "vendor"))
    import jinja2

    return jinja2.UndefinedError


@pytest.mark.xfail(
    strict=True,
    raises=_undefined_error(),
    reason="known gap, site layer: _appendix.html.j2 reads c.status / c.level from every quality check; the real "
           "quality.assess output has neither (UndefinedError: 'dict object' has no attribute 'status')",
)
def test_appendix_renders_with_real_quality_assess_output(demo):
    """The appendix's data-check rows read `status` and `level` from every entry of `quality.checks`. The real
    quality.assess output has neither, so rendering it fails under StrictUndefined. The template belongs to the site
    layer and is not changed here; this test keeps the gap visible (it must start failing, as an unexpected pass,
    the day the template is fixed, and then the marker comes off)."""
    from aib import quality

    cur = (dt.date(2026, 10, 19), dt.date(2026, 10, 25))
    base = (dt.date(2025, 10, 20), dt.date(2025, 10, 26))
    real = quality.assess(demo, "revenue", base, cur, {}, jump_lookback_weeks=8, top_rows=5)
    assert real["checks"], "quality.assess must return its checks"
    assert all("status" not in c and "level" not in c for c in real["checks"])

    v = {"q": {"robust_z": 0.0}, "z_line": 2.0, "formula": None, "onset": {}, "quality": real,
         "checks": _check_rows(demo)}
    html = _make_env().get_template("_appendix.html.j2").render(
        v=v, zh=False, data={"meta": {"git_head": "test"}})
    assert "r-appendix" in html

