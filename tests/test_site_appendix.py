"""Site appendix HTML must render under StrictUndefined when gate checks omit status."""

import shutil
import sys
from pathlib import Path

import pytest

from aib.run import run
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


def test_appendix_renders_when_demo_checks_omit_status(demo):
    """Demo questions leave status off every gate check except an explicit skip; the appendix must still build."""
    s = run(
        demo,
        {"metric": "revenue", "current": ["2026-10-19", "2026-10-25"], "base": "yoy"},
        write=False,
    )
    assert s["checks"], "demo run must produce gate checks"
    assert any("status" not in c for c in s["checks"]), (
        "expected at least one check without an explicit status key"
    )

    env = _make_env()
    v = {
        "q": {"robust_z": float(s.get("qualify", {}).get("robust_z") or 0)},
        "z_line": 2.0,
        "formula": None,
        "onset": {},
        "quality": s["quality"],
        "checks": s["checks"],
    }
    html = env.get_template("_appendix.html.j2").render(
        v=v, zh=False, data={"meta": {"git_head": "test"}}
    )
    assert "r-appendix" in html
    assert "Self-checks before the report goes out" in html
    assert "class=\"skip\"" not in html
