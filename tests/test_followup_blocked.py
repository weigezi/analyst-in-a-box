"""followup must refuse when the parent run was blocked; completed and empty-slot parents keep prior behaviour."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aib import cli
from aib.followup import NoSlotError, config


def _write_record(run_dir: Path, record: dict) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "record.json").write_text(json.dumps(record), encoding="utf-8")
    return run_dir


def _slot(slot_id: str = "channel=marketplace") -> dict:
    return {
        "id": slot_id,
        "dimension": "channel",
        "value": "marketplace",
        "path": [],
        "filters": {},
        "extra": [],
    }


def test_followup_refuses_blocked_parent_with_drill_slots(tmp_path, capsys):
    """A parent blocked after drilling still has slots; followup must refuse, not drill into bad numbers."""
    run_dir = _write_record(tmp_path / "blocked_parent", {
        "run_id": "parent-blocked-1",
        "blocked": True,
        "slots": [_slot("channel=marketplace"), _slot("channel=direct")],
        "config": {"metric": "revenue", "filters": {}},
        "cuts": [],
        "checks": [
            {"check": "segments_add_up_to_total", "pass": False, "detail": "groups add to 100, total is 200",
             "tier": "wrong"},
            {"check": "contribution_shares_sum_to_100pct", "pass": True, "detail": "", "tier": "wrong"},
        ],
    })
    with pytest.raises(NoSlotError) as excinfo:
        config(run_dir, "channel=marketplace")
    msg = str(excinfo.value)
    assert "parent-blocked-1" in msg
    assert "segments_add_up_to_total" in msg
    assert "拦住" in msg or "blocked" in msg.lower()
    assert "/" in msg  # bilingual

    rc = cli.main(["followup", "--workspace", str(tmp_path), "--from", str(run_dir),
                   "--slot", "channel=marketplace"])
    err = capsys.readouterr().err
    assert rc == 2
    assert "Traceback" not in err
    assert "parent-blocked-1" in err
    assert "segments_add_up_to_total" in err


def test_followup_still_builds_config_for_completed_parent(tmp_path):
    """A parent that completed normally (blocked false, slots present) still yields a followup config."""
    run_dir = _write_record(tmp_path / "ok_parent", {
        "run_id": "parent-ok-1",
        "blocked": False,
        "slots": [_slot("channel=marketplace")],
        "config": {"metric": "revenue", "filters": {"region": "east"}, "dimensions": ["channel", "city"],
                   "current": ["2026-10-19", "2026-10-25"], "base": "yoy"},
        "cuts": [],
        "checks": [
            {"check": "segments_add_up_to_total", "pass": True, "detail": "", "tier": "wrong"},
        ],
    })
    cfg = config(run_dir, "channel=marketplace", ["city"])
    assert cfg["parent_run"] == "parent-ok-1"
    assert cfg["parent_slot"] == "channel=marketplace"
    assert cfg["filters"]["region"] == "east"
    assert cfg["filters"]["channel"] == "marketplace"
    assert cfg["dimensions"] == ["city"]
    assert cfg["metric"] == "revenue"


def test_followup_empty_slots_still_uses_existing_message(tmp_path, capsys):
    """A parent that stopped at the top with empty slots still refuses with the unchanged drill-down message."""
    run_dir = _write_record(tmp_path / "quiet", {
        "run_id": "quiet",
        "blocked": False,
        "slots": [],
        "config": {"metric": "revenue"},
        "cuts": [],
    })
    with pytest.raises(NoSlotError) as excinfo:
        config(run_dir, "market=domestic")
    msg = str(excinfo.value)
    assert "没有可往下钻的槽" in msg
    assert "no drill-down slots" in msg
    assert "run --dimensions" in msg

    rc = cli.main(["followup", "--workspace", str(tmp_path), "--from", str(run_dir),
                   "--slot", "market=domestic"])
    err = capsys.readouterr().err
    assert rc == 2 and "Traceback" not in err
    assert "drill-down" in err.lower() or "dimensions" in err.lower()
