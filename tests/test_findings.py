"""C6: findings, outside-network candidates, knowledge panel."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent))
import c4support as c4  # noqa: E402

from aib import evolve, findings, netpage
from aib.workspace import Workspace


def _frame():
    return c4.pair([
        {"region": "north", "payment_method": "ZZPAY", "amount_base": 10, "amount_cur": 80},
        {"region": "south", "payment_method": "card", "amount_base": 10, "amount_cur": 10},
    ])


def _explored(tmp, **kw):
    return c4.write_ws(
        tmp / "ws",
        _frame(),
        families={
            "geography": {"columns": ["region"], "use": "drill"},
            "other": {"columns": ["payment_method"], "use": "filter_only"},
        },
        explored=True,
        **kw,
    )


def test_record_finding_resolves_numbers_and_writes_world(tmp_path):
    root = _explored(tmp_path)
    from aib.run import run

    rec = run(Workspace(root), {"metric": "amount", "current": list(c4.CUR), "base": list(c4.BASE)}, write=True)
    run_dir = Path(rec["out_dir"])
    spec = {
        "findings": [{
            "observation": {"en": "ZZPAY moved outside the network", "zh": "ZZPAY 在网络外异动"},
            "numbers": {
                "dim": "outside_network.top[0].dimension",
                "share": "outside_network.top[0].share_of_change",
            },
        }]
    }
    fpath = tmp_path / "findings.yaml"
    fpath.write_text(yaml.safe_dump(spec), encoding="utf-8")
    out = findings.record_finding(root, run_dir, spec)
    assert out["added"]
    world = yaml.safe_load((root / "world.yaml").read_text(encoding="utf-8"))
    entry = world["findings"][0]
    assert entry["numbers_resolved"] is True
    assert entry["numbers"]["dim"] == "payment_method"
    assert entry["source"]["kind"] == "inferred"
    assert entry["status"] == "proposed"


def test_record_finding_refuses_unresolved_path(tmp_path):
    root = _explored(tmp_path)
    from aib.run import run

    rec = run(Workspace(root), {"metric": "amount", "current": list(c4.CUR), "base": list(c4.BASE)}, write=True)
    run_dir = Path(rec["out_dir"])
    spec = {"findings": [{"observation": {"en": "x"}, "numbers": {"bad": "no.such.path"}}]}
    with pytest.raises(findings.FindingsError) as exc:
        findings.record_finding(root, run_dir, spec)
    assert exc.value.error_id == "path_unresolved"


def test_sync_candidates_dedupes_seen_in(tmp_path):
    root = _explored(tmp_path)
    from aib.run import run

    rec1 = run(Workspace(root), {"metric": "amount", "current": list(c4.CUR), "base": list(c4.BASE)}, write=True)
    world = yaml.safe_load((root / "world.yaml").read_text(encoding="utf-8"))
    cands = world.get("candidates") or []
    assert any(c.get("dimension") == "payment_method" for c in cands)
    cid = next(c["id"] for c in cands if c.get("dimension") == "payment_method")
    rec2 = run(
        Workspace(root),
        {"metric": "amount", "current": list(c4.CUR), "base": list(c4.BASE), "id": "run-two"},
        write=True,
    )
    world2 = yaml.safe_load((root / "world.yaml").read_text(encoding="utf-8"))
    entry = next(c for c in world2["candidates"] if c["id"] == cid)
    runs = {x["run_id"] for x in entry["seen_in"]}
    assert rec1["run_id"] in runs and rec2["run_id"] in runs
    assert entry["status"] == "proposed"
    assert entry["source"]["kind"] == "inferred"


def test_confirm_candidate_with_family_promotes_dimension(tmp_path):
    root = _explored(tmp_path)
    from aib.run import run

    rec = run(Workspace(root), {"metric": "amount", "current": list(c4.CUR), "base": list(c4.BASE)}, write=True)
    findings.sync_candidates(Workspace(root), rec)
    world = yaml.safe_load((root / "world.yaml").read_text(encoding="utf-8"))
    cid = next(c["id"] for c in world["candidates"] if c.get("dimension") == "payment_method")
    evolve.apply(root, {
        "type": "confirm", "bucket": "candidates", "id": cid,
        "family": "other", "quote": "yes add payment method to the network",
    })
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    assert "payment_method" in model["dimensions"]
    assert "payment_method" in model["families"]["other"]["columns"]
    entry = next(c for c in yaml.safe_load((root / "world.yaml").read_text())["candidates"] if c["id"] == cid)
    assert entry["status"] == "confirmed"
    assert entry["source"]["kind"] == "user"


def test_retire_candidate_undoes_promotion(tmp_path):
    root = _explored(tmp_path)
    from aib.run import run

    rec = run(Workspace(root), {"metric": "amount", "current": list(c4.CUR), "base": list(c4.BASE)}, write=True)
    findings.sync_candidates(Workspace(root), rec)
    cid = "cand_payment_method"
    evolve.apply(root, {
        "type": "confirm", "bucket": "candidates", "id": cid,
        "family": "other", "quote": "confirm",
    })
    evolve.apply(root, {"type": "retire", "bucket": "candidates", "id": cid, "quote": "not useful"})
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    assert "payment_method" not in model["families"]["other"].get("columns", [])
    entry = next(c for c in yaml.safe_load((root / "world.yaml").read_text())["candidates"] if c["id"] == cid)
    assert entry["status"] == "retired"


def test_later_run_lists_earlier_findings(tmp_path):
    root = _explored(tmp_path)
    from aib.run import run

    rec1 = run(Workspace(root), {"metric": "amount", "current": list(c4.CUR), "base": list(c4.BASE)}, write=True)
    run_dir = Path(rec1["out_dir"])
    findings.record_finding(root, run_dir, {
        "findings": [{"observation": {"en": "first run note"}, "numbers": {"n": "metric"}}],
    })
    rec2 = run(
        Workspace(root),
        {"metric": "amount", "current": list(c4.CUR), "base": list(c4.BASE), "id": "second"},
        write=False,
    )
    assert len(rec2["earlier_findings"]) == 1
    assert rec2["earlier_findings"][0]["run_id"] == rec1["run_id"]


def test_knowledge_panel_card_first_for_explored_workspace(tmp_path):
    root = _explored(tmp_path)
    model = yaml.safe_load((root / "model.yaml").read_text(encoding="utf-8"))
    model["process"] = {"key": ["order_id"]}
    model["must_answer"] = {"key": {"answer": "unique"}}
    model["profile"] = {"columns": 3}
    (root / "model.yaml").write_text(yaml.safe_dump(model), encoding="utf-8")
    html = netpage.render(Workspace(root), "en")
    assert 'id="knowledge"' in html
    assert "Hypothesis card" in html or "Must answer" in html
    assert "Shape appendix" in html


def test_outside_network_origin_never_auto_confirmed(tmp_path):
    root = _explored(tmp_path)
    from aib.run import run

    rec = run(Workspace(root), {"metric": "amount", "current": list(c4.CUR), "base": list(c4.BASE)}, write=True)
    findings.sync_candidates(Workspace(root), rec)
    entry = yaml.safe_load((root / "world.yaml").read_text())["candidates"][0]
    assert entry.get("auto") is False
    assert netpage.tier_of(entry) == "inference"