"""demo/intake/run_intake.py drives the new flow: init -> confirm -> check -> calc -> check -> note -> draw.

The old script called aib.run.run (retired: None) and auto-confirmed proposed ratios before the first run.
The new contract, which the site's data layer relies on:
  * main() forms the demo shop's workspace, runs the fixed-header calculators and the evidence checks, stores notes,
    writes report_blocks.zh.json / report_blocks.en.json, and returns the workspace path;
  * nothing is confirmed that answers.yaml did not say; no gate, no blocked / slots / coverage / quality state;
  * draw is run once for verification; the site can call aib.reportpage.draw(ws, lang="both") itself.
Public / fictional demo data only (the "Bloom & Basket" shop built by demo/intake/build_tables.py).
"""

from __future__ import annotations

import ast
import hashlib
import json
import sys
from pathlib import Path
from unittest import mock

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
INTAKE = ROOT / "demo" / "intake"
sys.path.insert(0, str(INTAKE))

from aib import cli, evolve, intake, reportpage  # noqa: E402
from aib.workspace import Workspace  # noqa: E402


def _tracked_hashes():
    out = {}
    for p in sorted(INTAKE.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and "runs" not in p.relative_to(INTAKE).parts:
            out[str(p.relative_to(INTAKE))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


class Flow:
    """What one run of run_intake.main did: the workspace it returned, or the error it died with."""

    def __init__(self):
        self.error = None
        self.ws = None
        self.calls = []        # ("init"|"confirm"|"propose"|"cli", detail) in the order they happened
        self.confirm_answers = None
        self.evolve_calls = 0
        self.before = None
        self.after = None

    def need(self):
        assert self.error is None, f"run_intake.main failed: {self.error!r}"
        return self.ws


@pytest.fixture(scope="module")
def flow(tmp_path_factory):
    import run_intake

    f = Flow()
    tmp = tmp_path_factory.mktemp("run_intake")
    f.before = _tracked_hashes()
    real_init, real_confirm, real_propose, real_cli = intake.init, intake.confirm, intake.propose, cli.main

    def init(*a, **k):
        f.calls.append(("init", None))
        return real_init(*a, **k)

    def confirm(ws, answers, *a, **k):
        f.calls.append(("confirm", None))
        f.confirm_answers = json.loads(json.dumps(answers, default=str))
        return real_confirm(ws, answers, *a, **k)

    def propose(*a, **k):
        f.calls.append(("propose", None))
        return real_propose(*a, **k)

    def cli_main(argv=None):
        f.calls.append(("cli", list(argv or [])))
        return real_cli(argv)

    def evolve_apply(*a, **k):
        f.evolve_calls += 1
        raise AssertionError("run_intake must not confirm or change anything on its own")

    with mock.patch.object(intake, "init", init), mock.patch.object(intake, "confirm", confirm), \
            mock.patch.object(intake, "propose", propose), mock.patch.object(cli, "main", cli_main), \
            mock.patch.object(evolve, "apply", evolve_apply):
        try:
            f.ws = run_intake.main(ws=tmp / "workspace", tables=tmp / "tables", write_tracked=False)
        except BaseException as exc:  # noqa: BLE001 - recorded so each test fails on its own
            f.error = exc
    f.after = _tracked_hashes()
    return f


def _cli_steps(f):
    """The cli commands run_intake issued, as 'check workspace', 'calc add', 'note', 'draw', ..."""
    out = []
    for kind, argv in f.calls:
        if kind == "cli":
            words = [x for x in argv if not x.startswith("-")]
            out.append(" ".join(words[:2]) if words and words[0] in ("check", "calc") else words[0])
    return out


# ---------------------------------------------------------------- the flow

def test_the_steps_run_in_the_new_order(flow):
    flow.need()
    kinds = [k for k, _ in flow.calls]
    steps = _cli_steps(flow)
    assert kinds.index("init") < kinds.index("confirm")
    first_cli = kinds.index("cli")
    assert kinds.index("confirm") < first_cli
    assert steps[0] == "check workspace"
    last = {s: max(i for i, x in enumerate(steps) if x.startswith(s)) for s in ("calc", "check every", "note", "draw")}
    first_calc = min(i for i, x in enumerate(steps) if x.startswith("calc"))
    first_chk = min(i for i, x in enumerate(steps) if x.startswith("check ") and x != "check workspace")
    assert 0 < first_calc < first_chk
    assert last["calc"] < first_chk, "every calculator runs before the checks that read their output"
    last_chk = max(i for i, x in enumerate(steps) if x.startswith("check ") and x != "check workspace")
    assert last_chk < steps.index("note") < steps.index("draw")
    assert steps[-1] == "draw"


def test_it_never_calls_the_retired_run(flow):
    flow.need()
    tree = ast.parse((INTAKE / "run_intake.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[:2] == ["aib", "run"]:
            pytest.fail("run_intake imports aib.run")
        if isinstance(node, ast.Import):
            assert not any(a.name.startswith("aib.run") for a in node.names)
    import aib.run as retired
    assert retired.run is None


def test_confirm_is_given_exactly_what_answers_yaml_says(flow):
    flow.need()
    said = yaml.safe_load((INTAKE / "answers.yaml").read_text(encoding="utf-8"))
    assert flow.confirm_answers == json.loads(json.dumps(said, default=str))
    assert [k for k, _ in flow.calls].count("confirm") == 1


def test_nothing_is_confirmed_on_its_own(flow):
    ws = flow.need()
    assert flow.evolve_calls == 0
    model = Workspace(ws)
    proposed = {k for k, m in model.metrics.items() if isinstance(m, dict) and m.get("status") == "proposed"}
    assert {"per_id", "margin", "conversion"} <= proposed, "formula ratios stay proposed: the answers did not confirm them"
    reg = Path(ws) / "regressions"
    assert not reg.exists() or not any(reg.iterdir())


def test_the_workspace_it_forms_is_valid(flow):
    ws = flow.need()
    res = json.loads((Path(ws) / "flow" / "step3a_check_ws.json").read_text(encoding="utf-8"))
    assert res["ok"] is True and res["problems"] == []


# ---------------------------------------------------------------- what it leaves behind

def test_it_returns_a_complete_workspace_with_both_report_block_files(flow):
    ws = Path(flow.need())
    for name in ("draft.json", "intake.json", "model.yaml", "project.yaml", "rules.yaml", "world.yaml",
                 "report_blocks.zh.json", "report_blocks.en.json"):
        assert (ws / name).is_file(), name
    for lang in ("zh", "en"):
        blocks = json.loads((ws / f"report_blocks.{lang}.json").read_text(encoding="utf-8"))
        assert blocks["标题"] and blocks["章节"] and blocks["核对证据"]


def test_the_site_can_draw_it_by_itself(flow, tmp_path):
    ws = Path(flow.need())
    res = reportpage.draw(ws, lang="both", out=tmp_path / "site_draw")
    assert res["problems"] == []
    assert res["sections"]["zh"] >= 2 and res["sections"]["en"] >= 2
    assert res["charts"]["zh"] >= 1 and res["charts"]["en"] >= 1


def test_the_draw_output_and_both_reports_are_in_the_workspace(flow):
    ws = Path(flow.need())
    done = json.loads((ws / "flow" / "step6_draw.out.json").read_text(encoding="utf-8"))
    assert done["problems"] == []
    for lang in ("zh", "en"):
        for ext in ("md", "html"):
            p = ws / "reports" / f"report.{lang}.{ext}"
            assert p.is_file() and p.stat().st_size > 500, p
        assert list((ws / "reports" / "charts" / lang).glob("*.svg"))
    assert done["files"] and not any(str(ws) in f for f in done["files"]), "paths are written relative to the workspace"
    assert "reports/report.zh.md" in done["files"] and "reports/report.en.md" in done["files"]


def test_no_flow_file_carries_a_machine_path(flow):
    """The files under flow/ are committed captures and the site's inputs: they must read the same on every machine."""
    ws = Path(flow.need())
    for p in sorted((ws / "flow").iterdir()):
        text = p.read_text(encoding="utf-8")
        assert str(ws) not in text and str(ws.parent) not in text, p.name


def test_calculators_and_checks_left_numbers_only_and_all_close(flow):
    ws = Path(flow.need())
    calcs = sorted((ws / "flow").glob("calc_*.out.json"))
    assert len(calcs) >= 4
    for p in calcs:
        out = json.loads(p.read_text(encoding="utf-8"))
        assert out["closed"] is True and "rows" in out
        assert (ws / "flow" / p.name.replace(".out.json", ".csv")).is_file()
    checks = sorted((ws / "flow").glob("chk_*.out.json"))
    assert {p.name for p in checks} >= {"chk_closes.out.json", "chk_shares.out.json", "chk_main_chart.out.json",
                                        "chk_reconcile.out.json"}
    for p in checks:
        out = json.loads(p.read_text(encoding="utf-8"))
        assert {"got", "want", "gap", "closed"} <= set(out)


def test_the_numbers_are_the_workspaces_own(flow):
    import datetime as dt
    ws_dir = Path(flow.need())
    facts = json.loads((ws_dir / "flow" / "facts.json").read_text(encoding="utf-8"))
    cur = tuple(dt.date.fromisoformat(x) for x in facts["flow"]["window"]["current"])
    base = tuple(dt.date.fromisoformat(x) for x in facts["flow"]["window"]["base"])
    ws = Workspace(ws_dir)
    out = json.loads((ws_dir / "flow" / "calc_add_channel.out.json").read_text(encoding="utf-8"))
    assert out["总基期"] == pytest.approx(ws.total("revenue", base))
    assert out["总当期"] == pytest.approx(ws.total("revenue", cur))
    rec = json.loads((ws_dir / "flow" / "chk_reconcile.out.json").read_text(encoding="utf-8"))
    assert rec["got"] == pytest.approx(out["总变化量"]) and rec["closed"] is True


def test_notes_are_stored_verbatim_in_world_yaml(flow):
    ws = Path(flow.need())
    done = json.loads((ws / "flow" / "step5_note.out.json").read_text(encoding="utf-8"))
    assert done["ok"] is True and done["stored"] >= 2 and done["missing_paths"] == []
    world = yaml.safe_load((ws / "world.yaml").read_text(encoding="utf-8"))
    found = world["findings"]
    assert len(found) == done["stored"]
    assert all(x.get("observation") and x.get("source") for x in found)


def test_the_knowledge_page_still_builds_after_the_notes(flow, tmp_path):
    """netpage reads every world.yaml finding: each needs an id, and its source as a mapping, or the page cannot be built."""
    from aib import netpage
    ws = Path(flow.need())
    for x in yaml.safe_load((ws / "world.yaml").read_text(encoding="utf-8"))["findings"]:
        assert x.get("id") and isinstance(x.get("source"), dict) and x["source"].get("ref")
    page = netpage.write(Workspace(ws), str(tmp_path / "knowledge.html"), "zh")
    assert Path(page["page"]).is_file()


# ---------------------------------------------------------------- what is gone

def test_no_old_run_state_in_the_facts(flow):
    ws = Path(flow.need())
    facts = json.loads((ws / "flow" / "facts.json").read_text(encoding="utf-8"))
    assert not {"runs", "slots", "blocked", "coverage", "quality"} & set(facts)
    assert {"draft", "confirm", "problems", "proposed", "formation", "flow"} <= set(facts)
    assert facts["flow"]["steps"][:2] == ["init", "confirm"] and facts["flow"]["steps"][-1] == "draw"


def test_the_formation_report_reads_the_new_facts_in_both_languages(flow):
    import formation_report
    ws = Path(flow.need())
    facts = json.loads((ws / "flow" / "facts.json").read_text(encoding="utf-8"))
    for lang in ("zh", "en"):
        text = formation_report.render(ws, ROOT / "demo" / "store" / "workspace", facts, lang)
        assert len(text) > 1000
        assert "slots" not in text and "blocked" not in text


def test_a_site_build_run_leaves_the_tracked_demo_files_alone(flow):
    flow.need()
    assert flow.before == flow.after
