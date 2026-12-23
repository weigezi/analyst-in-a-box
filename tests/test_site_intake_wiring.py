"""The site's intake data and page follow the new flow: run_intake.main (no run folders), facts["flow"], no verdict.

Fictional demo-shop data only. run_intake.main is stubbed in the first test (the real flow takes over a minute); the
other tests read the tracked capture demo/intake/formation.json and render the page from it.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "site" / "vendor"))
sys.path.insert(0, str(ROOT / "site"))
sys.path.insert(0, str(ROOT / "skills" / "analyst-in-a-box" / "scripts"))

INTAKE = ROOT / "demo" / "intake"
FACTS = json.loads((INTAKE / "formation.json").read_text(encoding="utf-8"))


def test_sitedata_intake_calls_run_intake_main_and_needs_no_runs_folder(monkeypatch):
    import sitedata

    sys.path.insert(0, str(INTAKE))
    import run_intake

    seen = {}

    def fake_main(ws=None, tables=None, *, write_tracked=True, runs=None):
        seen.update(ws=Path(ws), tables=Path(tables), write_tracked=write_tracked, runs=runs)
        (Path(tables)).mkdir(parents=True, exist_ok=True)
        for name in ("orders.csv.gz", "traffic.csv.gz"):
            (Path(tables) / name).write_bytes(b"x")
        (Path(ws) / "flow").mkdir(parents=True)
        (Path(ws) / "flow" / "facts.json").write_text(json.dumps({"flow": {"steps": []}, "stub": True}), encoding="utf-8")
        return Path(ws)

    monkeypatch.setattr(run_intake, "main", fake_main)
    copied = []
    monkeypatch.setattr(sitedata.shutil, "copy2", lambda a, b, *x, **k: copied.append(Path(b).name))
    runs_before = (INTAKE / "runs").exists()
    facts = sitedata.intake()
    assert facts["stub"] is True and facts["flow"] == {"steps": []}
    assert seen["write_tracked"] is False and seen["runs"] is None
    assert sorted(copied) == ["orders.csv.gz", "traffic.csv.gz"]
    assert (INTAKE / "runs").exists() == runs_before, "the build must not create a runs folder in demo/intake"


def test_graphdata_intake_carries_the_flow_and_no_run_state():
    import graphdata

    d = graphdata.intake()
    assert "runs" not in d and "first_report" not in d
    fl = d["flow"]
    assert fl["window"] == FACTS["flow"]["window"]
    assert [c["id"] for c in fl["calc"]] == list(FACTS["flow"]["calc"])
    for c in fl["calc"]:
        src = FACTS["flow"]["calc"][c["id"]]
        assert {k: c[k] for k in ("kind", "metric", "dimension", "closed", "rows", "total_change")} == \
               {k: src[k] for k in ("kind", "metric", "dimension", "closed", "rows", "total_change")}
    assert [(c["id"], c["closed"]) for c in fl["checks"]] == [(k, v["closed"]) for k, v in FACTS["flow"]["checks"].items()]


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_intake_page_section_six_lists_the_calculations_and_checks_as_given(lang):
    import build
    import pages_more

    p = pages_more.pages({}, lang)
    assert [x["path"] for x in p] == ["intake.html"]
    env = build.make_env()
    ctx = build.page_ctx("intake.html", lang, "intake")
    html = env.get_template(p[0]["template"]).render({**p[0]["context"], **ctx})
    six = html.split('id="ik-runs"', 1)[1].split("</section>", 1)[0]
    text = re.sub(r"<[^>]+>", " ", six)
    for c in FACTS["flow"]["calc"].values():
        want = f"{abs(c['total_change']):,.0f}" if abs(c["total_change"]) >= 1000 else f"{abs(c['total_change']):,.2f}"
        assert want in text, f"total change {want} of {c['id']} is not on the page"
    assert text.count("closed" if lang == "en" else "闭合") >= 1
    for word in (("unusual", "anomal", "outlier", "cause") if lang == "en" else ("异常", "离群", "原因", "算异常")):
        assert word not in text.lower(), f"section six must not judge: {word!r}"
    assert "runs/" not in html and "first_run" not in html
