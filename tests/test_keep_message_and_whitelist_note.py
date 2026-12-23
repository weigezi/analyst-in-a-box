"""Round 4: the keep error of waterfall.py is Chinese and English from the shared message table; the whitelist note."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from aib import report, waterfall
from aib.ops import additive

CJK = re.compile(r"[\u4e00-\u9fff]")
_SEVEN = {f"g{i}": (100.0, 100.0 + d) for i, d in enumerate([40, -35, 30, -25, 20, -15, 10])}
BAD = [0, -1, True, 2.5, "3"]


@pytest.mark.parametrize("bad", BAD, ids=repr)
def test_waterfall_keep_error_is_in_both_languages_and_names_keep_and_the_value(bad):
    with pytest.raises(ValueError) as info:
        waterfall.contribution_steps(additive.decompose(_SEVEN), dimension="g", keep=bad)
    msg = str(info.value)
    assert "keep" in msg and repr(bad) in msg, msg
    assert CJK.search(msg), "no Chinese in: " + msg
    assert re.search(r"whole number", msg), "no English in: " + msg


def test_the_keep_message_lives_in_the_shared_zh_en_message_table():
    assert "keep_invalid" in report._TEXT["zh"] and "keep_invalid" in report._TEXT["en"]
    assert CJK.search(report._TEXT["zh"]["keep_invalid"]) and not CJK.search(report._TEXT["en"]["keep_invalid"])
    for lang in ("zh", "en"):
        assert "{value}" in report._TEXT[lang]["keep_invalid"]


def test_waterfall_py_refers_to_the_message_by_key_and_still_holds_no_chinese():
    src = Path(waterfall.__file__).read_text(encoding="utf-8")
    assert "keep_invalid" in src
    assert not CJK.search(src)
    assert "must be a whole number" not in src


def test_the_derived_dim_max_whitelist_entry_says_it_was_handed_to_the_collection_owner():
    from test_no_top_n_guard import WHITELIST

    reasons = [r for (f, k, t), r in WHITELIST.items() if "DERIVED_DIM_MAX" in t]
    assert len(reasons) == 1
    assert "已交采集修，采集修好后从白名单删除" in reasons[0]
