"""Guard for 'no script decides how many to look at': samples, counter-examples, whole-skills scan, keep types (card 8b, round 2).

Pure fictional data. WHAT THIS GUARD IS: a scan that knows the spellings listed in tests/guard_scan.py. It does not
prove behaviour. A spelling that is not listed there is not caught (see the docstring of guard_scan for the list and
for what is left out on purpose). The behaviour itself is pinned in test_no_top_n_default.py (keep None keeps every
item) and in the keep-type tests at the bottom of this file.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

import c4support as c4  # noqa: E402,F401
import guard_scan as gs
from aib import explanation_cells, waterfall
from aib.ops import additive

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"

# ---------- each spelling gets one fictional fragment; the scan must go red on it ----------

PY_SAMPLES = [
    ("head-int", "rows = df.head(4)\n", "head-call"),
    ("slice-4", "top = ranked[:4]\n", "head-slice"),
    ("slice-spaced", "top = xs[ : 4 ]\n", "head-slice"),
    ("slice-0-4", "top = xs[0:4]\n", "head-slice"),
    ("slice-5", "vals = vals[:5]\n", "head-slice"),
    ("slice-after-call", "top = sorted(xs, key=abs)[:4]\n", "head-slice"),
    ("iloc", "top = df.iloc[:4]\n", "head-slice"),
    ("iloc-2d", "top = df.iloc[:4, 0]\n", "head-slice"),
    ("constant-then-slice", "N = 4\ntop = xs[:N]\n", "head-slice"),
    ("constant-annotated", "LIMIT: int = 6\ntop = xs[:LIMIT]\n", "head-slice"),
    ("nlargest-int", "import heapq\ntop = heapq.nlargest(4, xs)\n", "head-call"),
    ("nlargest-keyword", "top = df.nlargest(n=4, columns='a')\n", "head-call"),
    ("nsmallest-keyword", "top = df.nsmallest(n=3, columns='a')\n", "head-call"),
    ("head-keyword", "rows = df.head(n=4)\n", "head-call"),
    ("head-constant", "N = 4\nrows = df.head(N)\n", "head-call"),
    ("islice", "from itertools import islice\ntop = list(islice(xs, 4))\n", "head-call"),
    ("keep-default", "def f(result, keep: int = 4):\n    return result\n", "count-default"),
    ("keep-default-plain", "def f(result, keep=4):\n    return result\n", "count-default"),
    ("limit-default", "def f(result, limit=4):\n    return result\n", "count-default"),
    ("max-rows-default", "def f(result, *, max_rows=4):\n    return result\n", "count-default"),
    ("top-n-default", "def f(result, top_n: int = 3):\n    return result\n", "count-default"),
    ("keep-keyword-call", "out = g(result, keep=4)\n", "count-keyword"),
    ("limit-keyword-call", "out = g(result, limit=4)\n", "count-keyword"),
    ("keep-assign", "keep = 4\n", "count-assign"),
    ("keep-or-4", "def f(keep=None):\n    n = keep or 4\n    return n\n", "count-or-default"),
    ("keep-ifexp", "def f(keep=None):\n    n = keep if keep is not None else 4\n    return n\n", "count-or-default"),
    ("get-default", "n = params.get('keep', 4)\n", "count-get-default"),
]

TEXT_SAMPLES = [
    ("js-slice-0-4", "const shown = rows.slice(0, 4);\n", "js-head-slice"),
    ("js-slice-tight", "const shown = rows.slice(0,4);\n", "js-head-slice"),
    ("js-slice-const", "const N = 4;\nconst shown = rows.slice(0, N);\n", "js-head-slice"),
    ("js-limit-or", "const n = opts.limit || 4;\n", "js-count-default"),
    ("js-keep-assign", "let keep = 4;\n", "js-count-default"),
    ("template-slice", "{% for r in rows[:4] %}{{ r }}{% endfor %}\n", "tpl-head-slice"),
]


@pytest.mark.parametrize("name,src,kind", PY_SAMPLES, ids=[s[0] for s in PY_SAMPLES])
def test_python_spelling_is_caught(name, src, kind):
    hits = gs.scan_py(src, "sample.py")
    assert hits, f"{name}: not caught"
    assert kind in {h.kind for h in hits}


@pytest.mark.parametrize("name,src,kind", TEXT_SAMPLES, ids=[s[0] for s in TEXT_SAMPLES])
def test_text_spelling_is_caught(name, src, kind):
    hits = gs.scan_text(src, "sample.js")
    assert hits, f"{name}: not caught"
    assert kind in {h.kind for h in hits}


def test_scan_tree_really_reads_js_and_template_files(tmp_path):
    (tmp_path / "a.js").write_text("const shown = rows.slice(0, 4);\n", encoding="utf-8")
    (tmp_path / "b.j2").write_text("{{ rows[:4] }}\n", encoding="utf-8")
    (tmp_path / "c.py").write_text("top = ranked[:4]\n", encoding="utf-8")
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor" / "d.js").write_text("rows.slice(0, 4)\n", encoding="utf-8")
    hits = gs.scan_tree(tmp_path)
    assert sorted(h.file for h in hits) == ["a.js", "b.j2", "c.py"]


def test_the_skills_tree_holds_js_files_that_the_scan_visits():
    js = [p for p in SKILLS.rglob("*.js") if "vendor" not in p.parts]
    assert js, "expected at least one .js file under skills/"


# ---------- legit spellings must stay green ----------

PY_LEGIT = [
    ("year-of-a-date-literal", "year = '2026-12-23'[:4]\n"),
    ("double-quoted-literal", 'prefix = "abcdef"[:3]\n'),
    ("f-string", "year = f'{day}'[:4]\n"),
    ("str-call", "year = str(day)[:4]\n"),
    ("hash-prefix", "tag = digest.hexdigest()[:12]\n"),
    ("isoformat", "day = when.isoformat()[:10]\n"),
    ("bound-from-caller", "def f(xs, keep):\n    return xs[:keep]\n"),
    ("bound-from-caller-expr", "def f(xs, n):\n    return xs[: n + 1]\n"),
    ("tail-from-1", "rest = xs[1:]\n"),
    ("last", "last = xs[-1]\n"),
    ("all-but-last", "xs = xs[:-1]\n"),
    ("keep-none", "def f(result, keep=None):\n    return result\n"),
    ("limit-none", "def f(result, limit=None, top_n=None):\n    return result\n"),
    ("pandas-duplicated", "dup = df.duplicated(cols, keep=False)\n"),
    ("head-no-number", "rows = df.head()\n"),
    ("head-by-caller", "def f(df, n):\n    return df.head(n)\n"),
    ("keep-zero-is-not-a-count", "keep = 0\n"),
    ("keep-or-none", "def f(keep=None):\n    return keep or None\n"),
    ("plain-numbers", "total = 4\nvalue = total + 1\n"),
    ("constant-used-elsewhere-only", "N = 4\nsize = N * 2\n"),
]

TEXT_LEGIT = [
    ("js-slice-from-1", "const rest = rows.slice(1);\n"),
    ("js-slice-by-variable", "const shown = rows.slice(0, n);\n"),
    ("js-slice-middle", "const mid = rows.slice(2, 4);\n"),
    ("js-limit-or-none", "const n = opts.limit || null;\n"),
    ("template-slice-by-variable", "{{ rows[:n] }}\n"),
]


@pytest.mark.parametrize("name,src", PY_LEGIT, ids=[s[0] for s in PY_LEGIT])
def test_legit_python_spelling_stays_green(name, src):
    assert gs.scan_py(src, "legit.py") == []


@pytest.mark.parametrize("name,src", TEXT_LEGIT, ids=[s[0] for s in TEXT_LEGIT])
def test_legit_text_spelling_stays_green(name, src):
    assert gs.scan_text(src, "legit.js") == []


# ---------- the whole skills/ tree ----------

# Known sites that cut a list or a text for a reason that is not "the script picks the first N things to analyse".
# Key: (file under skills/, kind, source text). Every entry has its reason.
_AIB = "analyst-in-a-box/scripts/aib/"
WHITELIST = {
    # month abbreviations and one-letter prefixes of words
    (_AIB + "draft.py", "head-slice", "m[:3]"): "month name -> its three-letter abbreviation",
    (_AIB + "sources.py", "head-slice", "m[:3]"): "month name -> its three-letter abbreviation",
    (_AIB + "draft.py", "head-slice", "t[:1]"): "first letter of a word, to capitalise it",
    # text slugs
    (_AIB + "evolve.py", "head-slice", 're.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:32]'): "length of a file-name slug",
    (_AIB + "findings.py", "head-slice", '_SAFE.sub("_", hint.lower()).strip("_")[:40]'): "length of a file-name slug",
    # pairs and short tuples that are unpacked or joined into a message
    (_AIB + "intake.py", "head-slice", "dates[:2]"): "the two date columns of a table (unpacked as a, b)",
    (_AIB + "intake.py", "head-slice", "best[:3]"): "drops the rank field of a tuple, not a list cut",
    (_AIB + "intake.py", "head-slice", "keys[:3]"): "wording of 'one row per a / b / c' in a question",
    (_AIB + "calc.py", "head-slice", "matched[:2]"): "names the two header sets that clash, in an error message",
    # examples shown to the owner in a question
    (_AIB + "draft.py", "head-slice", "s.dropna().unique()[:5]"): "examples shown in column profile",
    (_AIB + "draft.py", "head-slice", "p['examples'][:3]"): "examples shown in a question",
    (_AIB + "intake.py", "head-slice", 'by[c]["examples"][:3]'): "examples shown in a question",
    (_AIB + "intake.py", "head-slice", 'draft.profile(df[[c]])[0]["examples"][:3]'): "examples shown in a question",
    (_AIB + "quality.py", "head-call", "part[part.duplicated(cols, keep=False)][cols[0]].head(3)"): "examples of duplicated keys in a check note",
    # a sample of rows only to guess a column's type
    (_AIB + "draft.py", "head-call", 's.dropna().astype("int64").astype(str).head(500)'): "type-guess sample",
    (_AIB + "draft.py", "head-call", "s.dropna().astype(str).head(200)"): "type-guess sample",
    (_AIB + "draft.py", "head-call", "words[~words.str.strip().str.lower().isin(MISSING_TEXT)].head(200)"): "type-guess sample",
    (_AIB + "intake.py", "head-slice", 'df[t["number_columns"]].iloc[:200]'): "type-guess sample (whole-number test)",
    # KNOWN, NOT FIXED HERE (other module / other card): the script itself picks the first N. Reported to the lead.
    (_AIB + "card.py", "count-default", "limit=3"): "KNOWN: most_uncertain_items keeps 3 for the confirm card (card/explore module)",
    (_AIB + "card.py", "count-keyword", "most_uncertain_items(model, limit=3)"): "KNOWN: same as above",
    (_AIB + "explore.py", "count-keyword", "most_uncertain_items(model_like, limit=3)"): "KNOWN: same as above",
    (_AIB + "intake.py", "head-slice", "cands[:DERIVED_DIM_MAX]"): "KNOWN: intake keeps the 2 best derived-dimension proposals (DERIVED_DIM_MAX = 2). 已交采集修，采集修好后从白名单删除",
}


def test_every_whitelist_entry_has_a_reason():
    assert all(reason.strip() for reason in WHITELIST.values())


def test_no_unlisted_how_many_spelling_anywhere_under_skills():
    hits = [h for h in gs.scan_tree(SKILLS) if (h.file, h.kind, h.text) not in WHITELIST]
    assert hits == [], "a spelling of 'the script picks the first N' that is not in the whitelist: " + "; ".join(
        f"{h.file}:{h.line} {h.kind} {h.text}" for h in hits)


def test_the_scan_still_sees_the_known_whitelisted_sites():
    seen = {(h.file, h.kind, h.text) for h in gs.scan_tree(SKILLS)}
    assert (_AIB + "card.py", "count-default", "limit=3") in seen
    assert (_AIB + "intake.py", "head-slice", "cands[:DERIVED_DIM_MAX]") in seen


# ---------- keep must be a whole number of 1 or more, or None (named in the error, with the value) ----------

_SEVEN = {f"g{i}": (100.0, 100.0 + d) for i, d in enumerate([40, -35, 30, -25, 20, -15, 10])}
BAD_KEEPS = [True, False, 2.5, 3.0, "3", [2], 0, -1]


def _call(fn_name, keep):
    result = additive.decompose(_SEVEN)
    if fn_name == "distribution_and_residual":
        return explanation_cells.distribution_and_residual(result, keep=keep)
    return waterfall.contribution_steps(result, dimension="g", keep=keep)


@pytest.mark.parametrize("fn_name", ["distribution_and_residual", "contribution_steps"])
@pytest.mark.parametrize("bad", BAD_KEEPS, ids=[repr(b) for b in BAD_KEEPS])
def test_a_keep_that_is_not_a_whole_number_of_1_or_more_is_a_value_error_naming_keep_and_the_value(fn_name, bad):
    with pytest.raises(ValueError) as info:
        _call(fn_name, bad)
    msg = str(info.value)
    assert "keep" in msg and repr(bad) in msg


@pytest.mark.parametrize("bad", [True, 2.5, "3"], ids=repr)
def test_waterfalls_for_dimensions_rejects_a_bad_keep_type_too(tmp_path, bad):
    df = c4.pair([{"store": f"st{i}", "amount_base": 100.0, "amount_cur": 100.0 + d}
                  for i, d in enumerate([50, -45, 40, -35, 30])])
    from aib.workspace import Workspace
    ws = Workspace(c4.write_ws(tmp_path, df, explored=False))
    with pytest.raises(ValueError) as info:
        waterfall.waterfalls_for_dimensions(ws, "amount", c4.BASE, c4.CUR, {}, ["store"], keep=bad)
    assert "keep" in str(info.value) and repr(bad) in str(info.value)


@pytest.mark.parametrize("fn_name", ["distribution_and_residual", "contribution_steps"])
def test_a_whole_number_keep_and_none_still_work(fn_name):
    assert _call(fn_name, None) is not None
    assert _call(fn_name, 3) is not None
