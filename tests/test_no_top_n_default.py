"""No script decides "look at the first N": keep is given by the caller, not defaulted (card 8b).

Pure fictional data. Groups:
(a) the parameter waterfall_top_enums is gone (defaults, demo rules, narrative, every reader);
(b) distribution_and_residual has no numeric default: without keep every item stays, rest is empty;
(c) a per-dimension detail waterfall over more than 4 values is not cut to 4 when no keep is passed;
(d) keep = 0 or a negative number is an input error (ValueError), in all three keep-taking functions;
(e) a source scan over skills/: no numeric keep/top default, no hard-written first-4 cut.
"""

from __future__ import annotations

import inspect
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import c4support as c4  # noqa: E402
from aib import defaults, explanation_cells, narrative, waterfall
from aib.ops import additive
from aib.workspace import Workspace

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
BASE, CUR, pair, write_ws = c4.BASE, c4.CUR, c4.pair, c4.write_ws

# seven fictional groups, distinct sizes
_SEVEN = {f"g{i}": (100.0, 100.0 + d) for i, d in enumerate([40, -35, 30, -25, 20, -15, 10])}


def _seven_result():
    return additive.decompose(_SEVEN)


def _non_residual(steps):
    return [st for st in steps if not st.get("residual")]


def _scan_files():
    return sorted(p for p in SKILLS.rglob("*") if p.is_file() and p.suffix in (".py", ".js", ".j2", ".html")
                  and "vendor" not in p.parts and "__pycache__" not in p.parts)


# ---------- (a) waterfall_top_enums is gone everywhere ----------

def test_waterfall_top_enums_is_not_in_defaults():
    assert "waterfall_top_enums" not in defaults.PARAMS


def test_narrative_does_not_read_the_top_enums_param_nor_pass_a_numeric_keep():
    src = inspect.getsource(narrative)
    assert "waterfall_top_enums" not in src and "top_enums" not in src
    assert not re.search(r"\bkeep\b\s*=\s*\d", src)


def test_no_file_under_skills_or_demo_rules_names_waterfall_top_enums():
    hits = [str(p.relative_to(ROOT)) for p in _scan_files() + sorted(SKILLS.rglob("*.md")) +
            sorted((ROOT / "demo").rglob("rules.yaml"))
            if "waterfall_top_enums" in p.read_text(encoding="utf-8", errors="ignore")]
    assert hits == []


# ---------- (b) distribution_and_residual: no numeric default ----------

def test_distribution_and_residual_keep_has_no_numeric_default():
    p = inspect.signature(explanation_cells.distribution_and_residual).parameters["keep"]
    assert p.default is None


def test_distribution_and_residual_without_keep_keeps_all_seven_and_rest_is_empty():
    dist = explanation_cells.distribution_and_residual(_seven_result())
    assert dist["n_groups"] == 7
    assert sorted(x["key"] for x in dist["distribution"]) == sorted(_SEVEN)
    assert dist["residual"]["n_groups"] == 0
    assert dist["residual"]["keys"] == []
    assert dist["residual"]["value"] == pytest.approx(0.0)
    assert dist["residual"]["contribution"] == pytest.approx(0.0)


def test_distribution_and_residual_with_keep_still_merges_by_that_value():
    dist = explanation_cells.distribution_and_residual(_seven_result(), keep=3)
    assert len(dist["distribution"]) == 3
    assert dist["residual"]["n_groups"] == 4


# ---------- (c) a detail waterfall over more than 4 values is not cut to 4 ----------

def _nine_store_ws(tmp_path):
    ds = [50, -45, 40, -35, 30, -25, 20, -15, 10]
    df = pair([{"store": f"st{i}", "amount_base": 100.0, "amount_cur": 100.0 + d} for i, d in enumerate(ds)])
    return Workspace(write_ws(tmp_path, df, explored=False)), len(ds)


def test_detail_waterfall_without_keep_lists_every_value_not_four(tmp_path):
    ws, n = _nine_store_ws(tmp_path)
    out = waterfall.waterfalls_for_dimensions(ws, "amount", BASE, CUR, {}, ["store"])
    assert len(out) == 1
    steps = out[0]["steps"]
    assert len(_non_residual(steps)) == n and n > 4
    assert steps[-1]["residual"] is True and steps[-1]["others"] == 0
    assert out[0]["parts_closed"] is True


# ---------- (d) keep = 0 or negative is an input error ----------

@pytest.mark.parametrize("bad", [0, -1, -4])
def test_distribution_and_residual_rejects_zero_and_negative_keep(bad):
    with pytest.raises(ValueError):
        explanation_cells.distribution_and_residual(_seven_result(), keep=bad)


@pytest.mark.parametrize("bad", [0, -1, -4])
def test_contribution_steps_rejects_zero_and_negative_keep(bad):
    with pytest.raises(ValueError):
        waterfall.contribution_steps(_seven_result(), dimension="g", keep=bad)


@pytest.mark.parametrize("bad", [0, -1])
def test_waterfalls_for_dimensions_rejects_zero_and_negative_keep(tmp_path, bad):
    ws, _ = _nine_store_ws(tmp_path)
    with pytest.raises(ValueError):
        waterfall.waterfalls_for_dimensions(ws, "amount", BASE, CUR, {}, ["store"], keep=bad)


# ---------- (e) source scan over the whole skills/ tree ----------

# a numeric default or numeric argument on a parameter that means "how many to keep / list"
_NUMERIC_KEEP = re.compile(r"\b(keep|top|top_n|topn|n_top|first|head_n|max_items)\w*\s*(:\s*[\w |\[\]]+)?=\s*-?\d")
# a hard-written cut of the first four: x[:4], x[0:4], .head(4), nlargest(4, ..), islice(.., 4)
_FIRST_N_CUT = re.compile(r"\[\s*(0\s*)?:\s*4\s*\]|\.head\(\s*4\s*\)|nlargest\(\s*4\b|nsmallest\(\s*4\b|islice\([^)]*,\s*4\s*\)")
# slices of a ranking / list-of-groups variable by a number, whatever the number is
_RANKED_SLICE = re.compile(r"\b(segs|ranked|rows|steps|items|segments|enums|top|main|order\w*|sorted\w*)\[\s*(0\s*)?:\s*\d+\s*\]")


def _py_lines():
    for p in _scan_files():
        if p.suffix != ".py":
            continue
        for no, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("#", 1)[0]
            if code.strip():
                yield p, no, code


def test_no_numeric_keep_or_top_default_anywhere_under_skills():
    hits = [f"{p.name}:{no}: {code.strip()}" for p, no, code in _py_lines() if _NUMERIC_KEEP.search(code)]
    assert hits == []


def test_no_hard_written_first_n_cut_under_skills():
    hits = [f"{p.name}:{no}: {code.strip()}" for p, no, code in _py_lines()
            if _FIRST_N_CUT.search(code) or _RANKED_SLICE.search(code)]
    assert hits == [], "a hard-written 'first N' cut; the count must come from the caller"


def test_scan_patterns_catch_the_old_spellings():
    for old in ("def f(result, keep: int = 4)", "keep=4", "top = 4", "top_n: int = 4"):
        assert _NUMERIC_KEEP.search(old), old
    for old in ("ranked[:4]", "x[0:4]", "df.head(4)", "heapq.nlargest(4, xs)", "islice(xs, 4)"):
        assert _FIRST_N_CUT.search(old), old
    assert _RANKED_SLICE.search("main, rest = ranked[:keep], ranked[keep:]") is None
    assert _RANKED_SLICE.search("steps[:3]")
