"""Card 18: record a finding and read earlier findings, with no rewrite or intercept."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from aib import findings
from aib.workspace import Workspace


def _shop(tmp_path: Path, findings_value=None) -> Path:
    root = tmp_path / "fictional_shop"
    root.mkdir()
    world = {} if findings_value is None else {"findings": findings_value}
    (root / "world.yaml").write_text(yaml.safe_dump(world, allow_unicode=True), encoding="utf-8")
    return root


def _run_dir(tmp_path: Path, record: dict | None = None) -> Path:
    run_dir = tmp_path / "run_shop"
    run_dir.mkdir()
    payload = record if record is not None else {
        "metrics": {"amount": 100},
        "cuts": [{"delta": -20}],
        "a": {"b": [{"c": 7}]},
    }
    (run_dir / "record.json").write_text(json.dumps(payload), encoding="utf-8")
    return run_dir


def _world(root: Path) -> dict:
    return yaml.safe_load((root / "world.yaml").read_text(encoding="utf-8"))


def test_custom_source_status_origin_and_tags_are_stored_as_given(tmp_path):
    root = _shop(tmp_path)
    spec = {
        "observation": {"en": "west sales fell", "zh": "西区销量下降"},
        "source": {"kind": "user_confirmed", "quote": "原话"},
        "status": "confirmed",
        "origin": "custom_note",
        "tags": ["q1"],
        "note": "keep this field",
    }
    out = findings.record_finding(root, spec, today="2026-12-01")
    stored = _world(root)["findings"][0]
    assert stored["source"] == {"kind": "user_confirmed", "quote": "原话"}
    assert stored["status"] == "confirmed"
    assert stored["origin"] == "custom_note"
    assert stored["tags"] == ["q1"]
    assert stored["note"] == "keep this field"
    assert "auto" not in stored
    assert stored["recorded_at"] == "2026-12-01"
    assert out["ok"] is True


def test_missing_status_source_origin_are_not_filled(tmp_path):
    root = _shop(tmp_path)
    findings.record_finding(root, {"observation": "西区销量下降"}, today="2026-12-01")
    stored = _world(root)["findings"][0]
    assert "status" not in stored
    assert "source" not in stored
    assert "origin" not in stored
    assert stored["id"]
    assert stored["recorded_at"] == "2026-12-01"
    assert stored["observation"] == "西区销量下降"


def test_bad_path_still_saves_both_findings_and_lists_unresolved(tmp_path):
    root = _shop(tmp_path)
    run_dir = _run_dir(tmp_path)
    spec = {
        "findings": [
            {"id": "find_ok", "observation": "west sales fell", "numbers": {"delta": "cuts[0].delta"}},
            {"id": "find_bad", "observation": "east sales rose", "numbers": {"delta": "cuts[9].delta"}},
        ]
    }
    out = findings.record_finding(root, spec, run_dir=run_dir, today="2026-12-01")
    stored = _world(root)["findings"]
    assert [x["id"] for x in stored] == ["find_ok", "find_bad"]
    assert stored[0]["numbers"] == {"delta": "cuts[0].delta"}
    assert stored[1]["numbers"] == {"delta": "cuts[9].delta"}
    assert out["unresolved_paths"] == [
        {"finding_id": "find_bad", "key": "delta", "path": "cuts[9].delta"},
    ]
    assert set(stored[0]) == {"id", "observation", "numbers", "recorded_at"}
    assert set(stored[1]) == {"id", "observation", "numbers", "recorded_at"}


def test_blocked_record_still_records_finding(tmp_path):
    root = _shop(tmp_path)
    run_dir = _run_dir(tmp_path, {"blocked": True, "metrics": {"amount": 100}, "cuts": [{"delta": -20}]})
    out = findings.record_finding(
        root,
        {"observation": "west sales fell", "numbers": {"amount": "metrics.amount"}},
        run_dir=run_dir,
        today="2026-12-01",
    )
    assert out["ok"] is True
    stored = _world(root)["findings"][0]
    assert stored["observation"] == "west sales fell"
    assert stored["numbers"] == {"amount": "metrics.amount"}


def test_plain_chinese_and_english_observation_strings_are_accepted(tmp_path):
    root = _shop(tmp_path)
    findings.record_finding(
        root,
        {"findings": [{"observation": "西区下降"}, {"claim": "west sales fell"}]},
        today="2026-12-01",
    )
    stored = _world(root)["findings"]
    assert stored[0]["observation"] == "西区下降"
    assert stored[1]["claim"] == "west sales fell"


def test_missing_numbers_paths_or_run_dir_still_saves_with_only_given_fields(tmp_path):
    root = _shop(tmp_path)
    findings.record_finding(root, {"observation": "west sales fell"}, today="2026-12-01")
    findings.record_finding(
        root,
        {"observation": "east sales rose", "numbers": {"amount": 100}},
        today="2026-12-02",
    )
    stored = _world(root)["findings"]
    assert len(stored) == 2
    assert "numbers" not in stored[0]
    assert stored[1]["numbers"] == {"amount": 100}
    assert set(stored[0]) == {"id", "observation", "recorded_at"}
    assert set(stored[1]) == {"id", "observation", "numbers", "recorded_at"}


def test_earlier_findings_returns_retired_and_other_statuses(tmp_path):
    root = _shop(tmp_path, [
        {"id": "find_live", "observation": "west sales fell", "status": "confirmed", "run_id": "run_now"},
        {"id": "find_old", "observation": "east sales rose", "status": "retired"},
        {"id": "find_blank", "observation": "south sales flat"},
    ])
    rows = findings.earlier_findings(root)
    assert [x["id"] for x in rows] == ["find_live", "find_old", "find_blank"]
    assert rows[0]["status"] == "confirmed"
    assert rows[1]["status"] == "retired"
    assert rows[2]["status"] is None
    via_ws = findings.earlier_findings(Workspace(root))
    assert [x["id"] for x in via_ws] == ["find_live", "find_old", "find_blank"]
    assert via_ws[1]["status"] == "retired"


def test_findings_not_a_list_reports_format_error_and_leaves_file(tmp_path):
    root = _shop(tmp_path, "not-a-list")
    before = (root / "world.yaml").read_text(encoding="utf-8")
    with pytest.raises(findings.FindingsError) as rec_exc:
        findings.record_finding(root, {"observation": "west sales fell"})
    assert "findings" in str(rec_exc.value)
    assert (root / "world.yaml").read_text(encoding="utf-8") == before
    with pytest.raises(findings.FindingsError) as read_exc:
        findings.earlier_findings(root)
    assert "findings" in str(read_exc.value)
    assert (root / "world.yaml").read_text(encoding="utf-8") == before

    root2 = tmp_path / "shop_dict"
    root2.mkdir()
    (root2 / "world.yaml").write_text(yaml.safe_dump({"findings": {"id": "x"}}), encoding="utf-8")
    before2 = (root2 / "world.yaml").read_text(encoding="utf-8")
    with pytest.raises(findings.FindingsError):
        findings.record_finding(root2, {"observation": "west sales fell"})
    assert (root2 / "world.yaml").read_text(encoding="utf-8") == before2


def test_missing_observation_reports_only_that_item(tmp_path):
    root = _shop(tmp_path)
    with pytest.raises(findings.FindingsError) as exc:
        findings.record_finding(root, {"tags": ["q1"]})
    assert "observation" in str(exc.value).lower()
    assert _world(root).get("findings") in (None, [])

    with pytest.raises(findings.FindingsError) as empty_exc:
        findings.record_finding(root, {"observation": ""})
    assert "observation" in str(empty_exc.value).lower()
    assert _world(root).get("findings") in (None, [])


def test_duplicate_id_reports_which_id_and_keeps_existing(tmp_path):
    root = _shop(tmp_path)
    findings.record_finding(root, {"id": "find_west", "observation": "west sales fell"}, today="2026-12-01")
    before = (root / "world.yaml").read_text(encoding="utf-8")
    with pytest.raises(findings.FindingsError) as exc:
        findings.record_finding(root, {"id": "find_west", "observation": "east sales rose"}, today="2026-12-02")
    assert "find_west" in str(exc.value)
    assert (root / "world.yaml").read_text(encoding="utf-8") == before
    stored = _world(root)["findings"]
    assert len(stored) == 1
    assert stored[0]["observation"] == "west sales fell"


def test_legal_nested_path_resolves_and_unresolved_paths_empty(tmp_path):
    root = _shop(tmp_path)
    run_dir = _run_dir(tmp_path)
    record = json.loads((run_dir / "record.json").read_text(encoding="utf-8"))
    assert findings._resolve_path(record, "a.b[0].c") == 7
    out = findings.record_finding(
        root,
        {"observation": "nested value hit", "numbers": {"c": "a.b[0].c"}},
        run_dir=run_dir,
        today="2026-12-01",
    )
    assert out["unresolved_paths"] == []
    stored = _world(root)["findings"][0]
    assert stored["numbers"] == {"c": "a.b[0].c"}
    assert set(stored) == {"id", "observation", "numbers", "recorded_at"}


def test_module_only_offers_record_and_read_and_never_writes_candidates(tmp_path):
    root = _shop(tmp_path)
    public = {n for n in vars(findings) if not n.startswith("_") and getattr(vars(findings)[n], "__module__", None) == findings.__name__}
    assert public == {"FindingsError", "record_finding", "earlier_findings"}
    findings.record_finding(root, {"observation": "west sales fell"}, today="2026-12-01")
    world = _world(root)
    assert "candidates" not in world
    assert not (root / "network.html").exists()


def test_shared_object_in_input_is_written_without_yaml_anchors(tmp_path):
    root = _shop(tmp_path)
    shared = {"kind": "note"}
    findings.record_finding(
        root,
        {"findings": [{"observation": "west sales fell", "a": shared, "b": shared}]},
        today="2026-12-01",
    )
    text = (root / "world.yaml").read_text(encoding="utf-8")
    assert "&" not in text and "*id" not in text
    stored = _world(root)["findings"][0]
    assert stored["a"] == stored["b"] == {"kind": "note"}
