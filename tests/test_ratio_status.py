"""Tests for ratio metric status: auto-built ratios must have status 'proposed' with a reason.

All test data is invented here; no external reference answers are used.
"""

import re
import pandas as pd
import pytest
import yaml
from pathlib import Path

from aib import draft, intake


ROW_COUNT_REASON = {
    "en": "denominator uses row count in place of visits",
    "zh": "分母用行数顶替访问数",
}
GRAIN_UNKNOWN_REASON = {
    "en": "grain cannot be determined",
    "zh": "粒度无法判断",
}
NOT_CONFIRMED_REASON = {
    "en": "not yet confirmed by user",
    "zh": "尚未经人确认",
}


def _confirm_with_followups(ws, answers):
    """Call intake.confirm, answering follow-up questions if raised."""
    try:
        return intake.confirm(ws, answers)
    except intake.NeedsAnswers:
        d2 = yaml.safe_load((ws / "draft.json").read_text(encoding="utf-8"))
        for q in d2.get("questions", []):
            qid = q["id"]
            if qid in answers:
                continue
            if qid.startswith("agg:"):
                answers[qid] = "distinct_count" if "session" in qid else "additive"
            elif qid.startswith("belongs:"):
                answers[qid] = "no"
        return intake.confirm(ws, answers)


class TestYAMLNoAnchors:
    """Ensure committed YAML files don't have anchors/aliases."""

    def test_demo_model_yaml_has_no_anchors(self):
        """demo/intake/workspace/model.yaml must not contain YAML anchors or aliases."""
        model_path = Path(__file__).parent.parent / "demo" / "intake" / "workspace" / "model.yaml"
        if not model_path.exists():
            pytest.skip("Demo not built")

        content = model_path.read_text(encoding="utf-8")
        matches = re.compile(r"[&*]id\d+").findall(content)
        assert len(matches) == 0, f"model.yaml contains YAML anchors/aliases: {matches[:5]}"
